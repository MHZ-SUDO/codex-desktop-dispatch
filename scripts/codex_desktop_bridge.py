#!/usr/bin/env python3
"""
Codex Desktop 同步桥接脚本（基于 Codex 官方 `codex app-server --stdio` 协议）

核心作用：
- 自动调用本机与 Codex 桌面端同版本的 `codex.exe`（优先 %LOCALAPPDATA%\\OpenAI\\Codex\\bin\\*\\codex.exe，
  自动兼容独立安装的 Codex CLI）；
- 自动匹配 Codex 桌面端已有项目目录（读取 state_5.sqlite 的 projects/project_roots）：
  1. 精确路径或子目录命中 -> 自动归入该 Codex 项目，并自动挂载该项目的全部根路径；
  2. 同名/近似名称项目匹配 -> 自动归入对应 Codex 项目；
  3. 杂项/未分类任务或反重力杂项工作区（如文件夹名为「反重力」）-> 优先自动归入 Codex 桌面端名为
     「codex」（可通过 CODEX_DISPATCH_MISC_PROJECT / CODEX_DISPATCH_MISC_DIR 自定义）的兜底项目；
     若新电脑未配置兜底项目，则安全回退到当前传入目录，避免孤儿报错；
- 通过官方 JSON-RPC 交互协议创建/续聊会话（source=vscode, history_mode=paginated）；
- 输出 `codex://threads/<ID>` 桌面端直达链接，并在目标项目 `CLI记录\\codex\\` 下保存 Markdown 摘录。
"""

from __future__ import annotations

import argparse
import datetime as dt
import glob
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Optional


DEFAULT_MISC_PROJECT_NAME = (os.environ.get("CODEX_DISPATCH_MISC_PROJECT", "codex") or "codex").strip()
DEFAULT_MISC_DIR_ENV = os.environ.get("CODEX_DISPATCH_MISC_DIR", "").strip()
DEFAULT_MISC_AGY_NAMES = {"反重力", "antigravity-misc", "misc"}


def _load_misc_agy_dirs() -> set[str]:
    dirs: set[str] = set()
    raw = os.environ.get("CODEX_DISPATCH_MISC_AGY_DIRS", "").strip()
    if raw:
        for item in re.split(r"[;,]+", raw):
            item = item.strip()
            if item:
                dirs.add(os.path.normcase(os.path.abspath(item)))
    return dirs


