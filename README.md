# codex-desktop-dispatch

让 **Antigravity（反重力）** 在后台通过官方 `codex app-server --stdio` 协议向本机 **Codex CLI / Codex 桌面端** 派发任务、新建对话、续聊或查询历史，并保证所有对话**实时同步显示在 Codex 桌面端对应项目栏中**（同时自动在项目目录 `CLI记录\codex\` 留档 Markdown 纪要）。

> 为什么不直接调用 `codex exec`？  
> 直接调用旧版 `codex exec` 会写入 `source=exec` / `history_mode=legacy`，容易与桌面端 `config.toml` 冲突，且记录会被 Codex 桌面端侧栏隐藏。本 Skill 直接复用与 Codex 桌面端同版本的引擎，写入 `source=vscode`、`history_mode=paginated`、`thread_source=user`，彻底与桌面端打通。

---

## 核心特性

- **零第三方 Python 依赖**：仅使用 Python 3 标准库。
- **自动寻找同版本 Codex 引擎**：优先匹配 `%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe`（与桌面端完全同版本），支持回退到 WindowsApps 内置版或独立安装的 Codex CLI。
- **智能项目路由**：自动读取 `$CODEX_HOME\state_5.sqlite` 中 Codex 桌面端已注册的项目列表，按「精确路径 → 子目录 → 同名/近似名 → 杂项兜底项目 (`codex`) → 当前目录」优先级匹配。
- **直达桌面端**：每次执行输出 `codex://threads/<会话ID>` 直达链接与本地 Markdown 留档路径。

---

## 新电脑快速部署（4 步搞定）

### 第 1 步：安装前置环境（Python 3 + Git）

在 Windows PowerShell 中确认或安装：

```powershell
# 检查是否已安装
python --version
git --version

# 若缺失可用 winget 一键安装
winget install Python.Python.3.12
winget install Git.Git
```

### 第 2 步：下载并安装 Codex 桌面端 / Codex CLI

1. **安装 Codex 桌面端（强烈推荐，桌面同步必需）**：
   - 前往官方下载页：[https://openai.com/codex](https://openai.com/codex) 或 [https://chatgpt.com/download](https://chatgpt.com/download) 下载 Windows 版 Codex 桌面端并安装。
   - **首次使用请先打开 Codex 桌面端登录 OpenAI / ChatGPT 账号**，并至少添加一个本地项目目录（此步骤会自动生成同版本 `codex.exe` 和 `state_5.sqlite`）。
2. **安装独立 Codex CLI（可选；若只用 CLI 或希望终端也能直接敲 `codex` 命令时安装）**：
   - **方式 A（官方 PowerShell 安装脚本，无需 Node.js）**：
     ```powershell
     powershell -ExecutionPolicy ByPass -c "irm https://chatgpt.com/codex/install.ps1 | iex"
     ```
   - **方式 B（npm 全局安装，需 Node.js）**：
     ```powershell
     npm install -g @openai/codex
     ```
   - 安装完成后可在终端运行 `codex` 完成登录，或运行 `codex --version` 验证。

> 注意：如果同时装了 Codex 桌面端和 npm 版 Codex CLI，本 Skill 会**自动优先使用 Codex 桌面端同版本的 `codex.exe`**，避免版本不一致导致 `config.toml` 解析冲突。

### 第 3 步：安装本 Skill 到 Antigravity 全局目录

在 PowerShell 中直接克隆到 `%USERPROFILE%\.agents\skills\codex-desktop-dispatch`（Antigravity 所有工作区都会自动加载）：

```powershell
New-Item -ItemType Directory -Force -Path "$env:USERPROFILE\.agents\skills" | Out-Null
git clone https://github.com/MHZ-SUDO/codex-desktop-dispatch.git "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch"
```

如果已经克隆到其他路径，也可以进入仓库目录运行一键安装脚本：

```powershell
powershell -ExecutionPolicy Bypass -File .\install.ps1
```

### 第 4 步：可选配置与自检

1. **推荐建立杂项兜底项目**：在 Codex 桌面端添加一个名为 `codex` 的本地项目（例如指向 `D:\codex` 或 `C:\Users\<用户名>\Documents\Codex`），此后所有未归类的杂项任务或来自「反重力」杂项工作区的任务都会自动归档到这里。
2. **可选环境变量**（仅在自定义路径时需要配置）：
   - `CODEX_HOME`：自定义 Codex 数据目录（未设置时默认 `%USERPROFILE%\.codex`）。
   - `CODEX_CLI_PATH`：手动指定 `codex.exe` / `codex.cmd` 路径。
   - `CODEX_DISPATCH_MISC_PROJECT`：自定义杂项兜底项目名称（默认 `codex`）。
   - `CODEX_DISPATCH_MISC_DIR`：直接指定杂项兜底目录路径。
   - `CODEX_DISPATCH_MISC_AGY_DIRS`：额外视为杂项的 Antigravity 工作区路径（多个用 `;` 分隔）。
3. **运行自检命令**：
   ```powershell
   # 查看已识别的 Codex 桌面端项目清单
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" -ListProjects

   # 检查当前目录会被路由到哪个 Codex 项目（不实际发消息）
   powershell -NoProfile -ExecutionPolicy Bypass -File "$env:USERPROFILE\.agents\skills\codex-desktop-dispatch\scripts\codex_run.ps1" -ProjectDir "." -ResolveOnly
   ```

---

## 给另一台电脑 Antigravity 的直接提示词

### 1. 让另一台电脑的 Antigravity 自动安装并自检本 Skill

```text
请帮我部署并配置 codex-desktop-dispatch Skill：
1. 从 https://github.com/MHZ-SUDO/codex-desktop-dispatch.git 克隆安装到我的全局 Antigravity 技能目录 %USERPROFILE%\.agents\skills\codex-desktop-dispatch（如果已存在则 git pull 更新）。
2. 检查本机 Python 3、Codex 桌面端（%LOCALAPPDATA%\OpenAI\Codex\bin\*\codex.exe）和 Codex CLI 是否已就绪；如果缺少 Codex CLI，给出安装命令或帮我安装。
3. 运行 codex_run.ps1 -ListProjects 和 -ResolveOnly 做一次自检，确认能读取到我的 Codex 桌面端项目。
4. 最后给我汇报检测结果，并测试向当前项目发送一条只读问候消息（-Sandbox read-only），返回桌面端直达链接 codex://threads/<ID>。
```

### 2. 日常使用提示词模板

- **新建任务**：
  > 使用 `codex-desktop-dispatch` 给 Codex 发消息，标题设为「排查接口报错」，让 Codex 检查当前项目里的报错原因并给出修复方案，确保同步到 Codex 桌面端。
- **续聊上次任务**：
  > 使用 `codex-desktop-dispatch` 让 Codex 续聊当前项目最近一条桌面端对话，补充要求：把修改后的单元测试也一起补齐并跑通。
- **杂项/临时任务**：
  > 使用 `codex-desktop-dispatch`（加 `-Misc`）发一条杂项任务给 Codex，帮我写一个批量重命名脚本。
- **查看历史对话**：
  > 用 `codex-desktop-dispatch` 列出当前项目在 Codex 桌面端最近的对话列表。

---

## 详细指令规范

完整命令参数、铁律与汇报格式见 [SKILL.md](SKILL.md)。
