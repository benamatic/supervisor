param(
    [ValidateSet("batch","batch-broken")][string]$Case="batch",
    [Parameter(Mandatory)][string]$Kit,
    [Parameter(Mandatory)][ValidatePattern("^[0-9a-fA-F]{64}$")][string]$Digest
)
$ErrorActionPreference = "Stop"
$originalKit = $env:SUPERVISOR_QA_WINDOWS_KIT
$originalDigest = $env:SUPERVISOR_QA_WINDOWS_KIT_SHA256
try {
    $path = (Resolve-Path -LiteralPath $Kit).Path
    if ((Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash -ne $Digest) {
        throw "The Windows QA toolkit does not match the operator pin."
    }
    $env:SUPERVISOR_QA_WINDOWS_KIT = $path
    $env:SUPERVISOR_QA_WINDOWS_KIT_SHA256 = $Digest.ToLowerInvariant()
    python -B (Join-Path $PSScriptRoot "qa_lab.py") $Case
    if ($LASTEXITCODE -ne 0) { throw "Windows QA lab failed. Review the printed trial and ledger." }
} finally {
    $env:SUPERVISOR_QA_WINDOWS_KIT = $originalKit
    $env:SUPERVISOR_QA_WINDOWS_KIT_SHA256 = $originalDigest
}
