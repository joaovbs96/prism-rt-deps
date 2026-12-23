<#
.SYNOPSIS
  Downloads the prebuilt dependencies for the Windows CI into <Prefix>:
  oneTBB (tbb), Embree (embree) and the MDL SDK (mdl; headers and DLLs only).
  The versions and the SHA-512 of the oneTBB and Embree archives come from
  pins.json; a mismatch stops the script. The MDL SDK binary release imports
  nvcuda.dll; CI builds the SDK instead (build_mdl_sdk.ps1).
#>
param(
    [Parameter(Mandatory)] [string] $Prefix,
    [string[]] $Components = @("tbb", "embree", "mdl")
)
$ErrorActionPreference = "Stop"
# powershell -File passes "tbb,embree" as one string.
$Components = @($Components | ForEach-Object { $_ -split "," })
Import-Module (Join-Path $PSScriptRoot "deps.psm1") -Force
$deps = Get-PrismDeps
$TbbVersion = $deps.onetbb.version
$EmbreeVersion = $deps.embree.version
$MdlRelease = $deps.mdl_sdk.tag
$MdlBuild = $deps.mdl_sdk.build
$ProgressPreference = "SilentlyContinue"
New-Item -ItemType Directory -Force -Path $Prefix | Out-Null
$tmp = Join-Path $Prefix "_download"
New-Item -ItemType Directory -Force -Path $tmp | Out-Null

function Get-Zip([string] $url, [string] $name, [string] $sha512 = "") {
    $file = Join-Path $tmp $name
    Write-Host "Downloading $url"
    if ($PSVersionTable.PSVersion.Major -ge 7) {
        Invoke-WebRequest -Uri $url -OutFile $file -MaximumRetryCount 3 -RetryIntervalSec 5
    } else {
        Invoke-WebRequest -Uri $url -OutFile $file -UseBasicParsing # Windows PowerShell
    }
    if ($sha512) {
        $hash = (Get-FileHash -LiteralPath $file -Algorithm SHA512).Hash.ToLowerInvariant()
        if ($hash -ne $sha512) { throw "$file has SHA-512 $hash, pins.json says $sha512" }
    }
    return $file
}

# oneTBB: <Prefix>\tbb\oneapi-tbb-<version>\{include,lib,redist}
if ($Components -contains "tbb") {
    $zip = Get-Zip "https://github.com/uxlfoundation/oneTBB/releases/download/v$TbbVersion/oneapi-tbb-$TbbVersion-win.zip" "tbb.zip" $deps.onetbb.windows_sha512
    Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $Prefix "tbb") -Force
    $tbbRoot = Join-Path $Prefix "tbb\oneapi-tbb-$TbbVersion"
    $licences = Join-Path $tbbRoot "share\licenses\onetbb"
    New-Item -ItemType Directory -Force -Path $licences | Out-Null
    Copy-Item -LiteralPath (Join-Path $tbbRoot "LICENSE.txt"), (Join-Path $tbbRoot "third-party-programs.txt") -Destination $licences
}

# Embree: the zip has no top-level folder.
if ($Components -contains "embree") {
    $zip = Get-Zip "https://github.com/embree/embree/releases/download/v$EmbreeVersion/embree-$EmbreeVersion.x64.windows.zip" "embree.zip" $deps.embree.windows_sha512
    Expand-Archive -LiteralPath $zip -DestinationPath (Join-Path $Prefix "embree") -Force
    $licences = Join-Path $Prefix "embree\share\licenses\embree"
    New-Item -ItemType Directory -Force -Path $licences | Out-Null
    Copy-Item -Path (Join-Path $Prefix "embree\doc\LICENSE.txt"), (Join-Path $Prefix "embree\doc\third-party-programs*.txt") -Destination $licences
}

# MDL SDK: keep only what PrismRT compiles and runs against.
if ($Components -contains "mdl") {
$zip = Get-Zip "https://github.com/NVIDIA/MDL-SDK/releases/download/$MdlRelease/MDL-SDK-$MdlRelease-$MdlBuild-nt-x86-64.zip" "mdl.zip"
$mdlTmp = Join-Path $tmp "mdl"
Expand-Archive -LiteralPath $zip -DestinationPath $mdlTmp -Force
$inner = Get-ChildItem $mdlTmp -Directory | Select-Object -First 1
$mdl = Join-Path $Prefix "mdl"
New-Item -ItemType Directory -Force -Path $mdl | Out-Null
foreach ($item in @("include", "bin", "LICENSE.md", "LICENSE_THIRDPARTY.md")) {
    Copy-Item -LiteralPath (Join-Path $inner.FullName $item) -Destination $mdl -Recurse -Force
}
}
Remove-Item -LiteralPath $tmp -Recurse -Force
Get-ChildItem $Prefix -Directory | ForEach-Object { Write-Host "$($_.Name): $((Get-ChildItem $_.FullName -Name | Select-Object -First 8) -join ', ')" }
