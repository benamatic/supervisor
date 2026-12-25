# Generic Windows image initialization. Run elevated from trusted installation media.
param([string]$ExpectedSha256)
$ErrorActionPreference = 'Stop'
$media = Split-Path -Parent $MyInvocation.MyCommand.Path
$msi = Join-Path $media 'qemu-ga.msi'
$driver = Join-Path $media 'driver\vioser.inf'
foreach ($file in @($msi, $driver)) {
    if (!(Test-Path -LiteralPath $file -PathType Leaf)) { throw "Missing $file" }
}
if ($ExpectedSha256) {
    if ($ExpectedSha256 -notmatch '^[0-9a-fA-F]{64}$' -or
        (Get-FileHash -LiteralPath $msi -Algorithm SHA256).Hash -ne $ExpectedSha256) {
        throw 'QEMU Guest Agent MSI checksum differs from the pinned resource'
    }
} elseif ((Get-AuthenticodeSignature -LiteralPath $msi).Status -ne 'Valid') {
    throw 'QEMU Guest Agent MSI requires a trusted signature or an authorized pinned checksum'
}
& pnputil.exe /add-driver $driver /install
if ($LASTEXITCODE -notin @(0, 3010)) { throw "Driver installation failed: $LASTEXITCODE" }
$p = Start-Process msiexec.exe -ArgumentList @('/i', ('"' + $msi + '"'), '/qn', '/norestart') -Wait -PassThru
if ($p.ExitCode -notin @(0, 3010)) { throw "Guest agent installation failed: $($p.ExitCode)" }
$service = Get-Service -Name 'QEMU-GA'
Set-Service -Name $service.Name -StartupType Automatic
