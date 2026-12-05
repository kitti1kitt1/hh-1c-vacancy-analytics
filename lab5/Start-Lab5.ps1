param(
    [string]$Csv = 'D:\hh_1c_hw\hh_1c_hw\it_vacancies_2024.csv',
    [string]$Lab2Input = 'D:\rustfs-hw\input',
    [string]$Python = 'D:\hh_1c_hw\hh_1c_hw\.venv\Scripts\python.exe',
    [string]$Kind = ''
)
$ErrorActionPreference = 'Stop'
$repoRoot = $PSScriptRoot
$taskRoot = Split-Path (Split-Path $repoRoot -Parent) -Parent
$kindPath = Join-Path $taskRoot 'work\kind.exe'
if ($Kind) { $kindPath = $Kind }
if (-not (Test-Path -LiteralPath $kindPath)) {
    $kindCommand = Get-Command kind -ErrorAction SilentlyContinue
    if ($kindCommand) { $kindPath = $kindCommand.Source }
}
if (-not (Test-Path -LiteralPath $Python)) { throw "Python not found: $Python" }
if (-not (Test-Path -LiteralPath $Csv)) { throw "Original CSV not found: $Csv" }
if (-not (Test-Path -LiteralPath $kindPath)) { throw 'kind not found. Install kind or pass -Kind C:\path\kind.exe' }
Write-Host 'Creating isolated cluster lab5. Existing Lab 2 and Lab 3 files are read only.'
Write-Host 'This can take 10-25 minutes on first image download. Keep this window open.'
$logPath = Join-Path $repoRoot 'logs\terminal-transcript.txt'
Start-Transcript -LiteralPath $logPath -Force | Out-Null
try {
    & $Python -u (Join-Path $repoRoot 'scripts\run_lab.py') --csv $Csv --lab2-input $Lab2Input --kind $kindPath
    if ($LASTEXITCODE -ne 0) { throw 'Experiment stopped. Give Codex the saved logs to diagnose it.' }
} finally {
    Stop-Transcript | Out-Null
}
