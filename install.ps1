# 安装 agent-auto-test 到 CodeBuddy 或 DSH（Windows PowerShell）
#   .\install.ps1                     → $HOME\.codebuddy\skills\agent-auto-test
#   .\install.ps1 -Dsh                → $HOME\.dsh\skills\agent-auto-test
#   .\install.ps1 -Project <dir>      → <dir>\.codebuddy\skills\agent-auto-test
#   .\install.ps1 -SkillsDir <dir>    → <dir>\agent-auto-test（任意客户端）
#   .\install.ps1 -Force              → 覆盖已存在
param(
  [string]$Project = "",
  [string]$SkillsDir = "",
  [switch]$Dsh,
  [switch]$Force
)

$ErrorActionPreference = "Stop"
$src = Join-Path $PSScriptRoot "agent-auto-test"

if (-not (Test-Path (Join-Path $src "SKILL.md"))) {
  Write-Error "找不到 $src\SKILL.md，请在仓库根目录运行"
  exit 2
}

if ($SkillsDir) {
  $destRoot = $SkillsDir
} elseif ($Dsh) {
  $destRoot = Join-Path $HOME ".dsh\skills"
} elseif ($Project) {
  $destRoot = Join-Path $Project ".codebuddy\skills"
} else {
  $destRoot = Join-Path $HOME ".codebuddy\skills"
}
$dest = Join-Path $destRoot "agent-auto-test"

if ((Test-Path $dest) -and (-not $Force)) {
  Write-Host "已存在：$dest" -ForegroundColor Yellow
  Write-Host "确认要覆盖请加 -Force" -ForegroundColor Yellow
  exit 1
}

New-Item -ItemType Directory -Force -Path $destRoot | Out-Null
if ((Test-Path $dest) -and $Force) { Remove-Item -Recurse -Force $dest }
Copy-Item -Recurse -Force $src $dest

Write-Host "已安装：$dest" -ForegroundColor Green
Write-Host "自检：node .\tools\verify-skill.mjs"
Write-Host "试一下：node `"$dest\bin\aat.mjs`" version --json"
