param(
    [string]$OutputDirectory = "artifacts/verification"
)
$ErrorActionPreference = "Stop"
if (-not $env:TEST_DATABASE_URL -or -not $env:TEST_REDIS_URL) {
    throw "Set TEST_DATABASE_URL and TEST_REDIS_URL to run the full verification suite."
}
New-Item -ItemType Directory -Path $OutputDirectory -Force | Out-Null
python --version | Tee-Object -FilePath "$OutputDirectory/python.txt"
python -m pip freeze | Tee-Object -FilePath "$OutputDirectory/packages.txt"
git rev-parse HEAD | Tee-Object -FilePath "$OutputDirectory/revision.txt"
python -m ruff check src tests migrations 2>&1 | Tee-Object -FilePath "$OutputDirectory/ruff.txt"
if ($LASTEXITCODE -ne 0) { throw "Ruff failed" }
python -m ruff format --check src tests migrations 2>&1 | Tee-Object -FilePath "$OutputDirectory/format.txt"
if ($LASTEXITCODE -ne 0) { throw "Formatting failed" }
python -m pytest -q 2>&1 | Tee-Object -FilePath "$OutputDirectory/pytest.txt"
if ($LASTEXITCODE -ne 0) { throw "Tests failed" }
