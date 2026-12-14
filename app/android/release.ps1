# Build the release before unlocking any signing material.
[CmdletBinding()]
param(
    [Security.SecureString]$Passphrase,
    [switch]$Offline
)
$ErrorActionPreference = 'Stop'
if (!$env:ANDROID_HOME) { $env:ANDROID_HOME = Join-Path $env:LOCALAPPDATA 'Android/Sdk' }
$tools = Join-Path $env:ANDROID_HOME 'build-tools/35.0.0'
$gpg = (Get-Command gpg.exe -ErrorAction SilentlyContinue).Source
if (!$gpg) { $gpg = Join-Path $env:ProgramFiles 'Git/usr/bin/gpg.exe' }
$signing = Join-Path $PSScriptRoot 'signing'
$encrypted = Join-Path $signing 'release.p12.gpg'
$fingerprint = (Get-Content (Join-Path $signing 'certificate.sha256') -Raw).Trim()
if ($fingerprint -notmatch '^[0-9a-f]{64}$') { throw 'Invalid signing certificate fingerprint.' }
foreach ($path in @($gpg, $encrypted, "$tools/apksigner.bat", "$tools/zipalign.exe")) {
    if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Missing file: $path" }
}

$buildArgs = @('-p', $PSScriptRoot, ':app:assembleRelease', '--console=plain')
if ($Offline) { $buildArgs += '--offline' }
& "$PSScriptRoot/gradlew.bat" @buildArgs
if ($LASTEXITCODE) { throw 'Gradle release build failed.' }
$dir = Join-Path $PSScriptRoot 'app/build/outputs/apk/release'
$metadata = Get-Content "$dir/output-metadata.json" -Raw | ConvertFrom-Json
if ($metadata.applicationId -ne 'cn.laozu.helper' -or $metadata.elements.Count -ne 1) {
    throw 'Unexpected release output.'
}
$version = $metadata.elements[0].versionName
if ($version -notmatch '^[0-9]+\.[0-9]+\.[0-9]+$') { throw 'Unexpected versionName.' }
$unsigned = Join-Path $dir 'app-release-unsigned.apk'
& "$tools/zipalign.exe" -c 4 $unsigned
if ($LASTEXITCODE) { throw 'APK alignment check failed.' }

if (!$Passphrase) { $Passphrase = Read-Host 'Release passphrase' -AsSecureString }
$opts = @('--batch','--no-tty','--quiet','--pinentry-mode','loopback','--no-symkey-cache','--passphrase-fd','0')
$temp = Join-Path ([IO.Path]::GetTempPath()) ([guid]::NewGuid().ToString('N') + '.p12')
$signed = Join-Path $dir 'app-release.apk'
try {
    $pin = [Net.NetworkCredential]::new('', $Passphrase).Password
    $pin | & $gpg @opts --output $temp --decrypt $encrypted
    if ($LASTEXITCODE) { throw 'Could not unlock the signing file.' }
    $env:LAOZU_RELEASE_PASS = $pin
    & "$tools/apksigner.bat" sign --ks $temp --ks-key-alias laozu --ks-pass env:LAOZU_RELEASE_PASS --key-pass env:LAOZU_RELEASE_PASS --out $signed $unsigned
    if ($LASTEXITCODE) { throw 'APK signing failed.' }
} finally {
    $pin = $null
    Remove-Item Env:LAOZU_RELEASE_PASS -ErrorAction SilentlyContinue
    if (Test-Path -LiteralPath $temp) { Remove-Item -LiteralPath $temp -Force }
}
$certs = & "$tools/apksigner.bat" verify --print-certs $signed
if ($LASTEXITCODE -or !($certs -match "^Signer #1 certificate SHA-256 digest: $fingerprint$")) {
    throw 'APK signature or signing identity verification failed.'
}
$file = "LaoZu-Helper-$version-release.apk"
$out = Join-Path $PSScriptRoot $file
Copy-Item -LiteralPath $signed -Destination $out -Force
$sha = (Get-FileHash -LiteralPath $out -Algorithm SHA256).Hash.ToLowerInvariant()
Set-Content -LiteralPath "$out.sha256" -Value "$sha  $file" -Encoding ascii
Write-Output "Verified $out" "SHA-256 $sha"
