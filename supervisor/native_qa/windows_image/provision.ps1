$ErrorActionPreference = 'Stop'
$assets = 'C:\Windows\Temp\sqa-assets'
$agentHash = (Get-Content "$assets\guest-agent.sha256" -Raw).Trim()
& "$assets\guest_agent_bootstrap.ps1" -ExpectedSha256 $agentHash
Start-Service QEMU-GA
if (!(Get-Service QEMU-GA | Where-Object Status -eq Running)) { throw 'Guest agent is not running' }
# Seal runs as SYSTEM after Packer starts it, outside the WinRM session.
$seal = @'
$ErrorActionPreference = 'Stop'
try {
$key = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
Set-ItemProperty $key AutoAdminLogon '0'
Remove-ItemProperty $key DefaultPassword -ErrorAction SilentlyContinue
Remove-ItemProperty $key AutoLogonCount -ErrorAction SilentlyContinue
Set-LocalUser -Name Administrator -Password (ConvertTo-SecureString ([guid]::NewGuid().ToString('N') + 'aA1!') -AsPlainText -Force)
Disable-LocalUser -Name Administrator
Disable-PSRemoting -Force
Get-ChildItem WSMan:\localhost\Listener | Remove-Item -Recurse -Force
Remove-NetFirewallRule -Name SupervisorTemporaryWinRM -ErrorAction SilentlyContinue
Get-ChildItem Cert:\LocalMachine\My | Where-Object { $_.Subject -eq ('CN=' + $env:COMPUTERNAME) } | Remove-Item -Force
Stop-Service WinRM -Force
Set-Service WinRM -StartupType Disabled
Remove-Item 'C:\Windows\Panther\Unattend.xml','C:\Windows\Panther\Unattend\Unattend.xml' -Force -ErrorAction SilentlyContinue
Unregister-ScheduledTask -TaskName SupervisorSealBase -Confirm:$false
Remove-Item 'C:\Windows\Temp\sqa-assets' -Recurse -Force
shutdown.exe /s /t 0 /f
} catch {
    $_ | Out-File C:\Windows\Temp\supervisor-seal-error.log -Encoding utf8
    exit 1
}
'@
Set-Content -LiteralPath "$assets\seal.ps1" -Value $seal -Encoding UTF8
$action = New-ScheduledTaskAction -Execute 'powershell.exe' -Argument '-NoProfile -NonInteractive -ExecutionPolicy Bypass -File C:\Windows\Temp\sqa-assets\seal.ps1'
$principal = New-ScheduledTaskPrincipal -UserId SYSTEM -LogonType ServiceAccount -RunLevel Highest
Register-ScheduledTask -TaskName SupervisorSealBase -Action $action -Principal $principal -Force | Out-Null
