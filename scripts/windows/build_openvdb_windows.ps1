<#
.SYNOPSIS
  Builds OpenVDB (the shared core library and the NanoVDB headers) from the source archive that
  pins.json pins (openvdb: repository, tag, source_sha512) into a versioned prefix:

    <Root>\openvdb-<version>

.DESCRIPTION
  The Windows twin of scripts/linux/build_openvdb_linux.sh: no Python, binaries, AX or NanoVDB
  tools; RelWithDebInfo, as the other prefixes. OpenVDB compiles its own reduced Blosc and LZ4 and
  its own half type; it links oneTBB (-TbbRoot) and the image libraries' zlib and Zstd
  (-ImageDepsPrefix). A consumer of the installed prefix (scripts/openvdb_check) writes and reads a
  .vdb and samples it through NanoVDB before the prefix is accepted.
#>
param(
    # Download, sources and build tree. A short folder of its own, not under a user profile.
    [Parameter(Mandatory)] [string] $WorkDir,
    # Where the versioned prefix goes.
    [Parameter(Mandatory)] [string] $Root,
    # oneTBB root (with lib\cmake\tbb).
    [Parameter(Mandatory)] [string] $TbbRoot,
    # The image libraries' prefix (zlib, Zstd).
    [Parameter(Mandatory)] [string] $ImageDepsPrefix,
    [int] $Jobs = 4,
    [string] $Configuration = "RelWithDebInfo"
)
$ErrorActionPreference = "Stop"
Import-Module (Join-Path $PSScriptRoot "deps.psm1") -Force
$openvdb = (Get-PrismDeps).openvdb
$check = Join-Path (Split-Path -Parent $PSScriptRoot) "openvdb_check"
function Fwd([string] $path) { return $path.Replace('\', '/') }
if (-not (Test-Path -LiteralPath (Join-Path $TbbRoot "lib\cmake\tbb\TBBConfig.cmake"))) { throw "Not a oneTBB root: $TbbRoot" }
foreach ($header in @("zlib.h", "zstd.h")) {
    if (-not (Test-Path -LiteralPath (Join-Path $ImageDepsPrefix "include\$header"))) { throw "no $header under $ImageDepsPrefix" }
}
New-Item -ItemType Directory -Force -Path $WorkDir, $Root | Out-Null
$WorkDir = (Resolve-Path -LiteralPath $WorkDir).Path
$prefix = Join-Path (Resolve-Path -LiteralPath $Root).Path "openvdb-$($openvdb.version)"
if (Test-Path -LiteralPath $prefix) { throw "$prefix exists" }
Set-PrismBuildPathTrim -WorkDir $WorkDir
foreach ($headerRoot in @($TbbRoot, $ImageDepsPrefix)) {
    $env:CL = ("/d1trimfile:{0}\ {1}" -f [IO.Path]::GetFullPath($headerRoot).TrimEnd('\'), $env:CL).Trim()
}
# One library holds nearly all sources: cl.exe compiles them in parallel, at most $Jobs at once.
$env:_CL_ = "/MP$Jobs"
# A user-wide `vcpkg integrate install` would add vcpkg's headers and libraries to every project.
$env:VCPkgLocalAppDataDisabled = "1"

function Run([string] $what, [scriptblock] $block) {
    $log = Join-Path $WorkDir "openvdb.$what.log"
    # Windows PowerShell turns redirected native stderr into terminating errors under "Stop"; the
    # exit code is the real verdict.
    $saved = $ErrorActionPreference; $ErrorActionPreference = "Continue"
    $global:LASTEXITCODE = 0
    try { & $block *> $log } finally { $ErrorActionPreference = $saved }
    if ($LASTEXITCODE) { Get-Content -LiteralPath $log -Tail 40; throw "openvdb $what failed: $LASTEXITCODE" }
}

$archive = Join-Path $WorkDir "openvdb-$($openvdb.tag).tar.gz"
if (-not (Test-Path -LiteralPath $archive)) {
    $url = "https://github.com/$($openvdb.repository)/archive/$($openvdb.tag).tar.gz"
    & curl.exe -fsSL --retry 3 -o "$archive.part" $url
    if ($LASTEXITCODE) { throw "download of $url failed ($LASTEXITCODE)" }
    Move-Item -LiteralPath "$archive.part" -Destination $archive
}
$digest = (Get-FileHash -LiteralPath $archive -Algorithm SHA512).Hash.ToLowerInvariant()
if ($digest -ne $openvdb.source_sha512) { throw "$archive has SHA-512 $digest, pins.json says $($openvdb.source_sha512)" }
$source = Join-Path $WorkDir "openvdb-$($openvdb.version)"
$build = Join-Path $WorkDir "openvdb-build"
$checkBuild = Join-Path $WorkDir "openvdb-check"
foreach ($folder in @($source, $build, $checkBuild)) {
    if (Test-Path -LiteralPath $folder) { Remove-Item -LiteralPath $folder -Recurse -Force }
}
New-Item -ItemType Directory -Force -Path $source | Out-Null
# Symbolic links among the test files need a privilege to create; any other message is an error.
$ErrorActionPreference = "Continue"
$messages = & "$env:SystemRoot\System32\tar.exe" -xzf $archive -C $source --strip-components=1 2>&1 | ForEach-Object { "$_" }
$ErrorActionPreference = "Stop"
$other = @($messages | Where-Object { $_ -and $_ -notmatch "Can't create|Error exit delayed" })
if ($other.Count) { throw "unpacking $archive failed: $($other -join '; ')" }

$generator = @("-G", "Visual Studio 17 2022", "-A", "x64")
Write-Host "OpenVDB $($openvdb.version) -> $prefix (oneTBB $TbbRoot)"
# Find modules before config files: OpenVDB links the target of its own Zstd module.
Run "configure" {
    cmake -S $source -B $build @generator "-DCMAKE_INSTALL_PREFIX=$(Fwd $prefix)" -DCMAKE_INSTALL_LIBDIR=lib `
        "-DCMAKE_PREFIX_PATH=$(Fwd $ImageDepsPrefix)" "-DTBB_DIR=$(Fwd $TbbRoot)/lib/cmake/tbb" `
        -DCMAKE_FIND_PACKAGE_PREFER_CONFIG=OFF -DCMAKE_FIND_PACKAGE_NO_PACKAGE_REGISTRY=ON `
        -DOPENVDB_BUILD_CORE=ON -DOPENVDB_CORE_SHARED=ON -DOPENVDB_CORE_STATIC=OFF `
        -DOPENVDB_BUILD_BINARIES=OFF -DOPENVDB_BUILD_PYTHON_MODULE=OFF -DOPENVDB_BUILD_UNITTESTS=OFF `
        -DOPENVDB_BUILD_DOCS=OFF -DOPENVDB_BUILD_AX=OFF -DOPENVDB_BUILD_HOUDINI_PLUGIN=OFF `
        -DOPENVDB_BUILD_MAYA_PLUGIN=OFF -DOPENVDB_ENABLE_UNINSTALL=OFF `
        -DOPENVDB_BUILD_NANOVDB=ON -DNANOVDB_BUILD_TOOLS=OFF -DNANOVDB_BUILD_UNITTESTS=OFF `
        -DNANOVDB_BUILD_EXAMPLES=OFF -DNANOVDB_BUILD_PYTHON_MODULE=OFF -DNANOVDB_USE_OPENVDB=ON `
        -DNANOVDB_USE_BLOSC=OFF -DNANOVDB_USE_CUDA=OFF -DNANOVDB_ALLOW_FETCHCONTENT=OFF `
        -DUSE_ZLIB=ON -DUSE_ZSTD=ON -DUSE_EXR=OFF -DUSE_IMATH_HALF=OFF -DUSE_PNG=OFF -DUSE_AX=OFF `
        -DUSE_CCACHE=OFF -DUSE_PKGCONFIG=OFF
}
Run "build" { cmake --build $build --config $Configuration --parallel $Jobs }
Run "install" { cmake --install $build --config $Configuration }

$licences = Join-Path $prefix "share\licenses\openvdb"
New-Item -ItemType Directory -Force -Path $licences | Out-Null
$blosc = Join-Path $source "ext\blosc\openvdb\ext\blosc"
Copy-Item -LiteralPath (Join-Path $source "LICENSE"), (Join-Path $source "ext\THIRD-PARTY.md") -Destination $licences
Copy-Item -LiteralPath (Join-Path $blosc "LICENSE.txt") -Destination (Join-Path $licences "LICENSE.blosc.txt")
Copy-Item -LiteralPath (Join-Path $blosc "LICENSES\FASTLZ.txt") -Destination (Join-Path $licences "LICENSE.fastlz.txt")
Copy-Item -LiteralPath (Join-Path $blosc "lz4\LICENSE") -Destination (Join-Path $licences "LICENSE.lz4.txt")

$dll = Join-Path $prefix "bin\openvdb.dll"
if (-not (Test-Path -LiteralPath $dll)) { throw "no $dll" }
# The process loads one oneTBB and zlib: OpenVDB links them and installs none. Its code calls nothing
# of Zstd yet, so the linker leaves that import out.
$imports = [Text.Encoding]::ASCII.GetString([IO.File]::ReadAllBytes($dll))
foreach ($name in @("tbb12.dll", "z.dll")) {
    if (-not $imports.Contains($name)) { throw "openvdb.dll does not link $name" }
}
$others = @(Get-ChildItem -LiteralPath (Join-Path $prefix "bin") -Filter *.dll | Where-Object { $_.Name -ne "openvdb.dll" })
if ($others.Count) { throw "$prefix\bin has other DLLs: $($others.Name -join ', ')" }
foreach ($header in @("NanoVDB.h", "tools\CreateNanoGrid.h")) {
    if (-not (Test-Path -LiteralPath (Join-Path $prefix "include\nanovdb\$header"))) { throw "no nanovdb\$header in $prefix" }
}

# A consumer of the installed prefix, through its CMake config.
Run "check-configure" {
    cmake -S $check -B $checkBuild @generator "-DCMAKE_PREFIX_PATH=$(Fwd $prefix);$(Fwd $ImageDepsPrefix)" `
        "-DTBB_DIR=$(Fwd $TbbRoot)/lib/cmake/tbb"
}
Run "check-build" { cmake --build $checkBuild --config $Configuration }
$env:PATH = "$prefix\bin;$ImageDepsPrefix\bin;$TbbRoot\redist\intel64\vc14;$env:PATH"
& "$checkBuild\$Configuration\openvdb_check.exe" (Join-Path $checkBuild "check.vdb")
if ($LASTEXITCODE) { throw "the OpenVDB consumer check failed ($LASTEXITCODE)" }
Write-Host "built $prefix"
