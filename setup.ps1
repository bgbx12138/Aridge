param(
    [string]$CodexHome,
    [string]$CodexExe,
    [string]$AgentExe,
    [switch]$Check,
    [switch]$Disable,
    [switch]$Diagnose,
    [switch]$Open,
    [switch]$Uninstall,
    [switch]$Purge,
    [ValidateSet('zh','en')][string]$Lang
)

$ErrorActionPreference = 'Stop'
$flags = @()
if ($CodexHome) { $flags += @('--codex-home', $CodexHome) }
if ($CodexExe) { $flags += @('--codex-exe', $CodexExe) }
if ($AgentExe) { $flags += @('--agent-exe', $AgentExe) }
if ($Check) { $flags += '--check' }
if ($Disable) { $flags += '--disable' }
if ($Diagnose) { $flags += '--diagnose' }
if ($Open) { $flags += '--open' }
if ($Uninstall) { $flags += '--uninstall' }
if ($Purge) { $flags += '--purge' }
if ($Lang) { $flags += @('--lang', $Lang) }
$python = Join-Path $PSScriptRoot 'runtime\python.exe'
$launcher = @()
if (-not (Test-Path -LiteralPath $python -PathType Leaf)) {
    $py = Get-Command py.exe -CommandType Application -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($py) {
        $python = $py.Source
        $launcher = @('-3')
    } else {
        $python = (Get-Command python.exe -CommandType Application -ErrorAction Stop | Select-Object -First 1).Source
    }
}
& $python @launcher -E -s -B -X utf8 (Join-Path $PSScriptRoot 'install.py') @flags
if ($LASTEXITCODE -ne 0) { throw 'Aridge setup failed.' }
