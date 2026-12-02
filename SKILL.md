---
name: codex-desktop-dispatch
description: >-
  在后台向本机 Codex CLI 发送任务消息、新建对话、续聊或查看历史，并确保所有记录自动同步显示在 Codex 桌面端对应项目栏中。
  凡是用户在任意工作区/窗口要求“给 Codex 发消息”、“用 Codex CLI 跑任务”、“新建一个 Codex 对话/窗口”、“让 Codex 续聊”或“确保记录在 Codex 桌面端可见”时，必须优先加载并严格按本 Skill 执行。
---

# Codex 桌面同步调度流程（全窗口通用）

## 铁律（禁止踩坑）

1. **禁止直接调用旧版 `npm` 的 `codex.cmd exec`**：
   - 旧版 `codex exec` 会写入 `source=exec` 和 `history_mode=legacy`，不仅容易与新版 `config.toml`（如 `ultra` / `default`）冲突，而且**会被 Codex 桌面端左侧栏隐藏**。
2. **必须统一走本 Skill 自带的桥接脚本**（[scripts/codex_run.ps1](./scripts/codex_run.ps1) → [scripts/codex_desktop_bridge.py](./scripts/codex_desktop_bridge.py)）：
   - 脚本会自动定位本机与 Codex 桌面端同版本的 `codex.exe`（优先 `%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe`，其次 WindowsApps 内置包或独立 Codex CLI，也可通过 `CODEX_CLI_PATH` 显式指定）；
   - 通过官方 `codex app-server --stdio` 协议写入 `source=vscode`、`history_mode=paginated`、`thread_source=user`；
   - 自动写入 Codex 桌面端共用的 `state_5.sqlite`、`thread_history_1.sqlite`、`session_index.jsonl`（自动读取 `CODEX_HOME` 环境变量，未设置时默认 `%USERPROFILE%\.codex`），确保**在 Codex 桌面端对应项目栏直接可见并可继续追问**；
   - 同时在目标项目目录下 `CLI记录\codex\` 保存一份易读的 Markdown 纪要。
3. **自动匹配项目目录 + 杂项兜底约定**：
   - 当 Antigravity 工作区与 Codex 桌面端项目**同名或文件夹名相近**时，即使未显式指定目标 Codex 项目，脚本也会自动读取 Codex 桌面端 `state_5.sqlite` 的 `projects`/`project_roots`，按以下优先级自动路由：
     1. 当前工作区精确命中（或位于其子目录内）某个 Codex 项目根目录 → 自动归入该项目，并自动挂载该项目的全部附属根目录；
     2. 文件夹名与某个 Codex 项目名/根目录名相同或相近 → 自动归入该 Codex 项目；
     3. **杂项 / 临时 / 未分类任务**：
        - 默认兜底项目为 Codex 桌面端中名为 `codex` 的项目（可通过环境变量 `CODEX_DISPATCH_MISC_PROJECT` / `CODEX_DISPATCH_MISC_DIR` 自定义）；
        - 当当前工作区文件夹名为 `反重力` / `antigravity-misc` / `misc`（或位于 `CODEX_DISPATCH_MISC_AGY_DIRS` 中）、或显式传 `-Misc`、或未匹配到任何已有 Codex 项目时，自动归入兜底项目；若本机未创建兜底项目，则安全回退到当前传入目录。
   - 如需核对所有 Codex 项目映射，可运行 `codex_run.ps1 -ListProjects` 或 `codex_run.ps1 -ProjectDir "<路径>" -ResolveOnly`。
4. **不要强行传递 `effort="none"`**：
   - 部分模型不支持 `none`，仅支持 `low` / `medium` / `high` / `xhigh` / `max`（或更高档位）；不传 `-Effort` 时会自动沿用用户 `config.toml` 默认配置。
5. **在 PowerShell 传中文指令时注意引号**：
   - 尽量使用单引号 `'...'` 包裹指令文本，或用 `--prompt-file` 传入 UTF-8 文件，避免中文弯引号 `“”` 被 PowerShell 当作双引号截断。

---

## 常用命令模板

脚本默认安装路径（全局）：`"$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1"`
（若安装在本 Skill 所在的其他路径，优先使用当前 `SKILL.md` 同级的 `scripts/codex_run.ps1`。）

### 1. 新建一条在 Codex 桌面端可见的对话并发送消息
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" `
  -ProjectDir "<目标项目根目录>" `
  -Title "<简短中文标题，显示在Codex桌面端左侧栏>" `
  -Sandbox workspace-write `
  '这里写要发送给 Codex 的完整任务指令'
```
- 只读查询任务可加 `-Sandbox read-only`；
- 杂项/临时任务可加 `-Misc`；
- 禁止自动路由、严格按传入目录建会话可加 `-ExactCwd`；
- 长任务建议把完整指令先写入 UTF-8 文本文件，然后直接调用 `python -u "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_desktop_bridge.py" --cwd "<目标项目根目录>" --title "<标题>" --prompt-file "<指令文件.md>"`。

### 2. 续聊该项目最近一条桌面端对话（含用户在桌面端手动开的对话）
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" `
  -ProjectDir "<目标项目根目录>" `
  -ResumeLast `
  '继续刚才的任务，补充 xxx'
```

### 3. 续聊指定会话 ID
```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" `
  -ProjectDir "<目标项目根目录>" `
  -ThreadId "<会话UUID>" `
  '补充指令'
```

### 4. 查看某项目在 Codex 桌面端可见的历史对话列表 / 读取对话
```powershell
# 查看 Codex 桌面端全部已注册项目
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" -ListProjects

# 列出某项目的对话与 ID
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" `
  -ProjectDir "<目标项目根目录>" -List

# 读取指定会话记录
powershell.exe -NoProfile -ExecutionPolicy Bypass `
  -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" `
  -ProjectDir "<目标项目根目录>" -Read "<会话UUID>"
```

---

## 执行完毕后的固定汇报规范

每次调用完成后，必须在给用户的回复中同时给出：
1. **桌面端标题**与**会话 ID**；
2. **Codex 桌面端直达链接**：`codex://threads/<会话ID>`（方便用户不退出 Codex 桌面端即可直接跳转到该对话，或提示在 Codex 桌面端按 `Ctrl + R` 原地重载列表）；
3. **Codex 的核心回复摘要**及本地 Markdown 留档路径（可点击 `file:///` 链接）。
