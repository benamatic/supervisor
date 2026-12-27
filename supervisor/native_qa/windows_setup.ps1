# Run as SYSTEM through QEMU Guest Agent on the owned preparation overlay.
$ErrorActionPreference = 'Stop'
$base = 'C:\ProgramData\SupervisorNative'
$runtime = 'C:\SupervisorRuntime'
$bootstrap = 'C:\ProgramData\SupervisorBootstrap'
$account = 'SupervisorRunner'
try {
    $step = 'runtime and protected directories'
    # A supplied managed image may already run the node from this runtime.
    # This script runs only on the owned preparation overlay.
    $existing = Get-ScheduledTask -TaskName 'Supervisor Restricted Node' -ErrorAction SilentlyContinue
    if ($existing) { Stop-ScheduledTask -TaskName 'Supervisor Restricted Node' -ErrorAction SilentlyContinue }
    $step = 'create protected directories'
    New-Item -ItemType Directory -Force $base, $runtime | Out-Null
    & icacls $base /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' | Out-Null
    if ($LASTEXITCODE) { throw 'Protect node directory ACL' }
    $step = 'full native hibernation readiness'
    $powercfg = Join-Path $env:SystemRoot 'System32\powercfg.exe'
    if (!(Test-Path -LiteralPath $powercfg -PathType Leaf)) { throw 'Power configuration tool unavailable' }
    & $powercfg /hibernate on | Out-Null
    if ($LASTEXITCODE) { throw 'Enable owned guest hibernation' }
    & $powercfg /hibernate /type full | Out-Null
    if ($LASTEXITCODE) { throw 'Require full owned guest hibernation' }
    $power = (& $powercfg /a | Out-String)
    if ($LASTEXITCODE -or (($power -split 'The following sleep states are not available')[0] -notmatch '(?m)^\s*Hibernate\s*$')) {
        throw 'Full native hibernation is unavailable'
    }
    $step = 'verify or expand Python runtime'
    $python = "$runtime\python.exe"
    if (!(Test-Path $python) -or (Get-FileHash $python -Algorithm SHA256).Hash.ToLowerInvariant() -ne '5341746f92483a93e44c313de830f2fba2956f0759094404a16b2fed06c9a2ed') {
        Expand-Archive -Force "$bootstrap\python.zip" $runtime
    }
    $step = 'protect runtime and update observers' 
    & icacls $runtime /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' '*S-1-5-32-545:(OI)(CI)RX' | Out-Null
    if ($LASTEXITCODE) { throw 'Protect runtime ACL' }
    Copy-Item "$bootstrap\bundle\supervisor\native_qa\windows_session_worker.py" "$runtime\session_worker.py"
    Copy-Item "$bootstrap\bundle\supervisor\native_qa\uia.ps1" "$runtime\uia.ps1"
    $python = "$runtime\python.exe"
    if (!(Test-Path $python)) { throw 'Python archive must contain python.exe at its root' }
    & $python -I -c 'import ssl,sqlite3,ctypes'
    if ($LASTEXITCODE) { throw 'Verify Python standard library and TLS' }
    $step = 'restricted account and credential enrollment'
    $passwordFile = "$base\runner-password"
    if (!(Test-Path $passwordFile)) {
        $password = [guid]::NewGuid().ToString('N') + 'aA1!'
        $secure = ConvertTo-SecureString $password -AsPlainText -Force
        if (Get-LocalUser -Name $account -ErrorAction SilentlyContinue) {
            throw 'Existing runner account has no managed password; inspect the authorized base'
        }
        New-LocalUser -Name $account -Password $secure -PasswordNeverExpires -UserMayNotChangePassword | Out-Null
        [IO.File]::WriteAllText($passwordFile, $password)
    } else {
        $password = [IO.File]::ReadAllText($passwordFile).Trim()
        if (!(Get-LocalUser -Name $account -ErrorAction SilentlyContinue)) { throw 'Managed runner account missing' }
    }
    $user = Get-LocalUser -Name $account
    $observerName = 'SupervisorObserver'
    $observerPasswordFile = "$base\observer-password"
    if (!(Test-Path $observerPasswordFile)) {
        if (Get-LocalUser -Name $observerName -ErrorAction SilentlyContinue) {
            throw 'Existing observer account has no managed password'
        }
        $observerPassword = [guid]::NewGuid().ToString('N') + 'aA1!'
        $observerSecure = ConvertTo-SecureString $observerPassword -AsPlainText -Force
        New-LocalUser -Name $observerName -Password $observerSecure -PasswordNeverExpires -UserMayNotChangePassword | Out-Null
        [IO.File]::WriteAllText($observerPasswordFile, $observerPassword)
        Remove-Variable observerPassword, observerSecure
    }
    $observerUser = Get-LocalUser -Name $observerName
    if (!$observerUser -or (Get-LocalGroupMember -Group 'Administrators' | Where-Object { $_.SID -eq $observerUser.SID })) {
        throw 'Observer must be an unprivileged managed account'
    }
    $users = Get-LocalGroup -SID 'S-1-5-32-545'
    if (!(Get-LocalGroupMember -Group $users | Where-Object { $_.SID -eq $user.SID })) {
        Add-LocalGroupMember -Group $users -Member $account
    }
    if ((Get-LocalGroupMember -Group 'Administrators' | Where-Object { $_.SID -eq $user.SID })) {
        throw 'Runner must not be an administrator'
    }
    $step = 'filesystem and network isolation'
    $root = 'C:\SupervisorJobs'
    New-Item -ItemType Directory -Force $root | Out-Null
    & icacls $root /inheritance:r /grant:r '*S-1-5-18:(OI)(CI)F' '*S-1-5-32-544:(OI)(CI)F' ("*" + $user.SID.Value + ':(OI)(CI)M') | Out-Null
    if ($LASTEXITCODE) { throw 'Configure restricted job directory ACL' }
    $sentinel = "$base\sentinel"
    [IO.File]::WriteAllText($sentinel, 'Supervisor protected sentinel')
    # QEMU exposes this sink only in disposable Windows guests.
    $rule = 'Supervisor runner outbound isolation'
    Get-NetFirewallRule -DisplayName $rule -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName $rule -Direction Outbound -Action Block -Profile Any `
        -LocalUser ("D:(A;;CC;;;" + $user.SID.Value + ")") | Out-Null
    Get-NetFirewallRule -DisplayName 'Supervisor observer outbound isolation' -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    New-NetFirewallRule -DisplayName 'Supervisor observer outbound isolation' -Direction Outbound -Action Block -Profile Any `
        -LocalUser ("D:(A;;CC;;;" + $observerUser.SID.Value + ")") | Out-Null
    $inbound = 'Supervisor companion coordinator access'
    Get-NetFirewallRule -DisplayName $inbound -ErrorAction SilentlyContinue | Remove-NetFirewallRule
    # QEMU user networking forwards the coordinator connection from its gateway.
    # Permit only the companion runtime and port; TLS still authenticates the client.
    New-NetFirewallRule -DisplayName $inbound -Direction Inbound -Protocol TCP -LocalPort 9443 `
        -Program $python -RemoteAddress 10.0.2.2 -Action Allow -Profile Any | Out-Null
    $step = 'companion configuration and installation'
    $config = @{
        build_account = @{ name = "$env:COMPUTERNAME\$account"; password_file = $passwordFile }
        observer_account = @{ name = "$env:COMPUTERNAME\$observerName"; password_file = $observerPasswordFile }
        build_sentinel = $sentinel; build_network_probe = @('10.0.2.100', 9444)
        allow_approved_build_contracts = $true
        allow_recovery_leases = $true
        allow_hibernate_broker = $true
        build_root = $root; build_python = $python
        build_path = "$runtime;$env:SystemRoot\System32;$env:SystemRoot\System32\WindowsPowerShell\v1.0"
        builds = @{
            'setup-build' = @{
                toolchain_command = @($python, '-I', '-c', "print('supervisor-fixture-v1')")
                toolchain = 'supervisor-fixture-v1'
                command = @($python, '-I', '-c', "from pathlib import Path; Path('artifact.txt').write_text('ready')")
                output = 'artifact.txt'; timeout = 30
            }
        }
    } | ConvertTo-Json -Depth 10
    [IO.File]::WriteAllText("$bootstrap\restricted.json", $config)
    $companion = Start-Process -FilePath $python -ArgumentList @('-B', "$bootstrap\bundle\tools\native_companion.py", 'install', '--root', "$base\node", '--restricted-config', "$bootstrap\restricted.json", '--prepare-guest', '--authorize', '--accept-licenses') `
        -RedirectStandardOutput "$base\companion-stdout.log" -RedirectStandardError "$base\companion-stderr.log" -Wait -PassThru
    if ($companion.ExitCode) { throw 'Install authenticated companion' }
    $step = 'interactive session and startup tasks'
    # The privileged node starts at boot. The restricted user owns the interactive desktop.
    $action = New-ScheduledTaskAction -Execute $python -Argument ('-B "' + $bootstrap + '\bundle\tools\native_node.py" --config "' + $base + '\node\node.json"')
    $principal = New-ScheduledTaskPrincipal -UserId 'SYSTEM' -LogonType ServiceAccount -RunLevel Highest
    Register-ScheduledTask -TaskName 'Supervisor Restricted Node' -Action $action -Trigger (New-ScheduledTaskTrigger -AtStartup) -Principal $principal -Force | Out-Null
    Unregister-ScheduledTask -TaskName 'Supervisor Native QA' -Confirm:$false -ErrorAction SilentlyContinue
    Add-Type -TypeDefinition @'
using System;
using System.Runtime.InteropServices;
public static class SupervisorLogonSecret {
    [StructLayout(LayoutKind.Sequential)] struct StringValue { public ushort Length, MaximumLength; public IntPtr Buffer; }
    [StructLayout(LayoutKind.Sequential)] struct Attributes {
        public int Length; public IntPtr RootDirectory, ObjectName; public uint AttributesFlags;
        public IntPtr SecurityDescriptor, SecurityQualityOfService;
    }
    [DllImport("advapi32.dll")] static extern uint LsaOpenPolicy(IntPtr system, ref Attributes a, uint access, out IntPtr handle);
    [DllImport("advapi32.dll")] static extern uint LsaStorePrivateData(IntPtr handle, ref StringValue key, ref StringValue value);
    [DllImport("advapi32.dll")] static extern uint LsaClose(IntPtr handle);
    static StringValue Make(string s) {
        return new StringValue {Length=checked((ushort)(s.Length*2)), MaximumLength=checked((ushort)((s.Length+1)*2)), Buffer=Marshal.StringToHGlobalUni(s)};
    }
    public static void Store(string password) {
        var a=new Attributes(); a.Length=Marshal.SizeOf(typeof(Attributes));
        IntPtr h; uint result=LsaOpenPolicy(IntPtr.Zero,ref a,0x20,out h);
        if(result!=0) throw new Exception("Open LSA policy: "+result);
        var key=Make("DefaultPassword"); var value=Make(password);
        try { result=LsaStorePrivateData(h,ref key,ref value); if(result!=0) throw new Exception("Store LSA secret: "+result); }
        finally { Marshal.FreeHGlobal(key.Buffer); Marshal.ZeroFreeGlobalAllocUnicode(value.Buffer); LsaClose(h); }
    }
}
'@
    [SupervisorLogonSecret]::Store($password)
    Remove-Variable password
    $key = 'HKLM:\SOFTWARE\Microsoft\Windows NT\CurrentVersion\Winlogon'
    Set-ItemProperty $key DefaultUserName $account
    Set-ItemProperty $key DefaultDomainName $env:COMPUTERNAME
    Remove-ItemProperty $key DefaultPassword -ErrorAction SilentlyContinue
    Remove-ItemProperty $key AutoLogonCount -ErrorAction SilentlyContinue
    Set-ItemProperty $key AutoAdminLogon '1'
    # Bootstrap files contain privileged enrollment material and stay administrator-only.
    Remove-Item "$bootstrap\setup.zip", "$bootstrap\python.zip", "$bootstrap\restricted.json" -Force
    [IO.File]::WriteAllText("$base\setup-result", 'ready')
} catch {
    # Do not include command arguments or credential material in diagnostics.
    [IO.File]::WriteAllText("$base\setup-result", ('failed during ' + $step + ' at line ' + $_.InvocationInfo.ScriptLineNumber + ': ' + $_.Exception.GetType().Name + ' (HRESULT ' + $_.Exception.HResult + '); inspect the guest setup script and authorized base'))
    exit 1
}
