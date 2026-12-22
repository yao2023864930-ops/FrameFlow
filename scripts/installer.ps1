param(
    [string]$DistPath = "dist",
    [string]$Compiler = "",
    [switch]$FetchCompiler,
    [switch]$TestBuild
)

$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot
Set-Location -LiteralPath $root
$stub = Join-Path $root "build\frameflow-brand"
$distribution = (Resolve-Path -LiteralPath $DistPath).Path
$app = Join-Path $distribution "FrameFlow"
$main = Get-Item -LiteralPath (Join-Path $app "FrameFlow.exe")
$version = $main.VersionInfo.ProductVersion
if ($version -notmatch '^\d+\.\d+\.\d+$' -or $main.VersionInfo.ProductName -ne "FrameFlow") {
    throw "Build the versioned FrameFlow package first."
}
if (!$Compiler) {
    $Compiler = Join-Path $root "build\nsis\nsis-3.13\Bin\makensis.exe"
    if (!(Test-Path -LiteralPath $Compiler) -and $FetchCompiler) {
        $archive = Join-Path $root "build\nsis-3.13.zip"
        Invoke-WebRequest 'https://downloads.sourceforge.net/project/nsis/NSIS%203/3.13/nsis-3.13.zip' -OutFile $archive
        if ((Get-FileHash -Algorithm SHA256 -LiteralPath $archive).Hash -ne "ba63dffc4410ee89193e1cb5a41989991bd77c61068da17e3156d136b7b0b3d8") {
            throw "Unexpected NSIS archive. Refusing to run the installer compiler."
        }
        Expand-Archive -LiteralPath $archive -DestinationPath (Join-Path $root "build\nsis")
    }
}
if (!(Test-Path -LiteralPath $Compiler)) { throw "Specify -Compiler <makensis.exe> or use -FetchCompiler." }

# Uninstall only the packaged files, and only remove directories once empty.
$entries = Get-ChildItem -Force -LiteralPath $app -Recurse
$files = $entries | Where-Object { !$_.PSIsContainer }
$directories = $entries | Where-Object { $_.PSIsContainer } | Sort-Object -Property { $_.FullName.Length } -Descending
$removal = Join-Path $stub "remove-files.nsh"
$guards = Join-Path $stub "check-folders.nsh"
$commands = @()
$checks = @('!insertmacro GuardDirectory "$INSTDIR"')
foreach ($item in $files) {
    $relative = $item.FullName.Substring($app.Length+1).Replace('$','$$')
    $commands += 'Delete "$INSTDIR\' + $relative + '"'
}
foreach ($item in $directories) {
    $relative = $item.FullName.Substring($app.Length+1).Replace('$','$$')
    $commands += 'RMDir "$INSTDIR\' + $relative + '"'
    $checks += '!insertmacro GuardDirectory "$INSTDIR\' + $relative + '"'
}
[IO.File]::WriteAllLines($removal, [string[]]$commands, [Text.Encoding]::UTF8)
[IO.File]::WriteAllLines($guards, [string[]]$checks, [Text.Encoding]::UTF8)
$sizeKb = [math]::Ceiling(($files | Measure-Object -Sum Length).Sum / 1KB)
$name = "FrameFlow-$version-Setup-x64.exe"
$argsList = @("/INPUTCHARSET", "UTF8", "/V2", "/DVERSION=$version", "/DPAYLOAD=$app",
    "/DBRAND=$stub", "/DREMOVE_FILES=$removal", "/DDIR_GUARDS=$guards", "/DSIZE_KB=$sizeKb")
if ($TestBuild) {
    $id = [Guid]::NewGuid().ToString("N")
    $qa = Join-Path $root "artifacts\studio04\setup-$id"
    New-Item -ItemType Directory -Path $qa | Out-Null
    $argsList += @("/DQA_ROOT=$qa", "/DQA_ID=$id")
    $distribution = $qa
}
$output = Join-Path $distribution $name
$argsList += @("/DOUTPUT=$output", (Join-Path $PSScriptRoot "frameflow.nsi"))
& $Compiler @argsList
if ($LASTEXITCODE -ne 0) { throw "Installer compilation failed." }
Get-Item -LiteralPath $output | Select-Object FullName,Length
