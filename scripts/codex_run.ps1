<#
.SYNOPSIS
    通用 Codex 桌面同步调用脚本（适用于任意项目/工作区窗口）。
    底层调用与 Codex 桌面端同版本的 `codex.exe app-server --stdio` 协议（source=vscode, history_mode=paginated），
    新建或续聊的对话会自动同步显示在 Codex 桌面端对应项目栏中，并在 `<ProjectDir>\CLI记录\codex\` 留存 Markdown 纪要。
.EXAMPLE
    .\codex_run.ps1 -ProjectDir "C:\Projects\my-app" -Title "排查接口异常" '请检查后端接口报错原因'
    .\codex_run.ps1 -ProjectDir "C:\Projects\my-app" -ResumeLast '继续刚才的修改'
    .\codex_run.ps1 -ProjectDir "C:\Projects\my-app" -List
#>
[CmdletBinding()]
param(
    [Parameter(Position = 0)]
    [string]$Prompt = "",

    [string]$Title = "",

    [string]$ProjectDir = "",

    [string[]]$AddDir = @(),

    [string]$ThreadId = "",
    [switch]$ResumeLast,
    [switch]$List,
    [switch]$ListProjects,
    [switch]$ResolveOnly,
    [switch]$Misc,
    [switch]$ExactCwd,
    [string]$Read = "",
    [switch]$Interactive,

    [ValidateSet("read-only", "workspace-write", "danger-full-access")]
    [string]$Sandbox = "workspace-write",

    [ValidateSet("never", "on-request", "untrusted")]
    [string]$Approval = "never",

    [string]$Model = "",
    [string]$Effort = "",
    [switch]$NoLog
)

$ErrorActionPreference = "Stop"
$utf8NoBom = [System.Text.UTF8Encoding]::new($false)
$OutputEncoding           = $utf8NoBom
[Console]::InputEncoding  = $utf8NoBom
[Console]::OutputEncoding = $utf8NoBom

if ([string]::IsNullOrWhiteSpace($ProjectDir)) {
    $ProjectDir = (Get-Location).Path
}
if (-not (Test-Path $ProjectDir)) {
    throw "项目目录不存在：$ProjectDir"
}

function Find-PythonExe {
    foreach ($cmdName in @("python.exe", "python3.exe", "py.exe")) {
        $info = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($info -and $info.Source -notmatch "WindowsApps") {
            return $info.Source
        }
    }
    $globs = @(
        "$env:LOCALAPPDATA\Programs\Python\Python3*\python.exe",
        "C:\Python3*\python.exe",
        "$env:USERPROFILE\anaconda3\python.exe",
        "$env:USERPROFILE\miniconda3\python.exe",
        "$env:USERPROFILE\miniforge3\python.exe",
        "$env:LOCALAPPDATA\miniconda3\python.exe",
        "$env:LOCALAPPDATA\anaconda3\python.exe"
    )
    foreach ($g in $globs) {
        $hit = Get-Item $g -ErrorAction SilentlyContinue | Sort-Object FullName -Descending | Select-Object -First 1
        if ($hit) { return $hit.FullName }
    }
    throw "未找到 Python 3 可执行文件，请先安装 Python 3（推荐 winget install Python.Python.3.12）。"
}

function Find-LatestCodexExe {
    if ($env:CODEX_CLI_PATH -and (Test-Path $env:CODEX_CLI_PATH)) {
        return $env:CODEX_CLI_PATH
    }
    $binGlob = "$env:LOCALAPPDATA\OpenAI\Codex\bin\*\codex.exe"
    $hit = Get-Item $binGlob -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
    if ($hit) { return $hit.FullName }
    try {
        $winAppsHit = Get-Item "C:\Program Files\WindowsApps\OpenAI.Codex_*\app\resources\codex.exe" -ErrorAction SilentlyContinue | Sort-Object LastWriteTime -Descending | Select-Object -First 1
        if ($winAppsHit) { return $winAppsHit.FullName }
    } catch {}
    foreach ($cmdName in @("codex.exe", "codex.cmd", "codex")) {
        $cmdInfo = Get-Command $cmdName -ErrorAction SilentlyContinue
        if ($cmdInfo) { return $cmdInfo.Source }
    }
    if (Test-Path "$env:APPDATA\npm\codex.cmd") { return "$env:APPDATA\npm\codex.cmd" }
    throw "未找到 Codex 可执行文件，请安装 Codex 桌面端或 Codex CLI（npm i -g @openai/codex）。"
}

$scriptDir = Split-Path -Parent $MyInvocation.MyCommand.Path
$bridgePy  = Join-Path $scriptDir "codex_desktop_bridge.py"
if (-not (Test-Path $bridgePy)) {
    throw "未找到桥接脚本：$bridgePy"
}

if ($Interactive) {
    $codexExe = Find-LatestCodexExe
    $iArgs = @("-C", $ProjectDir, "-s", $Sandbox)
    foreach ($d in $AddDir) {
        if ($d -and (Test-Path $d)) { $iArgs += @("--add-dir", $d) }
    }
    if ($Model) { $iArgs += @("-m", $Model) }
    if ($ResumeLast) {
        & $codexExe resume -C $ProjectDir --last
    } else {
        if ($Prompt) { $iArgs += $Prompt }
        & $codexExe @iArgs
    }
    exit $LASTEXITCODE
}

$pythonExe = Find-PythonExe

if ($ListProjects) {
    & $pythonExe -u $bridgePy --list-projects
    exit $LASTEXITCODE
}

if ($ResolveOnly) {
    $rArgs = @("-u", $bridgePy, "--cwd", $ProjectDir, "--resolve-only")
    if ($Misc)     { $rArgs += "--misc" }
    if ($ExactCwd) { $rArgs += "--exact-cwd" }
    & $pythonExe @rArgs
    exit $LASTEXITCODE
}

if ($List) {
    $lArgs = @("-u", $bridgePy, "--cwd", $ProjectDir, "--list")
    if ($Misc)     { $lArgs += "--misc" }
    if ($ExactCwd) { $lArgs += "--exact-cwd" }
    & $pythonExe @lArgs
    exit $LASTEXITCODE
}

if ($Read) {
    & $pythonExe -u $bridgePy --cwd $ProjectDir --read $Read
    exit $LASTEXITCODE
}

if (-not $Prompt) {
    Write-Host "==============================================" -ForegroundColor DarkCyan
    Write-Host "  Codex 桌面同步入口  |  项目: $ProjectDir" -ForegroundColor Cyan
    Write-Host "  直接输入任务回车发送（桌面端同步可见）" -ForegroundColor Gray
    Write-Host "  输入 L 看桌面端历史 | R 续聊上次 | I 进交互终端" -ForegroundColor Gray
    Write-Host "==============================================" -ForegroundColor DarkCyan
    $inputLine = Read-Host "请输入任务指令"
    if ([string]::IsNullOrWhiteSpace($inputLine)) { exit 0 }
    if ($inputLine -ceq "L" -or $inputLine -ceq "l") {
        & $pythonExe -u $bridgePy --cwd $ProjectDir --list
        exit $LASTEXITCODE
    }
    if ($inputLine -ceq "I" -or $inputLine -ceq "i") {
        & $PSCommandPath -Interactive -ProjectDir $ProjectDir -AddDir $AddDir -Sandbox $Sandbox -Model $Model
        exit $LASTEXITCODE
    }
    if ($inputLine -ceq "R" -or $inputLine -ceq "r") {
        $ResumeLast = $true
        $Prompt = Read-Host "请输入要接着上次继续发送的指令"
        if ([string]::IsNullOrWhiteSpace($Prompt)) { exit 0 }
    } else {
        $Prompt = $inputLine
    }
}

$pyArgs = @(
    "-u", $bridgePy,
    "--cwd", $ProjectDir,
    "--sandbox", $Sandbox,
    "--approval", $Approval,
    "--prompt", "-"
)
foreach ($d in $AddDir) {
    if ($d -and (Test-Path $d)) { $pyArgs += @("--add-dir", $d) }
}
if ($Title)      { $pyArgs += @("--title", $Title) }
if ($ThreadId)   { $pyArgs += @("--thread-id", $ThreadId) }
if ($ResumeLast) { $pyArgs += "--resume-last" }
if ($Misc)       { $pyArgs += "--misc" }
if ($ExactCwd)   { $pyArgs += "--exact-cwd" }
if ($Model)      { $pyArgs += @("--model", $Model) }
if ($Effort)     { $pyArgs += @("--effort", $Effort) }
if ($NoLog)      { $pyArgs += "--no-log" }

$Prompt | & $pythonExe @pyArgs
exit $LASTEXITCODE
