$ErrorActionPreference = 'Stop'
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$vbs = Join-Path $root 'app\scripts\start_service.vbs'
$wscript = Join-Path $env:WINDIR 'System32\wscript.exe'
$key = 'HKCU:\Software\Classes\researchlib'
New-Item -Path $key -Force | Out-Null
Set-ItemProperty -Path $key -Name '(Default)' -Value 'URL:Research Library'
New-ItemProperty -Path $key -Name 'URL Protocol' -Value '' -PropertyType String -Force | Out-Null
$commandKey = Join-Path $key 'shell\open\command'
New-Item -Path $commandKey -Force | Out-Null
$command = '"' + $wscript + '" "' + $vbs + '" "%1"'
Set-ItemProperty -Path $commandKey -Name '(Default)' -Value $command
Write-Host "Protocol installed: researchlib://start"
Write-Host "Command: $command"
