<#
.SYNOPSIS
  Installs the relocatable CPython of the Windows usdview stack into a versioned prefix:

    <Root>\python-<version>\python\python.exe

.DESCRIPTION
  The Windows twin of scripts/macos/fetch_python_macos.sh: python-build-standalone's install_only
  archive that pins.json names (python.windows_package), checked against its SHA-256. The python
  folder keeps the interpreter's DLLs and Lib apart from the other packages' in the merged prefix.
  Its minor version must be pins.json's python.version: OpenUSD's Python modules and usdview are
  built against it.
#>
param(
    # Downloads.
    [Parameter(Mandatory)] [string] $WorkDir,
    # Where the versioned prefix goes.
    [Parameter(Mandatory)] [string] $Root
)
$ErrorActionPreference = "Stop"
Import-Module (Join-Path $PSScriptRoot "deps.psm1") -Force
$minor = (Get-PrismDeps).python.version
$package = (Get-PrismDeps).python.windows_package
$version = $package.cpython
if (-not $version.StartsWith("$minor.")) { throw "python.windows_package is CPython $version, python.version is $minor" }

New-Item -ItemType Directory -Force -Path (Join-Path $WorkDir "downloads"), $Root | Out-Null
$prefix = Join-Path (Resolve-Path -LiteralPath $Root).Path "python-$version"
if (Test-Path -LiteralPath $prefix) { throw "$prefix exists" }
$archive = Join-Path (Resolve-Path -LiteralPath $WorkDir).Path "downloads\$($package.archive)"
if (-not (Test-Path -LiteralPath $archive)) {
    $url = "https://github.com/astral-sh/python-build-standalone/releases/download/$($package.release)/$($package.archive.Replace('+', '%2B'))"
    & curl.exe -fsSL --retry 3 -o "$archive.part" $url
    if ($LASTEXITCODE) { throw "download of $url failed ($LASTEXITCODE)" }
    Move-Item -LiteralPath "$archive.part" -Destination $archive
}
$digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash.ToLowerInvariant()
if ($digest -ne $package.sha256) { throw "$archive has SHA-256 $digest, pins.json says $($package.sha256)" }

# The archive holds one directory, python. Windows' own tar: another one on PATH may take C: for a host name.
$part = "$prefix.part"
if (Test-Path -LiteralPath $part) { Remove-Item -LiteralPath $part -Recurse -Force }
New-Item -ItemType Directory -Force -Path $part | Out-Null
& "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $part
if ($LASTEXITCODE) { throw "unpacking $archive failed ($LASTEXITCODE)" }
$python = Join-Path $part "python"
# Tcl/Tk (with the zlib only it uses) and what builds on it: OpenUSD and usdview do not use them.
foreach ($relative in @("tcl", "DLLs\_tkinter.*", "DLLs\tcl86t.dll", "DLLs\tk86t.dll", "DLLs\zlib1.dll", "libs\_tkinter.lib",
        "Lib\tkinter", "Lib\idlelib", "Lib\turtledemo", "Lib\turtle.py", "Lib\__pycache__\turtle.*")) {
    Remove-Item -Path (Join-Path $python $relative) -Recurse -Force
}
# The licence (with those of the software CPython incorporates), where the packager collects it.
$licences = Join-Path $part "share\licenses\cpython"
New-Item -ItemType Directory -Force -Path $licences | Out-Null
Copy-Item -LiteralPath (Join-Path $python "LICENSE.txt") -Destination $licences
Move-Item -LiteralPath $part -Destination $prefix

$check = "import sys, ssl, sqlite3, zlib, bz2, lzma, ctypes; assert sys.version.startswith('$version'), sys.version"
& (Join-Path $prefix "python\python.exe") -I -B -c $check
if ($LASTEXITCODE) { throw "the Python in $prefix does not run" }
Write-Host "installed $prefix"
