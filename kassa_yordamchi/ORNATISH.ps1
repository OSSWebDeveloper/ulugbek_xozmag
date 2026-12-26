$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot
$config = Get-Content -Raw -LiteralPath (Join-Path $source 'kassa.json') | ConvertFrom-Json
$target = Join-Path $env:LOCALAPPDATA 'BizaroPOS-Kassa'
New-Item -ItemType Directory -Path $target -Force | Out-Null
$oldPython = Join-Path $target 'runtime\pythonw.exe'
Get-CimInstance Win32_Process -Filter "Name='pythonw.exe'" | Where-Object { $_.ExecutablePath -eq $oldPython -and $_.CommandLine.Contains((Join-Path $target 'agent.py')) } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }

Copy-Item -Path (Join-Path $source '*') -Destination $target -Force -Recurse
$runtime = Join-Path $target 'runtime'
Expand-Archive -LiteralPath (Join-Path $target 'python.zip') -DestinationPath $runtime -Force
$python = Join-Path $runtime 'pythonw.exe'
$desktop = [Environment]::GetFolderPath('Desktop')
Remove-Item -LiteralPath (Join-Path $desktop 'BizaroPOS Kassa.lnk') -ErrorAction SilentlyContinue
Remove-Item -LiteralPath (Join-Path $desktop 'Xozmag Kassa.lnk') -ErrorAction SilentlyContinue
$shell = New-Object -ComObject WScript.Shell
Remove-Item -LiteralPath (Join-Path $desktop 'Xozmag Kassa (by network).lnk') -ErrorAction SilentlyContinue
$shortcut = $shell.CreateShortcut((Join-Path $desktop 'BizaroPOS Xozmag Kassa.lnk'))
$shortcut.TargetPath = $python
$shortcut.Arguments = '"' + (Join-Path $target 'agent.py') + '"'
$shortcut.WorkingDirectory = $target
$shortcut.IconLocation = (Join-Path $target 'bizaropos.ico') + ',0'
$shortcut.Description = ''
$shortcut.Save()
# Windows'ga kirishda avtomatik ishga tushish (joriy foydalanuvchi, admin kerak emas)
Set-ItemProperty -Path 'HKCU:\Software\Microsoft\Windows\CurrentVersion\Run' -Name 'XozmagKassa' -Value ('"' + $python + '" "' + (Join-Path $target 'agent.py') + '" --avto')
Remove-Item -LiteralPath (Join-Path $target 'yopilgan') -ErrorAction SilentlyContinue
Start-Process -FilePath $python -ArgumentList $shortcut.Arguments -WorkingDirectory $target -WindowStyle Hidden
Write-Output 'Tayyor. Desktopdagi BizaroPOS Xozmag Kassa yorlig''i bilan oching.'
