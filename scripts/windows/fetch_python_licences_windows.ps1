<#
.SYNOPSIS
  Installs the licence texts that python-build-standalone's archive lacks:

    <Prefix>\share\licenses\cpython\<file>

.DESCRIPTION
  The Windows twin of scripts/macos/fetch_python_licences_macos.sh: the files of pins.json's
  python_licences, each checked against its SHA-256.
#>
param([Parameter(Mandatory)] [string] $Prefix)
$ErrorActionPreference = "Stop"
Import-Module (Join-Path $PSScriptRoot "deps.psm1") -Force

if (Test-Path -LiteralPath $Prefix) { throw "$Prefix exists" }
$part = "$Prefix.part"
if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Recurse -Force }
$licences = Join-Path $part "share\licenses\cpython"
New-Item -ItemType Directory -Force -Path $licences | Out-Null
foreach ($text in (Get-PrismDeps).python_licences.files) {
    $target = Join-Path $licences $text.file
    & curl.exe -fsSL --retry 3 -o $target $text.url
    if ($LASTEXITCODE) { throw "download of $($text.url) failed ($LASTEXITCODE)" }
    $digest = (Get-FileHash -LiteralPath $target -Algorithm SHA256).Hash.ToLowerInvariant()
    if ($digest -ne $text.sha256) { throw "$($text.url) has SHA-256 $digest, pins.json says $($text.sha256)" }
}
Move-Item -LiteralPath $part -Destination $Prefix
Write-Host "installed $Prefix"