def ensure_utf8_stdio() -> None:
    for stream in (sys.stdin, sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:
            pass


def get_codex_home() -> Path:
    env_home = os.environ.get("CODEX_HOME", "").strip()
    if env_home and os.path.isdir(env_home):
        return Path(env_home)
    return Path.home() / ".codex"


def load_codex_projects() -> list[dict[str, Any]]:
    """只读方式从 Codex 桌面端 state_5.sqlite 读取全部已配置项目及其根目录。"""
    db_path = get_codex_home() / "state_5.sqlite"
    if not db_path.is_file():
        return []
    uri = "file:" + str(db_path).replace("\\", "/") + "?mode=ro"
    try:
        con = sqlite3.connect(uri, uri=True, timeout=3)
        cur = con.cursor()
        rows = cur.execute(
            """
            SELECT p.id, p.name, p.position, pr.path, pr.position
            FROM projects p
            LEFT JOIN project_roots pr ON p.id = pr.project_id
            ORDER BY p.position ASC, pr.position ASC
            """
        ).fetchall()
        con.close()
    except Exception:
        return []

    by_id: dict[str, dict[str, Any]] = {}
    for pid, pname, ppos, rpath, _rpos in rows:
        entry = by_id.setdefault(pid, {"id": pid, "name": pname or "", "position": ppos, "roots": []})
        if rpath:
            clean = rpath[4:] if rpath.startswith("\\\\?\\") else rpath
            entry["roots"].append(clean)
    return list(by_id.values())


def norm_key(name: str) -> str:
    return re.sub(r"[\s_\-\.]+", "", (name or "").strip().lower())


def resolve_codex_project(
    requested_cwd: str,
    misc_mode: bool = False,
    exact_cwd: bool = False,
) -> tuple[str, list[str], str, str]:
    """
    将输入的目录或工作区解析到 Codex 桌面端已注册的项目根路径：
    返回 (resolved_cwd, extra_roots, project_name, reason)
    """
    abs_req = os.path.abspath(requested_cwd)
    norm_req = os.path.normcase(abs_req)

    if exact_cwd and not misc_mode:
        return abs_req, [], Path(abs_req).name, "精确目录模式(--exact-cwd)"

    projects = load_codex_projects()
    misc_agy_dirs = _load_misc_agy_dirs()

    def find_misc_project() -> Optional[tuple[str, list[str], str]]:
        # 优先按环境变量指定的兜底目录精确匹配或直接使用
        if DEFAULT_MISC_DIR_ENV and os.path.isdir(DEFAULT_MISC_DIR_ENV):
            env_abs = os.path.abspath(DEFAULT_MISC_DIR_ENV)
            env_norm = os.path.normcase(env_abs)
            for p in projects:
                for r in p["roots"]:
                    if os.path.normcase(os.path.abspath(r)) == env_norm:
                        primary = os.path.abspath(p["roots"][0])
                        extras = [
                            os.path.abspath(x)
                            for x in p["roots"]
                            if os.path.normcase(os.path.abspath(x)) != os.path.normcase(primary)
                        ]
                        return primary, extras, p["name"]
            return env_abs, [], Path(env_abs).name

        # 其次匹配 Codex 桌面端已注册的兜底项目（默认名称为 codex）
        target_name = DEFAULT_MISC_PROJECT_NAME.lower()
        for p in projects:
            if (p["name"] or "").strip().lower() == target_name and p["roots"]:
                primary = os.path.abspath(p["roots"][0])
                if os.path.isdir(primary):
                    extras = [os.path.abspath(x) for x in p["roots"][1:] if os.path.isdir(x)]
                    return primary, extras, p["name"]
        return None

    # 1. 显式指定杂项模式，或当前工作区是反重力杂项目录
    is_misc_workspace = (
        misc_mode
        or norm_req in misc_agy_dirs
        or Path(abs_req).name.lower() in DEFAULT_MISC_AGY_NAMES
    )
    if is_misc_workspace:
        misc_hit = find_misc_project()
        if misc_hit is not None:
            root, extras, pname = misc_hit
            return root, extras, pname, f"杂项/未分类任务 -> 自动路由至 Codex「{pname}」目录"
        fallback_docs = Path.home() / "Documents" / "Codex"
        if fallback_docs.is_dir():
            return str(fallback_docs), [], fallback_docs.name, "杂项模式未找到 codex 项目 -> 回退至 Documents\\Codex"
        return abs_req, [], Path(abs_req).name, "杂项模式未找到 codex 项目 -> 回退至当前目录"

    # 2. 精确路径命中任意 Codex 项目的根目录
    for p in projects:
        for idx, r in enumerate(p["roots"]):
            if os.path.normcase(os.path.abspath(r)) == norm_req:
                # 优先绑定到该项目的第 0 个主根路径（或在当前就是根路径时保留自身，保证桌面端项目分组命中）
                primary = os.path.abspath(p["roots"][0])
                extras = [os.path.abspath(x) for x in p["roots"] if os.path.normcase(os.path.abspath(x)) != os.path.normcase(primary)]
                return primary, extras, p["name"], f"精确匹配 Codex 项目根目录（根#{idx}）"

    # 3. 位于某个 Codex 项目根目录的子目录内（取最长前缀匹配）
    best_sub: Optional[tuple[int, dict[str, Any]]] = None
    for p in projects:
        for r in p["roots"]:
            nr = os.path.normcase(os.path.abspath(r)).rstrip("\\/") + os.sep
            if norm_req.startswith(nr):
                if best_sub is None or len(nr) > best_sub[0]:
                    best_sub = (len(nr), p)
    if best_sub is not None:
        p = best_sub[1]
        primary = os.path.abspath(p["roots"][0])
        extras = [os.path.abspath(x) for x in p["roots"][1:]]
        return primary, extras, p["name"], "子目录匹配到 Codex 项目"

    # 4. 文件夹名与 Codex 项目名（或根目录名）相同/近似匹配
    req_base = Path(abs_req).name
    req_key = norm_key(req_base)
    if req_key:
        # 4a. 归一化完全同名
        for p in projects:
            if not p["roots"]:
                continue
            cand_keys = [norm_key(p["name"])] + [norm_key(Path(r).name) for r in p["roots"]]
            if req_key in cand_keys:
                primary = os.path.abspath(p["roots"][0])
                extras = [os.path.abspath(x) for x in p["roots"][1:]]
                if os.path.isdir(abs_req) and os.path.normcase(abs_req) != os.path.normcase(primary):
                    extras.append(abs_req)
                return primary, extras, p["name"], f"按项目名精确匹配「{p['name']}」"

        # 4b. 包含关系的近似名称匹配（长度 >= 2 防止单字误配）
        if len(req_key) >= 2:
            for p in projects:
                if not p["roots"]:
                    continue
                pk = norm_key(p["name"])
                if len(pk) >= 2 and (req_key in pk or pk in req_key):
                    primary = os.path.abspath(p["roots"][0])
                    extras = [os.path.abspath(x) for x in p["roots"][1:]]
                    if os.path.isdir(abs_req) and os.path.normcase(abs_req) != os.path.normcase(primary):
                        extras.append(abs_req)
                    return primary, extras, p["name"], f"按项目名近似匹配「{p['name']}」"

    # 5. 未匹配到任何已有 Codex 项目 -> 优先路由到 Codex 兜底项目（并附带当前目录可写权限），若未配置兜底项目则直接使用当前目录
    misc_hit = find_misc_project()
    if misc_hit is not None:
        root, extras, pname = misc_hit
        if os.path.isdir(abs_req) and os.path.normcase(abs_req) != os.path.normcase(os.path.abspath(root)):
            extras = list(extras) + [abs_req]
        return os.path.abspath(root), extras, pname, f"未匹配到已有 Codex 项目 -> 自动归入「{pname}」兜底目录"
    return abs_req, [], Path(abs_req).name, "未匹配到已有 Codex 项目且未配置兜底项目 -> 按当前目录创建会话"


def parse_version_tuple(text: str) -> tuple[int, ...]:
    nums = re.findall(r"\d+", text or "")
    return tuple(int(x) for x in nums[:4]) if nums else (0,)


def _probe_codex_version(path: str) -> tuple[int, ...]:
    try:
        cmd = ["cmd.exe", "/c", path, "--version"] if path.lower().endswith((".cmd", ".bat")) else [path, "--version"]
        out = subprocess.check_output(cmd, text=True, encoding="utf-8", errors="replace", timeout=5)
        return parse_version_tuple(out)
    except Exception:
        return (0,)


def find_codex_exe(explicit_path: Optional[str] = None) -> str:
    chosen = (explicit_path or os.environ.get("CODEX_CLI_PATH", "")).strip()
    if chosen:
        if os.path.isfile(chosen):
            return chosen
        if explicit_path:
            raise FileNotFoundError(f"指定的 codex 可执行文件不存在：{chosen}")

    candidates: list[tuple[tuple[int, ...], float, str]] = []
    local_app_data = os.environ.get("LOCALAPPDATA", "")
    if local_app_data:
        pattern = os.path.join(local_app_data, "OpenAI", "Codex", "bin", "*", "codex.exe")
        for path in glob.glob(pattern):
            if os.path.isfile(path):
                candidates.append((_probe_codex_version(path), os.path.getmtime(path), path))

    # WindowsApps 兜底：新装 Codex 桌面端尚未触发热更新缓存时尝试内置引擎
    if not candidates and os.name == "nt":
        try:
            for path in glob.glob(r"C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe"):
                if os.path.isfile(path):
                    candidates.append((_probe_codex_version(path), os.path.getmtime(path), path))
        except Exception:
            pass

    # macOS Codex 桌面端内置引擎
    if not candidates and sys.platform == "darwin":
        mac_bin = "/Applications/Codex.app/Contents/Resources/codex"
        if os.path.isfile(mac_bin):
            candidates.append((_probe_codex_version(mac_bin), os.path.getmtime(mac_bin), mac_bin))

    if candidates:
        candidates.sort(key=lambda item: (item[0], item[1]), reverse=True)
        return candidates[0][2]

    for name in ("codex.exe", "codex.cmd", "codex"):
        found = shutil.which(name)
        if found:
            return found
    npm_cmd = os.path.join(os.environ.get("APPDATA", ""), "npm", "codex.cmd")
    if os.path.isfile(npm_cmd):
        return npm_cmd

    raise FileNotFoundError(
        "未找到 Codex 可执行文件。请确认已安装 Codex 桌面端（%LOCALAPPDATA%\\OpenAI\\Codex\\bin\\*\\codex.exe）"
        "或安装 Codex CLI（npm i -g @openai/codex），或设置环境变量 CODEX_CLI_PATH。"
    )


class AppServerClient:
    def __init__(self, codex_exe: str) -> None:
        self.codex_exe = codex_exe
        self._req_id = 0
        self._stderr_lines: list[str] = []
        cmd = (
            ["cmd.exe", "/c", codex_exe, "app-server", "--stdio"]
            if os.name == "nt" and codex_exe.lower().endswith((".cmd", ".bat"))
            else [codex_exe, "app-server", "--stdio"]
        )
        self.proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
        )
        self._stderr_thread = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_thread.start()

    def _drain_stderr(self) -> None:
        assert self.proc.stderr is not None
        for line in self.proc.stderr:
            self._stderr_lines.append(line.rstrip("\r\n"))
            if len(self._stderr_lines) > 200:
                self._stderr_lines = self._stderr_lines[-200:]

    def send(self, payload: dict[str, Any]) -> None:
        assert self.proc.stdin is not None
        self.proc.stdin.write(json.dumps(payload, ensure_ascii=False) + "\n")
        self.proc.stdin.flush()

    def _reply_unsupported_request(self, msg: dict[str, Any]) -> None:
        self.send(
            {
                "jsonrpc": "2.0",
                "id": msg["id"],
                "error": {
                    "code": -32601,
                    "message": f"Non-interactive bridge does not handle server request: {msg.get('method')}",
                },
            }
        )

    def request(self, method: str, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        self._req_id += 1
        rid = self._req_id
        payload: dict[str, Any] = {"jsonrpc": "2.0", "id": rid, "method": method}
        if params is not None:
            payload["params"] = params
        self.send(payload)
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                err_tail = "\n".join(self._stderr_lines[-15:])
                raise RuntimeError(f"app-server 在等待 {method} 响应时意外退出。\n{err_tail}")
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if "id" in msg and "method" in msg:
                self._reply_unsupported_request(msg)
                continue
            if msg.get("id") == rid and ("result" in msg or "error" in msg):
                if "error" in msg:
                    raise RuntimeError(f"{method} 返回错误：{json.dumps(msg['error'], ensure_ascii=False)}")
                return msg["result"]

    def initialize(self) -> None:
        self.request(
            "initialize",
            {
                "clientInfo": {
                    "name": "antigravity-codex-bridge",
                    "title": "Antigravity Codex Bridge",
                    "version": "1.2.0",
                },
                "capabilities": {"experimentalApi": True},
            },
        )
        self.send({"jsonrpc": "2.0", "method": "initialized"})

    def read_notification(self) -> Optional[dict[str, Any]]:
        assert self.proc.stdout is not None
        while True:
            line = self.proc.stdout.readline()
            if not line:
                return None
            line = line.strip()
            if not line:
                continue
            msg = json.loads(line)
            if "id" in msg and "method" in msg:
                self._reply_unsupported_request(msg)
                continue
            return msg

    def close(self) -> None:
        try:
            if self.proc.stdin and not self.proc.stdin.closed:
                self.proc.stdin.close()
        except Exception:
            pass
        try:
            self.proc.wait(timeout=10)
        except Exception:
            self.proc.terminate()


def build_sandbox_policy(sandbox: str, cwd: str, add_dirs: list[str]) -> dict[str, Any]:
    if sandbox == "read-only":
        return {"type": "readOnly", "networkAccess": False}
    if sandbox == "danger-full-access":
        return {"type": "dangerFullAccess"}
    roots = [os.path.abspath(cwd)]
    seen = {os.path.normcase(roots[0])}
    for d in add_dirs:
        if d and os.path.isdir(d):
            ap = os.path.abspath(d)
            k = os.path.normcase(ap)
            if k not in seen:
                seen.add(k)
                roots.append(ap)
    return {
        "type": "workspaceWrite",
        "writableRoots": roots,
        "networkAccess": False,
    }


def make_auto_title(prompt: str) -> str:
    first = re.sub(r"\s+", " ", prompt.strip())
    first = re.sub(r"^[#>*\-\s]+", "", first)
    if len(first) > 26:
        first = first[:26].rstrip()
    return first or f"CLI任务_{dt.datetime.now().strftime('%H%M%S')}"


def save_markdown_log(
    project_dir: str,
    project_name: str,
    thread_id: str,
    title: str,
    mode_str: str,
    status: str,
    prompt: str,
    reply: str,
    error_info: Any = None,
) -> str:
    log_dir = Path(project_dir) / "CLI记录" / "codex"
    log_dir.mkdir(parents=True, exist_ok=True)
    ts = dt.datetime.now().strftime("%Y%m%d_%H%M%S")
    safe_title = re.sub(r'[\\/:*?"<>|\r\n\t]+', "_", title).strip("_ ")
    if len(safe_title) > 28:
        safe_title = safe_title[:28].rstrip("_ ")
    if not safe_title:
        safe_title = "task"
    log_file = log_dir / f"{ts}_{safe_title}.md"

    deep_link = f"codex://threads/{thread_id}"
    lines = [
        "# Codex 桌面同步运行记录",
        "",
        f"- **时间**：{dt.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}",
        f"- **Codex 桌面端项目**：{project_name}",
        f"- **项目目录**：`{project_dir}`",
        f"- **桌面端会话标题**：{title}",
        f"- **会话 ID**：`{thread_id}`",
        f"- **桌面端直达链接**：[{deep_link}]({deep_link})",
        f"- **模式**：{mode_str}",
        f"- **执行状态**：{status}",
        "",
        "## 发送指令",
        "",
        prompt,
        "",
        "## Codex 回复",
        "",
        reply.strip() if reply.strip() else "（无最终文本回复）",
    ]
    if error_info:
        lines.extend(["", "## 错误信息", "", "```json", json.dumps(error_info, ensure_ascii=False, indent=2), "```"])
    lines.append("")
    log_file.write_text("\r\n".join(lines), encoding="utf-8")
    return str(log_file)


def format_ts(epoch_sec: Any) -> str:
    try:
        return dt.datetime.fromtimestamp(int(epoch_sec)).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(epoch_sec or "")


def cmd_list_projects() -> int:
    projects = load_codex_projects()
    print(f"[Codex 桌面项目清单] 共 {len(projects)} 个已注册项目：")
    for idx, p in enumerate(projects, 1):
        roots = " ; ".join(p["roots"]) if p["roots"] else "(无根目录)"
        print(f"  {idx:2d}. {p['name']}  ->  {roots}")
    return 0


def cmd_list(client: AppServerClient, cwd: str, project_name: str, limit: int) -> int:
    res = client.request("thread/list", {"cwd": cwd, "limit": limit})
    rows = res.get("data", [])
    print(f"[Codex 桌面同步] 项目「{project_name}」(`{cwd}`) 可见对话列表（共 {len(rows)} 条，按最新排序）：")
    for idx, t in enumerate(rows, 1):
        name = t.get("name") or (t.get("preview") or "").replace("\n", " ")[:36] or "(未命名)"
        updated = format_ts(t.get("updatedAt") or t.get("createdAt"))
        print(f"  {idx:2d}. [{updated}] {name}  |  ID: {t.get('id')}")
    return 0


def cmd_read(client: AppServerClient, thread_id: str) -> int:
    res = client.request("thread/read", {"threadId": thread_id, "includeTurns": True})
    thread = res.get("thread", {})
    print(f"# 会话：{thread.get('name') or '(未命名)'} ({thread.get('id')})")
    print(f"- 目录：{thread.get('cwd')}")
    print(f"- 直达链接：codex://threads/{thread.get('id')}")
    turns = thread.get("turns", [])
    for idx, turn in enumerate(turns, 1):
        print(f"\n--- Turn {idx} ({turn.get('status')}) ---")
        for item in turn.get("items", []):
            itype = item.get("type")
            if itype == "userMessage":
                texts = [c.get("text", "") for c in item.get("content", []) if c.get("type") == "text"]
                print("[用户]\n" + "\n".join(texts))
            elif itype == "agentMessage":
                print("[Codex]\n" + (item.get("text") or ""))
    return 0


def cmd_send(
    args: argparse.Namespace,
    client: AppServerClient,
    cwd: str,
    extra_roots: list[str],
    project_name: str,
    resolve_reason: str,
) -> int:
    if not os.path.isdir(cwd):
        raise FileNotFoundError(f"目标项目目录不存在：{cwd}")

    prompt = args.prompt or ""
    if args.prompt_file:
        prompt = Path(args.prompt_file).read_text(encoding="utf-8")
    elif prompt == "-":
        prompt = sys.stdin.read()
    prompt = prompt.strip()
    if not prompt:
        raise ValueError("发送内容不能为空。")

    all_add_dirs = list(extra_roots) + list(args.add_dir or [])
    thread_id = args.thread_id or ""
    title = (args.title or "").strip()
    mode_str = "新建桌面同步会话"

    if args.resume_last and not thread_id:
        res = client.request("thread/list", {"cwd": cwd, "limit": 1})
        rows = res.get("data", [])
        if not rows:
            raise RuntimeError(f"项目「{project_name}」(`{cwd}`) 下尚未找到可续聊的桌面端对话，请去掉 -ResumeLast 先新建对话。")
        thread_id = rows[0]["id"]
        if not title:
            title = rows[0].get("name") or "(续聊会话)"

    if thread_id:
        mode_str = f"续聊桌面同步会话 ({thread_id})"
        resume_params: dict[str, Any] = {
            "threadId": thread_id,
            "cwd": cwd,
            "sandbox": args.sandbox,
            "approvalPolicy": args.approval,
        }
        if args.model:
            resume_params["model"] = args.model
        r_res = client.request("thread/resume", resume_params)
        if not title:
            title = r_res.get("thread", {}).get("name") or "(续聊会话)"
        if args.title:
            client.request("thread/name/set", {"threadId": thread_id, "name": args.title.strip()})
            title = args.title.strip()
        model_used = r_res.get("model")
        effort_used = r_res.get("reasoningEffort")
    else:
        start_params: dict[str, Any] = {
            "cwd": cwd,
            "sandbox": args.sandbox,
            "approvalPolicy": args.approval,
            "threadSource": "user",
        }
        if args.model:
            start_params["model"] = args.model
        s_res = client.request("thread/start", start_params)
        thread_id = s_res["thread"]["id"]
        model_used = s_res.get("model")
        effort_used = s_res.get("reasoningEffort")
        if not title:
            title = make_auto_title(prompt)
        client.request("thread/name/set", {"threadId": thread_id, "name": title})

    print(f"[Codex 项目匹配] {resolve_reason} -> 项目「{project_name}」(`{cwd}`)", flush=True)
    print(
        f"[Codex 桌面同步] 会话ID: {thread_id} | 标题: {title} | 模型: {model_used} | "
        f"推理: {args.effort or effort_used} | 沙盒: {args.sandbox}",
        flush=True,
    )

    turn_params: dict[str, Any] = {
        "threadId": thread_id,
        "input": [{"type": "text", "text": prompt}],
        "cwd": cwd,
        "approvalPolicy": args.approval,
        "sandboxPolicy": build_sandbox_policy(args.sandbox, cwd, all_add_dirs),
    }
    if args.model:
        turn_params["model"] = args.model
    if args.effort:
        turn_params["effort"] = args.effort

    client.request("turn/start", turn_params)

    delta_chunks: list[str] = []
    completed_agent_texts: list[str] = []
    turn_status = "unknown"
    turn_error: Any = None
    streamed_any = False

    while True:
        msg = client.read_notification()
        if msg is None:
            break
        method = msg.get("method", "")
        params = msg.get("params") or {}

        if method == "item/agentMessage/delta":
            delta = params.get("delta", "")
            if delta:
                if not streamed_any:
                    print("\n--- Codex 回复 ---", flush=True)
                    streamed_any = True
                print(delta, end="", flush=True)
                delta_chunks.append(delta)
        elif method == "item/started":
            item = params.get("item") or {}
            itype = item.get("type")
            if itype == "commandExecution":
                cmd_text = item.get("command") or ""
                if isinstance(cmd_text, list):
                    cmd_text = " ".join(cmd_text)
                print(f"\n[Codex 执行命令] {cmd_text}", flush=True)
            elif itype == "fileChange":
                print("\n[Codex 正在修改文件...]", flush=True)
            elif itype == "mcpToolCall":
                print(f"\n[Codex 调用工具] {item.get('server')}/{item.get('tool')}", flush=True)
        elif method == "item/completed":
            item = params.get("item") or {}
            if item.get("type") == "agentMessage":
                txt = item.get("text") or ""
                if txt:
                    completed_agent_texts.append(txt)
        elif method == "turn/completed":
            turn = params.get("turn") or {}
            turn_status = turn.get("status", "unknown")
            turn_error = turn.get("error")
            break

    if streamed_any:
        print("", flush=True)

    final_reply = "".join(delta_chunks).strip()
    if not final_reply and completed_agent_texts:
        final_reply = "\n\n".join(completed_agent_texts).strip()
        print("\n--- Codex 回复 ---\n" + final_reply, flush=True)

    if turn_error:
        print(f"\n[Codex 错误] {json.dumps(turn_error, ensure_ascii=False)}", file=sys.stderr, flush=True)

    deep_link = f"codex://threads/{thread_id}"
    if not args.no_log:
        log_path = save_markdown_log(
            project_dir=cwd,
            project_name=project_name,
            thread_id=thread_id,
            title=title,
            mode_str=mode_str,
            status=turn_status,
            prompt=prompt,
            reply=final_reply,
            error_info=turn_error,
        )
        print(f"\n[Codex 桌面同步] 已同步到 Codex 桌面端（项目：{project_name}），并留档：{log_path}", flush=True)
    else:
        print(f"\n[Codex 桌面同步] 已同步到 Codex 桌面端（项目：{project_name} | 会话ID：{thread_id}）", flush=True)
    print(f"[Codex 桌面直达链接] {deep_link}", flush=True)

    return 0 if turn_status == "completed" else 1


def main() -> int:
    ensure_utf8_stdio()
    parser = argparse.ArgumentParser(description="Codex 桌面端同步 CLI 桥接工具（含自动项目路由与杂项兜底）")
    parser.add_argument("--codex-exe", default="", help="可选：手动指定 codex.exe 路径（也可设置环境变量 CODEX_CLI_PATH）")
    parser.add_argument("--cwd", default=".", help="源工作区目录（默认当前目录，会自动匹配到对应 Codex 项目；未匹配则归入兜底项目或当前目录）")
    parser.add_argument("--misc", action="store_true", help="强制路由到 Codex 兜底项目（默认名称 codex，可通过 CODEX_DISPATCH_MISC_PROJECT / CODEX_DISPATCH_MISC_DIR 配置）")
    parser.add_argument("--exact-cwd", action="store_true", help="禁用自动项目路由，严格按 --cwd 创建会话")
    parser.add_argument("--resolve-only", action="store_true", help="仅打印当前目录会被路由到哪个 Codex 项目，不执行任务")
    parser.add_argument("--list-projects", action="store_true", help="列出 Codex 桌面端已注册的全部项目及路径")
    parser.add_argument("--add-dir", action="append", default=[], help="额外允许写入的目录（可重复传参）")
    parser.add_argument("--list", action="store_true", help="列出该项目在桌面端可见的历史对话")
    parser.add_argument("--limit", type=int, default=15, help="--list 显示条数")
    parser.add_argument("--read", default="", help="读取指定 threadId 的历史对话内容")
    parser.add_argument("--prompt", default="", help="发送给 Codex 的指令（传 - 表示从 stdin 读取）")
    parser.add_argument("--prompt-file", default="", help="从 UTF-8 文本文件读取指令")
    parser.add_argument("--title", default="", help="在 Codex 桌面端左侧栏显示的对话标题")
    parser.add_argument("--thread-id", default="", help="指定要续聊的会话 ID")
    parser.add_argument("--resume-last", action="store_true", help="续聊该项目最近一次桌面端可见会话")
    parser.add_argument(
        "--sandbox",
        choices=["read-only", "workspace-write", "danger-full-access"],
        default="workspace-write",
        help="沙盒权限模式",
    )
    parser.add_argument(
        "--approval",
        choices=["never", "on-request", "untrusted"],
        default="never",
        help="审批策略（后台任务默认 never）",
    )
    parser.add_argument("--model", default="", help="可选：覆盖默认模型")
    parser.add_argument("--effort", default="", help="可选：覆盖推理强度（如 low/medium/high/xhigh/max）")
    parser.add_argument("--no-log", action="store_true", help="不写入项目内 Markdown 留档")

    args = parser.parse_args()

    if args.list_projects:
        return cmd_list_projects()

    resolved_cwd, extra_roots, project_name, reason = resolve_codex_project(
        args.cwd, misc_mode=args.misc, exact_cwd=args.exact_cwd
    )

    if args.resolve_only:
        print(f"输入目录: {os.path.abspath(args.cwd)}")
        print(f"匹配结果: 项目「{project_name}」 -> {resolved_cwd}")
        print(f"附加根目录: {extra_roots}")
        print(f"匹配原因: {reason}")
        return 0

    codex_exe = find_codex_exe(args.codex_exe or None)
    client = AppServerClient(codex_exe)
    try:
        client.initialize()
        if args.list:
            return cmd_list(client, resolved_cwd, project_name, args.limit)
        if args.read:
            return cmd_read(client, args.read.strip())
        return cmd_send(args, client, resolved_cwd, extra_roots, project_name, reason)
    finally:
        client.close()


if __name__ == "__main__":
    try:
        sys.exit(main())
    except BrokenPipeError:
        sys.exit(0)
    except Exception as exc:
        print(f"[Codex 桌面同步] 执行失败：{exc}", file=sys.stderr)
        sys.exit(1)
