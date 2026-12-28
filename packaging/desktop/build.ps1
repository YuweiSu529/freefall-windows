# Build a console-free WinExe that uses the adjacent Freefall runtime.
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$python = Join-Path $root '.venv\Scripts\python.exe'
$compiler = Join-Path ([Environment]::GetFolderPath('Windows')) 'Microsoft.NET\Framework64\v4.0.30319\csc.exe'
if (-not (Test-Path -LiteralPath $compiler -PathType Leaf)) {
    $compiler = Join-Path ([Environment]::GetFolderPath('Windows')) 'Microsoft.NET\Framework\v4.0.30319\csc.exe'
}
$exe = Join-Path $root 'Freefall.exe'
$ico = Join-Path $root 'Freefall.ico'
& $python -I -B -X utf8 (Join-Path $PSScriptRoot 'icon.py')
if ($LASTEXITCODE -ne 0) { throw 'Unable to build the icon' }
& $compiler /nologo /target:winexe /codepage:65001 /platform:anycpu /optimize+ /reference:System.Windows.Forms.dll "/win32icon:$ico" "/out:$exe" (Join-Path $PSScriptRoot 'Launcher.cs')
if ($LASTEXITCODE -ne 0) { throw 'Unable to build Freefall.exe' }
Get-Item -LiteralPath $exe,$ico | Select-Object FullName,Length
