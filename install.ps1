<#
.SYNOPSIS
    一键将 codex-desktop-dispatch Skill 安装到 Antigravity 全局技能目录（%USERPROFILE%\.agents\skills\codex-desktop-dispatch）。
#>
[CmdletBinding()]
param(
    [string]$TargetDir = (Join-Path $env:USERPROFILE ".agents\skills\codex-desktop-dispatch")
)

$ErrorActionPreference = "Stop"
$sourceDir = Split-Path -Parent $MyInvocation.MyCommand.Path

if ((Resolve-Path $sourceDir).Path.TrimEnd('\') -ieq ([System.IO.Path]::GetFullPath($TargetDir)).TrimEnd('\')) {
    Write-Host "[OK] Skill 已位于目标目录：$TargetDir" -ForegroundColor Green
} else {
    New-Item -ItemType Directory -Force -Path (Join-Path $TargetDir "scripts") | Out-Null
    Copy-Item -Force (Join-Path $sourceDir "SKILL.md") (Join-Path $TargetDir "SKILL.md")
    Copy-Item -Force (Join-Path $sourceDir "scripts\codex_run.ps1") (Join-Path $TargetDir "scripts\codex_run.ps1")
    Copy-Item -Force (Join-Path $sourceDir "scripts\codex_desktop_bridge.py") (Join-Path $TargetDir "scripts\codex_desktop_bridge.py")
    Write-Host "[OK] 已安装 Skill 到：$TargetDir" -ForegroundColor Green
}

Write-Host "`n[自检] 正在检测本机 Codex 桌面端项目映射..." -ForegroundColor Cyan
$runPs1 = Join-Path $TargetDir "scripts\codex_run.ps1"
& powershell.exe -NoProfile -ExecutionPolicy Bypass -File $runPs1 -ListProjects
if ($LASTEXITCODE -eq 0) {
    Write-Host "`n[完成] 安装与自检通过！重启或新开 Antigravity 会话即可生效。" -ForegroundColor Green
} else {
    Write-Warning "自检返回非零退出码 ($LASTEXITCODE)，请确认已安装 Python 3 及 Codex 桌面端 / Codex CLI。"
}
