param(
    [string]$Csv = 'D:\hh_1c_hw\hh_1c_hw\it_vacancies_2024.csv',
    [string]$DataDir = ''
)
$ErrorActionPreference = 'Stop'
if (-not $DataDir) { $DataDir = Join-Path $PSScriptRoot 'run-data' }
if (Test-Path -LiteralPath (Join-Path $DataDir 'catalog\catalog.db')) {
    throw 'The target catalog already exists. Pass -DataDir with a new empty directory.'
}
if (-not (Test-Path -LiteralPath $Csv)) { throw "CSV not found: $Csv" }
New-Item -ItemType Directory -Force -Path $DataDir | Out-Null
$dataPath = (Resolve-Path -LiteralPath $DataDir).Path
$csvPath = (Resolve-Path -LiteralPath $Csv).Path
& docker build -t hh-lakehouse:local $PSScriptRoot
if ($LASTEXITCODE -ne 0) { throw 'Image build failed.' }
& docker run --rm --cpus=2 --memory=6g -v "${dataPath}:/lakehouse" -v "${csvPath}:/input/vacancies.csv:ro" hh-lakehouse:local --input /input/vacancies.csv
if ($LASTEXITCODE -ne 0) { throw 'Pipeline failed. See the command output.' }
& docker run --rm --cpus=2 --memory=1g -v "${dataPath}:/lakehouse" -v "${csvPath}:/input/vacancies.csv:ro" --entrypoint /opt/venv/bin/python hh-lakehouse:local /app/compare_top10_hw3.py /input/vacancies.csv
if ($LASTEXITCODE -ne 0) { throw 'Independent HW3 comparison failed.' }
& docker run --rm --memory=1g -v "${dataPath}:/lakehouse" --entrypoint /opt/venv/bin/python hh-lakehouse:local /app/export_tables.py
if ($LASTEXITCODE -ne 0) { throw 'Catalog/table export failed.' }
