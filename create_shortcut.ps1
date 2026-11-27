param([Parameter(Mandatory=$true)][string]$ProjectRoot)
$pythonw = Join-Path $ProjectRoot ".venv\Scripts\pythonw.exe"
$launcher = Join-Path $ProjectRoot "nova_launcher.py"
if (-not (Test-Path $pythonw) -or -not (Test-Path $launcher)) { exit 2 }
$desktop = [Environment]::GetFolderPath('DesktopDirectory')
$shortcutPath = Join-Path $desktop "NOVA Desktop.lnk"
$shell = New-Object -ComObject WScript.Shell
$shortcut = $shell.CreateShortcut($shortcutPath)
$shortcut.TargetPath = $pythonw
$shortcut.Arguments = "`"$launcher`""
$shortcut.WorkingDirectory = $ProjectRoot
$shortcut.IconLocation = "$env:SystemRoot\System32\SHELL32.dll,25"
$shortcut.Description = "NOVA local dashboard launcher"
$shortcut.Save()
