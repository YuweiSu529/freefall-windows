# Create a user-local desktop link. Never replace a shortcut to another installation.
$ErrorActionPreference = 'Stop'
$root = [IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..\..'))
$exe = (Get-Item -LiteralPath (Join-Path $root 'Freefall.exe')).FullName
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shell = New-Object -ComObject WScript.Shell
foreach ($file in 'Freefall.lnk','Freefall Desktop.lnk') {
    $path = Join-Path $desktop $file
    $exists = Test-Path -LiteralPath $path
    if ($exists -and ((Get-Item -LiteralPath $path -Force).Attributes -band [IO.FileAttributes]::ReparsePoint)) { continue }
    $link = $shell.CreateShortcut($path)
    if ($exists -and (($link.TargetPath -ne $exe) -or $link.Arguments)) { continue }
    $link.TargetPath = $exe
    $link.WorkingDirectory = $root
    $link.IconLocation = "$exe,0"
    $link.Description = 'Freefall Windows Desktop'
    $link.Save()
    $check = $shell.CreateShortcut($path)
    if ($check.TargetPath -ne $exe -or $check.WorkingDirectory -ne $root -or $check.Arguments) {
        throw 'Shortcut validation failed'
    }
    Write-Output $path
    return
}
throw 'Existing desktop shortcuts belong to another installation. Left them unchanged.'
