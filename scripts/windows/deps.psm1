<#
.SYNOPSIS
  Reads pins.json, the list of dependency versions the Windows build scripts use.

.EXAMPLE
  Import-Module ./scripts/windows/deps.psm1
  (Get-PrismDeps).openusd.tag          # v26.08
  Get-PrismImageDepVersion opencolorio # 2.6.0
#>
$script:RepoRoot = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$script:DepsJson = Join-Path $script:RepoRoot "pins.json"

function Get-PrismDeps {
    param([string] $Path = $script:DepsJson)
    return Get-Content -LiteralPath $Path -Raw | ConvertFrom-Json
}

# The version of one of the image libraries (image_deps.packages).
function Get-PrismImageDepVersion {
    param([Parameter(Mandatory)] [string] $Name)
    $package = (Get-PrismDeps).image_deps.packages | Where-Object { $_.name -eq $Name }
    if (-not $package) { throw "pins.json has no image library $Name" }
    return $package.version
}

# The major.minor version of a Python interpreter, and the suffix its builds
# add to prefix and work-folder names: "" for pins.json's version (the
# default), "-py312" for 3.12, so a build for another Python never
# overwrites the stack in use.
# python.exe of an install root (or of a venv: Scripts\python.exe); throws when there is none.
function Get-PrismPythonExe {
    param([Parameter(Mandatory)] [string] $PythonRoot)
    foreach ($relative in @("python.exe", "Scripts\python.exe")) {
        $exe = Join-Path $PythonRoot $relative
        if (Test-Path -LiteralPath $exe) { return $exe }
    }
    throw "python.exe not found in $PythonRoot"
}

function Get-PrismPythonInfo {
    param([Parameter(Mandatory)] [string] $PythonExe)
    $version = (& $PythonExe -c "import sys; print('%d.%d' % sys.version_info[:2])")
    if ($LASTEXITCODE -or -not $version) { throw "Cannot run $PythonExe" }
    $version = "$version".Trim()
    $suffix = if ($version -eq (Get-PrismDeps).python.version) { "" } else { "-py" + $version.Replace(".", "") }
    return [pscustomobject]@{ Version = $version; Suffix = $suffix }
}

# "name==version" for each pip package, in a stable order.
function Get-PrismPipRequirements {
    param([string[]] $Only = @())
    $packages = (Get-PrismDeps).python.packages
    $names = $packages.PSObject.Properties.Name | Sort-Object
    if ($Only.Count) { $names = $names | Where-Object { $Only -contains $_ } }
    return @($names | ForEach-Object { "$_==$($packages.$_)" })
}

# Fails unless the checkout in $Path is at the revision pins.json pins for the repository at $Url.
function Assert-PrismPinnedCommit {
    param([Parameter(Mandatory)] [string] $Path, [Parameter(Mandatory)] [string] $Url)
    $repo = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
    $expected = (& python (Join-Path $repo "scripts/pin_commit.py") $Url)
    if ($LASTEXITCODE -or -not $expected) { throw "no pinned revision for $Url" }
    $actual = (git -C $Path rev-parse HEAD)
    if ("$actual".Trim() -ne "$expected".Trim()) { throw "$Path is at $actual, pins.json pins $expected for $Url" }
}

# Keeps the build machine's folders out of what a Windows dependency build produces. Compiler:
# /d1trimfile drops the work folder from __FILE__ (cl.exe takes the options of CL before its command
# line). Linker: /PDBALTPATH names the PDB by file name only (link.exe takes the options of LINK; %_PDB%
# is expanded by the linker, not by the shell). clang (the MDL SDK's bitcode) reads
# CCC_OVERRIDE_OPTIONS, which adds -ffile-prefix-map to every invocation of the driver.
function Set-PrismBuildPathTrim {
    param([Parameter(Mandatory)] [string] $WorkDir)
    $root = [IO.Path]::GetFullPath($WorkDir).TrimEnd('\')
    $env:CL = ("/d1trimfile:{0}\ {1}" -f $root, $env:CL).Trim()
    $env:LINK = ("/PDBALTPATH:%_PDB% {0}" -f $env:LINK).Trim()
    $env:CCC_OVERRIDE_OPTIONS = ("+-ffile-prefix-map={0}=. +-ffile-prefix-map={1}=." -f $root.Replace('\', '/'), $root)
}

Export-ModuleMember -Function Get-PrismDeps, Get-PrismImageDepVersion, Get-PrismPythonExe, Get-PrismPythonInfo, Get-PrismPipRequirements, Assert-PrismPinnedCommit, Set-PrismBuildPathTrim
