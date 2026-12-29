$ErrorActionPreference='Stop'
try {
 $root='C:\Windows\Temp\sqa-assets'
 & "$root\agent.ps1" -ExpectedSha256 'PINHASH'
 Start-Service QEMU-GA
 if ((Get-Service QEMU-GA).Status -ne 'Running'){throw 'Guest agent not started'}
 $key='HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
 Set-ItemProperty $key AutoAdminLogon '0'
 Remove-ItemProperty $key DefaultPassword -ErrorAction SilentlyContinue
 Remove-ItemProperty $key AutoLogonCount -ErrorAction SilentlyContinue
 Set-LocalUser -Name Administrator -Password (ConvertTo-SecureString ([guid]::NewGuid().ToString('N')+'aA1!') -AsPlainText -Force)
 Disable-LocalUser -Name Administrator
 Remove-Item -LiteralPath 'C:\Windows\Panther\unattend.xml' -Force -ErrorAction SilentlyContinue
 cmd /c 'echo COMPLETE>COM1'
} catch {
 $_ | Out-File C:\Windows\Temp\supervisor-seal-error.log
 cmd /c 'echo FAILED>COM1'
}
