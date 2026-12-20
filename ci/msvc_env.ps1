# Exports the Visual Studio x64 build environment of the runner to the following steps of the job.
$ErrorActionPreference = "Stop"
$vswhere = Join-Path ${env:ProgramFiles(x86)} "Microsoft Visual Studio\Installer\vswhere.exe"
$install = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $install) { throw "no Visual Studio with the C++ x64 tools found" }
$vcvars = Join-Path $install "VC\Auxiliary\Build\vcvars64.bat"
cmd /c "`"$vcvars`" >nul && set" | ForEach-Object {
    # PowerShell 7's module path would make the build scripts' Windows PowerShell load its modules.
    if ($_ -match '^([^=]+)=(.*)$' -and $Matches[1] -ne 'PSModulePath' -and $Matches[1] -notlike 'POWERSHELL_*') { "$($Matches[1])=$($Matches[2])" | Add-Content -LiteralPath $env:GITHUB_ENV -Encoding utf8 }
}
