"""Stage pinned Python source for a restricted, disposable Windows desktop."""
import hashlib
import os
from pathlib import Path, PurePosixPath
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import zipfile
from functools import lru_cache

from . import contracts, flaui_stage
from .build import Builds, sha, relative

# Compile only this fixed adapter. Candidate files are data, never compiler inputs.
# The existing node runs the staging step and launch as its limited desktop user.
ADAPTER = r"""
using System;
using System.IO;
using System.IO.Compression;
using System.Diagnostics;
using System.Reflection;
using System.Drawing;
using System.Runtime.InteropServices;
using System.Text.RegularExpressions;
using System.Windows.Forms;
using System.IO.Ports;
using System.IO.Pipes;
using System.Security.AccessControl;
#if SUPERVISOR_SPEECH
using System.Speech.Synthesis;
using System.Speech.Recognition;
#endif
class SupervisorGuestTools : Form {
    [DllImport("user32.dll")] static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] static extern bool SetForegroundWindow(IntPtr hwnd);
    [DllImport("user32.dll")] static extern IntPtr WindowFromPoint(Point point);
    [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd, out uint pid);
    [DllImport("user32.dll")] static extern bool SetCursorPos(int x, int y);
    [DllImport("user32.dll")] static extern void mouse_event(uint flags, uint x, uint y, uint data, UIntPtr extra);
    [DllImport("user32.dll")] static extern void keybd_event(byte key, byte scan, uint flags, UIntPtr extra);
    [DllImport("winmm.dll")] static extern uint waveInGetNumDevs();
    [DllImport("winmm.dll")] static extern uint waveOutGetNumDevs();
    static volatile Process target;
    static volatile IntPtr relaunchButton, alternateButton;
    string lastToken = "";
    protected override bool ShowWithoutActivation { get { return true; } }
    SupervisorGuestTools() {
        ShowInTaskbar=false;
        FormBorderStyle=FormBorderStyle.FixedToolWindow;
        StartPosition=FormStartPosition.Manual;
        Location=new Point(-8000,-8000);
        Size=new Size(320,140);
        Text="SupervisorTools serial pending";
        var input=new TextBox();
        input.Name="SupervisorGuestTool";
        input.AccessibleName="SupervisorGuestTool";
        input.Width=200;
        Controls.Add(input);
        Shown+=delegate {
            var thread=new System.Threading.Thread(Serve);
            thread.IsBackground=true;
            thread.Start();
        };
    }
    void Status(string status) {
        if(!IsDisposed) BeginInvoke((Action)delegate { Text="SupervisorTools serial "+status; });
    }
    void ServeSandbox() {
        using(var stream=new FileStream(@"C:\Candidate\commands",FileMode.OpenOrCreate,FileAccess.ReadWrite,FileShare.ReadWrite))
        using(var input=new StreamReader(stream,System.Text.Encoding.ASCII)){
            while(true){
                string line=input.ReadLine();
                if(line==null){System.Threading.Thread.Sleep(35);continue;}
                if(line.Length<18 || line.Length>512 || line[16]!=' ') continue;
                string token=line.Substring(0,16);
                if(!Regex.IsMatch(token,@"\A[0-9a-f]{16}\z") || token==lastToken) continue;
                lastToken=token;
                string result;
                try { result=Run(line.Substring(17)); }
                catch(Exception e){result="unavailable "+e.GetType().Name;}
                if(result.Length>24000) result="unavailable diagnostic output too large";
                File.WriteAllText(@"C:\Feed\"+token,result.Replace('\n',' ').Replace('\r',' ')+"\n");
            }
        }
    }
    void Serve() {
        if(Environment.GetEnvironmentVariable("SUPERVISOR_SANDBOX_CHANNEL")=="1"){
            try { ServeSandbox(); } catch(Exception e){Status("unavailable "+e.GetType().Name);}
            return;
        }
        try {
            using(var port=new SerialPort("COM1",115200,Parity.None,8,StopBits.One)) {
                port.ReadTimeout=300; port.WriteTimeout=12000; port.NewLine="\n";
                port.Encoding=System.Text.Encoding.UTF8;
                port.DtrEnable=true; port.RtsEnable=true;
                port.Open();
                Status("ready");
                while(true) {
                    string line;
                    try { line=port.ReadLine().TrimEnd('\r'); }
                    catch(TimeoutException) { continue; }
                    if(line.Length<18 || line.Length>512 || line[16]!=' ') continue;
                    string token=line.Substring(0,16), command=line.Substring(17);
                    if(!Regex.IsMatch(token,@"\A[0-9a-f]{16}\z") || token==lastToken) continue;
                    lastToken=token;
                    string result;
                    try { result=Run(command); }
                    catch(Exception e) { result="unavailable "+e.GetType().Name; }
                    result=result.Replace('\r',' ').Replace('\n',' ');
                    if(result.Length>24000) result="unavailable diagnostic output too large";
                    port.WriteLine(token+" "+result);
                }
            }
        } catch(Exception e) { Status("unavailable "+e.GetType().Name); }
    }
    static string AudioInventory() {
        string voices="unavailable", recognizers="unavailable";
#if SUPERVISOR_SPEECH
        try { using(var speech=new SpeechSynthesizer()) voices=speech.GetInstalledVoices().Count.ToString(); }
        catch(Exception e) { voices=e.GetType().Name; }
        try { recognizers=SpeechRecognitionEngine.InstalledRecognizers().Count.ToString(); }
        catch(Exception e) { recognizers=e.GetType().Name; }
#endif
        return "inputs="+waveInGetNumDevs()+" outputs="+waveOutGetNumDevs()+" voices="+voices+" recognizers="+recognizers;
    }
    static string AudioSample() {
        // Controlled sample only, never use microphone or physical playback.
#if SUPERVISOR_SPEECH
        const string phrase="supervisor audio sample";
        try {
            using(var stream=new MemoryStream()) {
                using(var speech=new SpeechSynthesizer()) {
                    speech.SetOutputToWaveStream(stream);
                    speech.Speak(phrase);
                    speech.SetOutputToNull();
                }
                long bytes=stream.Length;
                if(bytes<44 || bytes>4*1024*1024) return "unavailable synthesis output";
                string digest;
                using(var sha=System.Security.Cryptography.SHA256.Create())
                    digest=BitConverter.ToString(sha.ComputeHash(stream.ToArray())).Replace("-","").ToLowerInvariant();
                try {
                    stream.Position=0;
                    using(var recognize=new SpeechRecognitionEngine()) {
                        var grammar=new Grammar(new GrammarBuilder(phrase));
                        recognize.LoadGrammar(grammar);
                        recognize.SetInputToWaveStream(stream);
                        var result=recognize.Recognize(TimeSpan.FromSeconds(8));
                        return "bytes="+bytes+" sha256="+digest+" transcript="+(result==null?"unrecognized":result.Text);
                    }
                } catch(Exception e) { return "bytes="+bytes+" sha256="+digest+" recognition="+e.GetType().Name; }
            }
        } catch(Exception e) { return "unavailable synthesis "+e.GetType().Name; }
#else
        return "unavailable speech reference";
#endif
    }
    static bool Owned(IntPtr hwnd, Process app) {
        uint pid=0; GetWindowThreadProcessId(hwnd,out pid);
        return app!=null && !app.HasExited && pid==(uint)app.Id;
    }
    static bool Safe(Point p, Process app) {
        return app!=null && !app.HasExited && SystemInformation.VirtualScreen.Contains(p)
            && Owned(GetForegroundWindow(),app) && Owned(WindowFromPoint(p),app);
    }
    [DllImport("user32.dll")] static extern uint GetClipboardSequenceNumber();
    [DllImport("user32.dll")] static extern IntPtr GetClipboardOwner();
    [StructLayout(LayoutKind.Sequential)] struct Bounds {public int left, top, right, bottom;}
    [DllImport("user32.dll")] static extern bool GetWindowRect(IntPtr hwnd,out Bounds rect);
    static string Geometry() {
        IntPtr h=GetForegroundWindow();
        Bounds rect;
        if(!Owned(h,target) || !GetWindowRect(h,out rect)) return "unavailable";
        return rect.left+" "+rect.top+" "+rect.right+" "+rect.bottom;
    }
    static uint copied;
    static bool copyPending;
    static string SpaceCount() {
        var app=target;
        uint before=copied;
        copied=0;
        if(!Prepared || !copyPending || !Owned(GetForegroundWindow(),app)) return "unavailable";
        copyPending=false;
        string result="unavailable";
        var thread=new System.Threading.Thread(new System.Threading.ThreadStart(delegate {
            for(int attempt=0;attempt<10;attempt++) {
                System.Threading.Thread.Sleep(50);
                uint current=GetClipboardSequenceNumber();
                if(current==before || current==0) {result="unchanged";continue;}
                if(!Owned(GetClipboardOwner(),app)) {result="owner";continue;}
                try {
                    string value=Clipboard.GetText(TextDataFormat.UnicodeText);
                    var spaces=Regex.Match(value,@"\A( {1,32})(\r\n|\n)?\z");
                    if(spaces.Success && Owned(GetForegroundWindow(),app)
                       && Owned(GetClipboardOwner(),app) && current==GetClipboardSequenceNumber()) {
                        int suffix=spaces.Groups[2].Length;
                        result=spaces.Groups[1].Length.ToString()+" "+(suffix==0?"none":suffix==1?"lf":"crlf");
                    }
                    return;
                } catch(ExternalException) {}
            }
        }));
        thread.SetApartmentState(System.Threading.ApartmentState.STA);
        thread.IsBackground=true;
        thread.Start();
        return thread.Join(1400)?result:"unavailable";
    }
    static void Key(byte code, byte modifier) {
        if (modifier!=0) keybd_event(modifier,0,0,UIntPtr.Zero);
        keybd_event(code,0,0,UIntPtr.Zero); keybd_event(code,0,2,UIntPtr.Zero);
        if (modifier!=0) keybd_event(modifier,0,2,UIntPtr.Zero);
        System.Threading.Thread.Sleep(35);
    }
    // This guarded collector reports only the launched candidate. No arbitrary
    // PID, script, clipboard content, path or process enumeration on the wire.
    public static volatile string failure;
    static string Collect() {
        if (failure!=null) return failure;
        Process app=target;
        if (app==null || app.HasExited) return "blocked:process_exited";
        app.Refresh();
        IntPtr window=app.MainWindowHandle;
        if (window==IntPtr.Zero || !Owned(window,app)) return "blocked:no_owned_window";
        if (!Owned(GetForegroundWindow(),app)) return "blocked:foreground_mismatch";
        return "ready:owned_foreground:"+Screen.AllScreens.Length;
    }
#if SUPERVISOR_UIA
    static System.Threading.Thread inspector;
    static string Accessibility() {
        Process app=target;
        IntPtr hwnd=GetForegroundWindow();
        if (!Owned(hwnd,app)) return "unavailable foreground";
        if (inspector!=null && inspector.IsAlive) return "unavailable busy";
        string answer="unavailable provider";
        inspector=new System.Threading.Thread(new System.Threading.ThreadStart(delegate {
            try { answer=Describe(hwnd,app); } catch(Exception e) { answer="unavailable "+e.GetType().Name; }
        }));
        inspector.IsBackground=true;
        inspector.SetApartmentState(System.Threading.ApartmentState.MTA);
        inspector.Start();
        if (!inspector.Join(1500)) return "unavailable timeout";
        if (hwnd!=GetForegroundWindow() || app!=target || !Owned(hwnd,app)) return "unavailable changed";
        return answer;
    }
    static string Describe(IntPtr hwnd, Process app) {
        var window=System.Windows.Automation.AutomationElement.FromHandle(hwnd);
        var walker=System.Windows.Automation.TreeWalker.ControlViewWalker;
        var buffer=new System.Text.StringBuilder();
        int remaining=60;
        DescribeNode(window,walker,app.Id,buffer,0,ref remaining);
        return buffer.Length==0?"unavailable empty":buffer.ToString();
    }
    static void DescribeNode(System.Windows.Automation.AutomationElement element,
        System.Windows.Automation.TreeWalker walker,int pid,System.Text.StringBuilder buffer,int depth,ref int remaining) {
        if (--remaining<0 || depth>8 || buffer.Length>7500) return;
        var info=element.Current;
        if (info.ProcessId!=pid || info.IsOffscreen || info.IsPassword) return;
        var bounds=info.BoundingRectangle;
        if (!bounds.IsEmpty && bounds.Width>0 && bounds.Height>0) {
            string name=info.Name??"";
            if (name.Length>70) name=name.Substring(0,70);
            string role=info.ControlType.ProgrammaticName.Replace("ControlType.","");
            buffer.AppendFormat("{0},{1},{2},{3},{4},{5},{6},{7};",
                (int)bounds.X,(int)bounds.Y,(int)bounds.Width,(int)bounds.Height,
                info.IsEnabled?1:0,info.HasKeyboardFocus?1:0,role,
                Convert.ToBase64String(System.Text.Encoding.UTF8.GetBytes(name)));
        }
        if (depth>=8) return;
        for(var child=walker.GetFirstChild(element);child!=null && remaining>0 && buffer.Length<=7500;
                child=walker.GetNextSibling(child))
            DescribeNode(child,walker,pid,buffer,depth+1,ref remaining);
    }
#endif
    // The wire carries hashes only. Never open an existing profile directory or follow a link.
    static string localRoot, roamingRoot;
    static System.Collections.Generic.HashSet<string> localDirs, roamingDirs;
    static string Hex(byte[] data) {
        using(var h=System.Security.Cryptography.SHA256.Create())
            return BitConverter.ToString(h.ComputeHash(data)).Replace("-","").ToLowerInvariant();
    }
    static string Identity(string name) { return Hex(System.Text.Encoding.UTF8.GetBytes(name.ToLowerInvariant())); }
    // The fixed staging bootstrap runs before any user code. Only aggregate
    // digests and event counts are returned, never installed package names.
    static string HistoryStart,UserStart;
    static string Installs(Microsoft.Win32.RegistryKey hive) {
        try {
            var names=new System.Collections.Generic.List<string>();
            foreach(var key in new string[]{@"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall",
                                             @"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"}) {
                using(var root=hive.OpenSubKey(key,false))
                    if(root!=null) foreach(string item in root.GetSubKeyNames()) names.Add(key+":"+item);
            }
            names.Sort(StringComparer.Ordinal);
            return Identity(String.Join("\n",names.ToArray()));
        } catch { return "unknown"; }
    }
    static int Marker() {
        try {
            using(var log=new EventLog("Application")) {
                int size=log.Entries.Count;
                return size==0?0:log.Entries[size-1].Index;
            }
        } catch { return -1; }
    }
    static int InstallerEvents(int mark) {
        if(mark<0) return -1;
        try {
            using(var log=new EventLog("Application")) {
                int count=0,size=log.Entries.Count;
                for(int i=size-1;i>=0 && size-i<=512;i--) {
                    var entry=log.Entries[i];
                    if(entry.Index==mark) return count;
                    if(entry.Index<mark) return -1;
                    if(String.Equals(entry.Source,"MsiInstaller",StringComparison.OrdinalIgnoreCase)) count++;
                }
                if(mark==0 && size<=512) return count;
            }
        } catch {}
        return -1;
    }
    public static void BeforeStage(string folder) {
        if(!Prepared) return;
        string value=Marker()+" "+Installs(Microsoft.Win32.Registry.LocalMachine)+" "+Installs(Microsoft.Win32.Registry.CurrentUser);
        using(var stream=new FileStream(Path.Combine(folder,"stage-monitor"),FileMode.CreateNew,FileAccess.Write))
        using(var writer=new StreamWriter(stream)) writer.Write(value);
    }
    static object Property(object obj,string key,params object[] args) {
        return obj.GetType().InvokeMember(key,BindingFlags.GetProperty,null,obj,args);
    }
    static string Firewall() {
        try {
            var account=System.Security.Principal.WindowsIdentity.GetCurrent().User.Value;
            var policy=Activator.CreateInstance(Type.GetTypeFromProgID("HNetCfg.FwPolicy2"));
            int profiles=(int)Property(policy,"CurrentProfileTypes");
            if(profiles<=0) return "unknown";
            foreach(int profile in new int[]{1,2,4})
                if((profiles&profile)!=0 && !(bool)Property(policy,"FirewallEnabled",profile)) return "disabled";
            object rules=Property(policy,"Rules");
            string label=secondary?"Supervisor alternate outbound isolation":"Supervisor runner outbound isolation";
            object rule=rules.GetType().InvokeMember("Item",BindingFlags.InvokeMethod,null,rules,new object[]{label});
            if(!(bool)Property(rule,"Enabled") || (int)Property(rule,"Action")!=0 ||
               (int)Property(rule,"Direction")!=2 || ((int)Property(rule,"Profiles")&profiles)!=profiles ||
               (int)Property(rule,"Protocol")!=256 || (string)Property(rule,"RemoteAddresses")!="*" ||
               (string)Property(rule,"LocalAddresses")!="*" || !String.IsNullOrEmpty((string)Property(rule,"ApplicationName")) ||
               !String.IsNullOrEmpty((string)Property(rule,"ServiceName"))) return "limited";
            return ((string)Property(rule,"LocalUserAuthorizedList")).Contains(";"+account+")")?"account_block":"unverified";
        } catch { return "unknown"; }
    }
    static string EnvironmentReport() {
        if(!Prepared || String.IsNullOrEmpty(HistoryStart)) return "unavailable";
        var parts=HistoryStart.Split(' ');
        int mark;
        if(parts.Length!=3 || !Int32.TryParse(parts[0],out mark)) return "unavailable";
        using(var me=System.Security.Principal.WindowsIdentity.GetCurrent())
            return Identity(me.User.Value)+" "+Firewall()+" "+mark+" "+InstallerEvents(mark)+" "+
                   parts[1]+" "+Installs(Microsoft.Win32.Registry.LocalMachine)+" "+
                   (secondary?UserStart:parts[2])+" "+Installs(Microsoft.Win32.Registry.CurrentUser);
    }
    public static void SnapshotRoot() {
        if(Prepared) {
            HistoryStart=File.ReadAllText(Path.Combine(Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location),"stage-monitor"));
            UserStart=Installs(Microsoft.Win32.Registry.CurrentUser);
        }
        localDirs=Baseline(Environment.SpecialFolder.LocalApplicationData,out localRoot);
        roamingDirs=Baseline(Environment.SpecialFolder.ApplicationData,out roamingRoot);
    }
    static System.Collections.Generic.HashSet<string> Baseline(Environment.SpecialFolder folder,out string root) {
        root=null;
        try {
            root=Environment.GetFolderPath(folder);
            if (!Regex.IsMatch(root,@"^[A-Za-z]:\\") || (File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0) return null;
            var baseline=new System.Collections.Generic.HashSet<string>();
            foreach(string dir in Directory.GetFileSystemEntries(root)) baseline.Add(Identity(Path.GetFileName(dir)));
            return baseline;
        } catch { return null; }
    }
    [StructLayout(LayoutKind.Sequential)]
    struct FileInfoNative {
        public uint attr, c1,c2,a1,a2,w1,w2,volume,high,low,links,indexHigh,indexLow;
    }
    [DllImport("kernel32.dll")] static extern bool GetFileInformationByHandle(
        Microsoft.Win32.SafeHandles.SafeFileHandle handle, out FileInfoNative info);
    [DllImport("kernel32.dll", CharSet=CharSet.Unicode)] static extern uint GetFinalPathNameByHandle(
        Microsoft.Win32.SafeHandles.SafeFileHandle handle, System.Text.StringBuilder path, uint length, uint flags);
    static string Measure(string directory, string name, bool roaming) {
        var initialDirs=roaming?roamingDirs:localDirs;
        string root=roaming?roamingRoot:localRoot;
        if (initialDirs==null || initialDirs.Contains(directory) ||
            (File.GetAttributes(root)&FileAttributes.ReparsePoint)!=0) return "unavailable";
        int count=0;
        foreach(string dir in Directory.GetFileSystemEntries(root)) {
            if (++count>512) return "unavailable";
            if (Identity(Path.GetFileName(dir))!=directory) continue;
            if ((File.GetAttributes(dir)&(FileAttributes.ReparsePoint|FileAttributes.Directory))!=FileAttributes.Directory)
                return "unavailable";
            foreach(string file in Directory.GetFileSystemEntries(dir)) {
                if (++count>1024) return "unavailable";
                if (Identity(Path.GetFileName(file))!=name) continue;
                if (!file.EndsWith(".txt",StringComparison.OrdinalIgnoreCase) ||
                    (File.GetAttributes(file)&(FileAttributes.ReparsePoint|FileAttributes.Directory))!=0) return "unavailable";
                using(var stream=File.Open(file,FileMode.Open,FileAccess.Read,FileShare.Read)) {
                    var canonical=new System.Text.StringBuilder(1024);
                    FileInfoNative info;
                    if (!GetFileInformationByHandle(stream.SafeFileHandle,out info) || info.links!=1 ||
                        GetFinalPathNameByHandle(stream.SafeFileHandle,canonical,1024,0)==0 ||
                        !String.Equals(canonical.ToString(),@"\\?\"+file,StringComparison.OrdinalIgnoreCase) ||
                        stream.Length>65536) return "unavailable";
                    using(var input=new BinaryReader(stream)) {
                        byte[] data=input.ReadBytes((int)stream.Length);
                        if (stream.Length!=data.Length) return "unavailable";
                        string text=new System.Text.UTF8Encoding(false,true).GetString(data);
                        return Hex(data)+":"+Hex(System.Text.Encoding.UTF8.GetBytes(text.Replace("\r\n","\n")));
                    }
                }
            }
            return "absent";
        }
        return "absent";
    }
    [DllImport("advapi32.dll")] static extern bool OpenProcessToken(IntPtr process,uint access,out IntPtr token);
    [DllImport("advapi32.dll")] static extern bool GetTokenInformation(IntPtr token,int kind,out int value,int length,out int used);
    [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr handle);
    static string ProfileFacts(string query) {
        var fields=query.Split(' ');
        string file;
        if (Prepared && query=="facts system") {
            file="unmeasured";
        } else {
            if(!Regex.IsMatch(query,@"\Afacts (?:roaming )?[0-9a-f]{64} [0-9a-f]{64}\z")) return "invalid";
            file=Measure(fields[fields.Length-2],fields[fields.Length-1],fields.Length==4);
        }
        using(var self=System.Security.Principal.WindowsIdentity.GetCurrent()) {
            string sid=Identity(self.User.Value);
            var app=target;
            if(app==null || app.HasExited) {
                if (relaunchButton==IntPtr.Zero || failure!=null) return "unavailable";
                return sid+" exited none "+file;
            }
            if (!Collect().StartsWith("ready:owned_foreground:")) return "unavailable";
            IntPtr token;
            if(!OpenProcessToken(app.Handle,8,out token)) return "unavailable";
            try {
                int elevation,kind,used;
                using(var identity=new System.Security.Principal.WindowsIdentity(token)) {
                    if (!identity.User.Equals(self.User) || !GetTokenInformation(token,20,out elevation,4,out used)
                        || !GetTokenInformation(token,18,out kind,4,out used)) return "unavailable";
                    bool admin=false;
                    foreach (var group in identity.Groups)
                        if (group.Value=="S-1-5-32-544") admin=true;
                    string role=!admin && elevation==0 && kind==1?"standard":"nonstandard";
                    string network="unknown";
                    using(var sock=new System.Net.Sockets.Socket(System.Net.Sockets.AddressFamily.InterNetwork,
                        System.Net.Sockets.SocketType.Stream,System.Net.Sockets.ProtocolType.Tcp)) {
                        try {
                            var operation=sock.BeginConnect(System.Net.IPAddress.Parse("10.0.2.100"),9444,null,null);
                            using(var wait=operation.AsyncWaitHandle) {
                                if(!wait.WaitOne(1200)) return sid+" "+role+" unknown "+file;
                                sock.EndConnect(operation);
                            }
                            network="connected";
                        } catch(System.Net.Sockets.SocketException e) {
                            if(e.SocketErrorCode==System.Net.Sockets.SocketError.AccessDenied) network="denied";
                        }
                    }
                    return sid+" "+role+" "+network+" "+file;
                }
            } finally { CloseHandle(token); }
        }
    }
    // Only the sealed, two-user preparation includes this fixed companion.
#if SUPERVISOR_PROFILE_FIXTURE
    public static readonly bool Prepared=true;
#else
    public static readonly bool Prepared=false;
#endif
    const string PeerName="SqaAlternate";
    const string Bootstrap=@"C:\SupervisorAlternate\once";
    static Process peer;
    static StreamReader input;
    static StreamWriter output;
    static volatile bool away, parked;
    static readonly object turn = new object();
    static readonly System.Threading.AutoResetEvent resume = new System.Threading.AutoResetEvent(false);
    public static bool secondary;
    public static bool Switchable { get { return secondary || peer!=null; } }
    static string Account { get { return Environment.MachineName+"\\"+PeerName; } }
    public static void ShareStage(string root) {
        if(!Prepared) return;
        if(!File.Exists(Bootstrap)) throw new InvalidDataException();
        var sid=new System.Security.Principal.NTAccount(Account).Translate(typeof(System.Security.Principal.SecurityIdentifier));
        foreach(string child in Directory.GetFileSystemEntries(root)) {
            FileSystemInfo info;
            var inherit=InheritanceFlags.None;
            if(Directory.Exists(child)) {
                info=new DirectoryInfo(child);
                inherit=InheritanceFlags.ContainerInherit|InheritanceFlags.ObjectInherit;
            } else info=new FileInfo(child);
            var rule=new FileSystemAccessRule(sid,FileSystemRights.ReadAndExecute,inherit,PropagationFlags.None,AccessControlType.Allow);
            var folder=info as DirectoryInfo;
            if(folder!=null) {
                var acl=folder.GetAccessControl(); acl.AddAccessRule(rule); folder.SetAccessControl(acl);
            } else {
                var file=(FileInfo)info;
                var acl=file.GetAccessControl(); acl.AddAccessRule(rule); file.SetAccessControl(acl);
            }
        }
    }
    [DllImport("kernel32.dll",SetLastError=true)]
    static extern bool GetNamedPipeClientProcessId(Microsoft.Win32.SafeHandles.SafePipeHandle pipe,out uint pid);
    public static string phase="prepare";
    public static void PreparePeer(string exe) {
        if(!Prepared) return;
        if(!File.Exists(Bootstrap)) throw new InvalidDataException();
        string name="sqa-"+Guid.NewGuid().ToString("N");
        var acl=new PipeSecurity();
        acl.SetAccessRuleProtection(true,false);
        acl.AddAccessRule(new PipeAccessRule(Account,PipeAccessRights.ReadWrite,AccessControlType.Allow));
        acl.AddAccessRule(new PipeAccessRule(System.Security.Principal.WindowsIdentity.GetCurrent().User,
            PipeAccessRights.FullControl,AccessControlType.Allow));
        var pipe=new NamedPipeServerStream(name,PipeDirection.InOut,1,PipeTransmissionMode.Byte,
            PipeOptions.Asynchronous,4096,4096,acl);
        // Consume the guest-only bootstrap before starting any candidate interpreter.
        using(var secret=new System.Security.SecureString()) {
            using(var stream=new FileStream(Bootstrap,FileMode.Open,FileAccess.Read,FileShare.None,128,FileOptions.DeleteOnClose)) {
                phase="bootstrap-format"; if(stream.Length!=36) throw new InvalidDataException();
                for(int i=0;i<36;i++) secret.AppendChar((char)stream.ReadByte());
            }
            phase="bootstrap-disposal"; if(File.Exists(Bootstrap)) throw new InvalidDataException();
            secret.MakeReadOnly();
            var spec=new ProcessStartInfo(exe,"--peer "+name);
            spec.UserName=PeerName; spec.Domain=Environment.MachineName;
            spec.Password=secret; spec.LoadUserProfile=true;
            spec.WorkingDirectory=Path.Combine(Path.GetDirectoryName(exe),"runtime");
            spec.UseShellExecute=false; spec.CreateNoWindow=true;
            phase="start"; peer=Process.Start(spec);
        }
        phase="connect"; var pending=pipe.BeginWaitForConnection(null,null);
        if(!pending.AsyncWaitHandle.WaitOne(30000)) throw new TimeoutException();
        pipe.EndWaitForConnection(pending);
        input=new StreamReader(pipe); output=new StreamWriter(pipe){AutoFlush=true};
        phase="client-process";
        uint pid;
        if(!GetNamedPipeClientProcessId(pipe.SafePipeHandle,out pid) || pid!=peer.Id || peer.HasExited)
            throw new InvalidDataException();
        phase="client-acknowledgement";
        if(input.ReadLine()!="ready")
            throw new InvalidDataException();
    }
    public static void AwaitTurn(string name) {
        if(!Regex.IsMatch(name,@"\Asqa-[a-f0-9]{32}\z") ||
           !String.Equals(System.Security.Principal.WindowsIdentity.GetCurrent().Name,Account,StringComparison.OrdinalIgnoreCase))
            throw new InvalidDataException();
        secondary=true;
        var pipe=new NamedPipeClientStream(".",name,PipeDirection.InOut,PipeOptions.None,
            System.Security.Principal.TokenImpersonationLevel.Identification);
        pipe.Connect(10000);
        input=new StreamReader(pipe); output=new StreamWriter(pipe){AutoFlush=true};
        output.WriteLine("ready");
        if(input.ReadLine()!="start") throw new InvalidDataException();
        var thread=new System.Threading.Thread(new System.Threading.ThreadStart(delegate {
            while(true) {
                string command=input.ReadLine();
                if(command==null || command.Length>520) return;
                // Only the primary launcher emits turn controls. Guest commands are framed separately.
                if(command=="turn") { output.WriteLine(parked?"returned":"active"); continue; }
                if(command=="resume" && parked) {
                    parked=false;
                    output.WriteLine("starting");
                    resume.Set();
                    continue;
                }
                if(!command.StartsWith("call ",StringComparison.Ordinal)) return;
                if(parked) { output.WriteLine("unavailable between sessions"); continue; }
                command=command.Substring(5);
                string reply;
                try { reply=Run(command); } catch(Exception ex) {reply="unavailable "+ex.GetType().Name;}
                output.WriteLine(reply.Replace('\r',' ').Replace('\n',' '));
            }
        }));
        thread.IsBackground=true; thread.Start();
    }
    static bool visited;
    public static bool YieldTurn() {
        if(!secondary || target!=null) return false;
        parked=true;
        return resume.WaitOne(240000);
    }
    public static bool Visit() {
        // Keep the authenticated companion and its original profile baseline.
        // No second bootstrap, credential or disk. Only switch after normal exit.
        lock(turn) {
            if(peer==null || peer.HasExited || target!=null || away) return false;
            output.WriteLine(visited?"resume":"start");
            if(visited && input.ReadLine()!="starting") return false;
            visited=true;
            away=true;
        }
        var elapsed=Stopwatch.StartNew();
        while(elapsed.ElapsedMilliseconds<240000 && !peer.HasExited) {
            System.Threading.Thread.Sleep(100);
            lock(turn) {
                output.WriteLine("turn");
                string status=input.ReadLine();
                if(status=="returned") { away=false; return true; }
                if(status!="active") return false;
            }
        }
        return false;
    }
    static string Run(string command) {
        lock(turn) {
            if(away) {
                output.WriteLine("call "+command);
                return input.ReadLine() ?? "unavailable peer";
            }
        }
        if(command=="spaces") return SpaceCount();
        copied=0;copyPending=false;
        if(command=="bounds") return Geometry();
        if(command=="environment") return EnvironmentReport();
        if(command.StartsWith("facts ")) return ProfileFacts(command);
#if SUPERVISOR_UIA
        if (command=="accessibility") return Accessibility();
#endif
        if (command=="collect") return Collect();
        // Read-only bounded test telemetry. Never advertised as an agent tool or product evidence.
        if (command=="lab_events" && target!=null && !target.HasExited) {
            using(var map=System.IO.MemoryMappedFiles.MemoryMappedFile.OpenExisting(
                "SupervisorLab"+target.Id, System.IO.MemoryMappedFiles.MemoryMappedFileRights.Read))
            using(var view=map.CreateViewStream(0,16384,System.IO.MemoryMappedFiles.MemoryMappedFileAccess.Read))
            using(var reader=new BinaryReader(view)) {
                int size=reader.ReadInt32();
                if(size<1 || size>16380) return "invalid";
                return Convert.ToBase64String(reader.ReadBytes(size));
            }
        }
        if (command=="ping") return "pong";
        if (command.StartsWith("fixture_")) {
            var words=command.Split(' ');
            int number;
            if(words.Length!=3 || !Int32.TryParse(words[1],out number) || number<1024 || number>65535 ||
                !Regex.IsMatch(words[2],@"\A[0-9a-f]{32}\z") ||
                (words[0]!="fixture_ready" && words[0]!="fixture_stop")) return "invalid fixture control";
            string action=words[0]=="fixture_ready"?"ready":"stop";
            try {
                var request=(System.Net.HttpWebRequest)System.Net.WebRequest.Create("http://127.0.0.1:"+number+
                    "/__supervisor_"+action+"/"+words[2]);
                request.Proxy=null; request.Timeout=1200; request.ReadWriteTimeout=1200;
                using(var response=(System.Net.HttpWebResponse)request.GetResponse())
                    return response.StatusCode==System.Net.HttpStatusCode.OK?"fixture "+action:"unavailable fixture";
            } catch(Exception e) { return "unavailable "+e.GetType().Name; }
        }
        if (command=="capabilities") {
            var dir=Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            return "click double right move scroll drag type key health collect close audio_inventory audio_sample fixture_ready fixture_stop"+
                (Switchable?" profile_switch":"")+
#if SUPERVISOR_UIA
                " accessibility"+
#endif
                (Assembly.GetExecutingAssembly().GetManifestResourceInfo("kit.zip")!=null?" kit":"")+
                (File.Exists(Path.Combine(dir,@"tools\flaui_probe.py"))?" inspect":"");
        }
        if (command=="audio_inventory") return AudioInventory();
        if (command=="audio_sample") return AudioSample();
        if (command=="health") {
            var candidate=target;
            return candidate!=null && !candidate.HasExited?"running":"exited";
        }
        if (command=="close") {
            var candidate=target;
            if(candidate==null || candidate.HasExited) return "already exited";
            return candidate.CloseMainWindow()?"close requested":"unavailable normal close";
        }
        if (command=="kit"
#if SUPERVISOR_TOOL_LAB
            || command=="scout" || command=="qualify"
#endif
        ) {
            // Expand the optional runtime only on explicit diagnostic demand,
            // in the disposable limited account. Never write to the sealed install.
            var directory=Path.Combine(Path.GetTempPath(),"sqa-"+Guid.NewGuid().ToString("N"));
            Directory.CreateDirectory(directory);
            using(var data=Assembly.GetExecutingAssembly().GetManifestResourceStream("kit.zip"))
            using(var zip=new ZipArchive(data,ZipArchiveMode.Read)) {
                foreach(var entry in zip.Entries) {
                    var dest=Path.GetFullPath(Path.Combine(directory,entry.FullName));
                    if(!dest.StartsWith(directory+"\\",StringComparison.OrdinalIgnoreCase)
                       || entry.FullName.Contains(":")) return "unavailable unsafe kit path";
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    using(var input=entry.Open())
                    using(var output=File.Open(dest,FileMode.CreateNew,FileAccess.Write))
                        input.CopyTo(output);
                }
            }
            var probeStart=new ProcessStartInfo(Path.Combine(directory,@"runtime\python.exe"),"-I -S -B probe.py "+command);
            probeStart.WorkingDirectory=directory;
            probeStart.UseShellExecute=false; probeStart.CreateNoWindow=true;
            probeStart.RedirectStandardOutput=true; probeStart.RedirectStandardError=true;
            using(var observer=Process.Start(probeStart)) {
                var output=observer.StandardOutput.ReadToEndAsync();
                var error=observer.StandardError.ReadToEndAsync();
                if(!observer.WaitForExit(command=="kit"?40000:465000)) { observer.Kill(); return "unavailable kit timeout"; }
                if(observer.ExitCode!=0) {
                    var lines=error.Result.Trim().Split('\n');
                    var last=lines[lines.Length-1];
                    return "unavailable kit exit "+observer.ExitCode+" "+last.Substring(0,Math.Min(last.Length,250));
                }
                return output.Result.Trim();
            }
        }
        if (command=="inspect") {
            Process candidate=target;
            if(candidate==null || candidate.HasExited) return "unavailable target";
            var directory=Path.GetDirectoryName(Assembly.GetExecutingAssembly().Location);
            var script=Path.Combine(directory,@"tools\flaui_probe.py");
            if(!File.Exists(script)) return "unavailable FlaUI";
            var probeStart=new ProcessStartInfo(Path.Combine(directory,@"runtime\pythonw.exe"),
                "-E -s -S -B \""+script+"\" "+Process.GetCurrentProcess().Id+" "+candidate.Id);
            probeStart.WorkingDirectory=Path.Combine(directory,"tools");
            probeStart.UseShellExecute=false; probeStart.CreateNoWindow=true;
            probeStart.RedirectStandardOutput=true; probeStart.RedirectStandardError=true;
            using(var observer=Process.Start(probeStart)) {
                var output=observer.StandardOutput.ReadToEndAsync();
                var error=observer.StandardError.ReadToEndAsync();
                if(!observer.WaitForExit(15000)) { observer.Kill(); return "unavailable FlaUI timeout"; }
                return output.Result.Trim();
            }
        }
        string[] parts=command.Split(new[]{' '},command.StartsWith("type ")?4:5,StringSplitOptions.None);
        string op=parts[0]; Process app=target;
        // A click on this reserved launcher point must never reach a live candidate.
        if ((command=="click 1 1" || command=="click 1 120") && app!=null && !app.HasExited) return "candidate still running";
        if (app==null || app.HasExited) {
            int rx,ry;
            if (op!="click" || parts.Length!=3 || !Int32.TryParse(parts[1],out rx) || !Int32.TryParse(parts[2],out ry))
                return "unavailable target";
            var point=new Point(rx,ry);
            var handle=command=="click 1 120"?alternateButton:relaunchButton;
            if (handle==IntPtr.Zero)
                return "normal exit dialog unavailable";
            if (WindowFromPoint(point)!=handle)
                return "outside relaunch button";
            var button=Control.FromHandle(handle) as Button;
            if (button==null || button.IsDisposed) return "launcher button unavailable";
            button.BeginInvoke((Action)delegate {
                var dialog=button.FindForm();
                if (dialog!=null && !dialog.IsDisposed) { dialog.Activate(); SetForegroundWindow(dialog.Handle); button.Focus(); }
            });
            uint pid=0;
            for (int n=0;n<15;n++) {
                GetWindowThreadProcessId(GetForegroundWindow(),out pid);
                if (pid==(uint)Process.GetCurrentProcess().Id) break;
                System.Threading.Thread.Sleep(100);
            }
            if (pid!=(uint)Process.GetCurrentProcess().Id) return "focus changed";
            if(!SetCursorPos(rx,ry)) return "launcher cursor unavailable";
            GetWindowThreadProcessId(GetForegroundWindow(),out pid);
            if (pid!=(uint)Process.GetCurrentProcess().Id || relaunchButton==IntPtr.Zero
                || WindowFromPoint(point)!=handle) return "lost launcher focus";
            mouse_event(2,0,0,0,UIntPtr.Zero);
            mouse_event(4,0,0,0,UIntPtr.Zero);
            return "sent";
        }
        if (op=="key") {
            if (parts.Length!=4) return "invalid";
            int kx,ky; if (!Int32.TryParse(parts[1],out kx) || !Int32.TryParse(parts[2],out ky)) return "invalid";
            if (kx!=0 || ky!=0) {
                Point kp=new Point(kx,ky); if (!Safe(kp,app) || !SetCursorPos(kp.X,kp.Y)) return "outside candidate";
                System.Threading.Thread.Sleep(60); if (!Safe(kp,app)) return "focus changed";
            }
            string name=parts[3].ToLowerInvariant(); byte code=0, mod=0;
            switch(name) {
                case "tab": code=0x09; break; case "enter": code=0x0d; break; case "escape": code=0x1b; break;
                case "backspace": code=0x08; break; case "up": code=0x26; break; case "down": code=0x28; break;
                case "left": code=0x25; break; case "right": code=0x27; break; case "home": code=0x24; break;
                case "end": code=0x23; break; case "ctrl+a": code=0x41; mod=0x11; break;
                case "ctrl+c": code=0x43; mod=0x11; break; case "ctrl+v": code=0x56; mod=0x11; break;
                case "ctrl+z": code=0x5a; mod=0x11; break; case "ctrl+y": code=0x59; mod=0x11; break;
                case "shift+tab": code=0x09; mod=0x10; break;
                case "space": code=0x20; break;
                case "+": code=0xbb; mod=0x10; break;
                case "-": code=0xbd; break;
                case "*": code=0x38; mod=0x10; break;
                case "/": code=0xbf; break;
                case "=": code=0xbb; break;
                case ".": code=0xbe; break;
                default:
                    if (name.Length!=1 || name[0]<'0' || name[0]>'9') return "unavailable key";
                    code=(byte)name[0]; break;
            }
            if (!Owned(GetForegroundWindow(),app)) return "focus changed";
            if(Prepared && command=="key 0 0 ctrl+c") {copyPending=true;copied=GetClipboardSequenceNumber();}
            Key(code,mod); return "sent";
        }
        int count=(op=="drag"?5:((op=="scroll" || op=="type")?4:3));
        if ((op!="click" && op!="double" && op!="right" && op!="move" && op!="scroll" && op!="drag" && op!="type")
            || parts.Length!=count) return "invalid";
        int x,y,ex=0,ey=0;
        if (!Int32.TryParse(parts[1],out x) || !Int32.TryParse(parts[2],out y)) return "invalid";
        Point start=new Point(x,y), finish=start;
        if (op=="drag" && (!Int32.TryParse(parts[3],out ex) || !Int32.TryParse(parts[4],out ey))) return "invalid";
        if (op=="type" && (parts[3].Length<1 || parts[3].Length>80 || !Regex.IsMatch(parts[3],@"\A[A-Za-z0-9 ]+\z"))) return "invalid text";
        if (op=="drag") finish=new Point(ex,ey);
        if (!Safe(start,app) || !Safe(finish,app)) return "outside candidate";
        if (!SetCursorPos(start.X,start.Y)) return "pointer positioning failed";
        System.Threading.Thread.Sleep(70);
        if (!Safe(start,app)) return "focus changed";
        if (op=="move") return "sent";
        if (op=="scroll") {
            if (parts[3]!="up" && parts[3]!="down") return "invalid direction";
            mouse_event(0x0800,0,0,parts[3]=="up"?120u:unchecked((uint)-120),UIntPtr.Zero);
            return "sent";
        }
        uint down=op=="right"?8u:2u, up=op=="right"?16u:4u;
        mouse_event(down,0,0,0,UIntPtr.Zero);
        try {
            if (op=="drag") {
                for (int i=1;i<=12;i++) {
                    Point next=new Point(start.X+(finish.X-start.X)*i/12,start.Y+(finish.Y-start.Y)*i/12);
                    if (!Safe(next,app) || !SetCursorPos(next.X,next.Y)) return "drag interrupted";
                    System.Threading.Thread.Sleep(25);
                }
                System.Threading.Thread.Sleep(100);
                if (!Safe(finish,app)) return "drag interrupted";
            } else if (op=="double") {
                System.Threading.Thread.Sleep(55); mouse_event(up,0,0,0,UIntPtr.Zero);
                System.Threading.Thread.Sleep(85);
                if (!Safe(start,app)) return "focus changed";
                mouse_event(down,0,0,0,UIntPtr.Zero);
            } else if (op=="type") {
                mouse_event(up,0,0,0,UIntPtr.Zero);
                if (!Owned(GetForegroundWindow(),app)) return "focus changed";
                System.Threading.Thread.Sleep(100);
                if (!Safe(start,app)) return "focus changed";
                Key(0x41,0x11);
                foreach (char ch in parts[3]) {
                    if (!Owned(GetForegroundWindow(),app)) return "typing interrupted";
                    byte code=(byte)Char.ToUpperInvariant(ch);
                    Key(code, Char.IsUpper(ch)?(byte)0x10:(byte)0);
                }
            }
        } finally { mouse_event(up,0,0,0,UIntPtr.Zero); }
        return "sent";
    }
    public static void Start() {
        var thread=new System.Threading.Thread(new System.Threading.ThreadStart(delegate {
            try { Application.Run(new SupervisorGuestTools()); } catch {}
        })); thread.IsBackground=true; thread.SetApartmentState(System.Threading.ApartmentState.STA); thread.Start();
    }
    public static void Bind(Process process) { target=process; }
    public static void RelaunchButton(IntPtr hwnd, IntPtr alt) { relaunchButton=hwnd; alternateButton=alt; }
}
class SupervisorSource {
    static int Main(string[] args) {
        var self = Assembly.GetExecutingAssembly();
        if (args.Length == 2 && args[0] == "--stage") {
            var root = Path.GetFullPath(args[1]).TrimEnd('\\') + "\\";
            if (!String.Equals(root, Directory.GetCurrentDirectory().TrimEnd('\\') + "\\",
                               StringComparison.OrdinalIgnoreCase)) return 2;
            SupervisorGuestTools.BeforeStage(root);
            using (var data = self.GetManifestResourceStream("source.zip"))
            using (var zip = new ZipArchive(data, ZipArchiveMode.Read)) {
                foreach (var entry in zip.Entries) {
                    var dest = Path.GetFullPath(Path.Combine(root, entry.FullName));
                    if (!dest.StartsWith(root, StringComparison.OrdinalIgnoreCase)
                        || entry.FullName.Contains(":")) return 3;
                    Directory.CreateDirectory(Path.GetDirectoryName(dest));
                    using (var input = entry.Open())
                    using (var output = File.Open(dest, FileMode.CreateNew, FileAccess.Write))
                        input.CopyTo(output);
                }
            }
            File.Copy(self.Location, Path.Combine(root, "SupervisorSource.exe"));
            SupervisorGuestTools.ShareStage(root);
            return 0;
        }
        bool isPeer=SupervisorGuestTools.Prepared && args.Length==2 && args[0]=="--peer";
        if (!isPeer && args.Length != 0) return 4;
        var dir = Path.GetDirectoryName(self.Location);
        var start = new ProcessStartInfo(Path.Combine(dir, @"runtime\python.exe"),
            "-E -s -S -B " + File.ReadAllText(Path.Combine(dir, "entry.txt")));
        start.WorkingDirectory = Path.Combine(dir, "source");
        start.UseShellExecute = false;
        start.CreateNoWindow = true;
        start.RedirectStandardError = true;
        SupervisorGuestTools.SnapshotRoot();
        if(isPeer) SupervisorGuestTools.AwaitTurn(args[1]);
        else {
            try { SupervisorGuestTools.PreparePeer(self.Location); }
            catch(Exception e) {
                SupervisorGuestTools.failure="blocked:peer_start:"+SupervisorGuestTools.phase+":"+e.GetType().Name+":"+e.HResult;
                SupervisorGuestTools.Start();
                System.Threading.Thread.Sleep(60000);
                return 12;
            }
            SupervisorGuestTools.Start();
        }
        for (int attempt = 0; attempt < 6; attempt++) {
            using (var process = Process.Start(start)) {
                // Drain stderr without storing or transmitting candidate output.
                string category = "unknown";
                var errors = process.StandardError;
                var drain = new System.Threading.Thread(new System.Threading.ThreadStart(delegate {
                    try {
                        var buffer = new char[2048];
                        string tail = "";
                        int n;
                        while ((n=errors.Read(buffer,0,buffer.Length))>0) {
                            string block = tail + new string(buffer,0,n);
                            foreach(string marker in new string[]{"ModuleNotFoundError:", "ImportError:", "PermissionError:",
                                "TclError:", "SyntaxError:", "AttributeError:", "FileNotFoundError:", "RuntimeError:",
                                "DLL load failed", "usable init.tcl", "usable tk.tcl", "No module named 'encodings'"})
                                if (block.Contains(marker)) category=marker;
                            tail=block.Substring(Math.Max(0,block.Length-40));
                        }
                    } catch (IOException) {} catch (ObjectDisposedException) {}
                }));
                drain.IsBackground=true;
                drain.Start();
                SupervisorGuestTools.Bind(process);
                process.WaitForExit();
                SupervisorGuestTools.Bind(null);
                if (process.ExitCode != 0) {
                    drain.Join(500);
                    SupervisorGuestTools.failure = "blocked:child_exit:"+process.ExitCode+":"+category;
                    System.Threading.Thread.Sleep(45000);
                    return process.ExitCode;
                }
            }
            using (var dialog = new System.Windows.Forms.Form())
            using (var alternate = new System.Windows.Forms.Button())
            using (var button = new System.Windows.Forms.Button()) {
                dialog.Text = "Application exited";
                dialog.StartPosition = FormStartPosition.Manual;
                dialog.Location = new Point(0,0);
                dialog.FormBorderStyle = FormBorderStyle.None;
                dialog.ClientSize = new Size(420,160);
                dialog.TopMost = true;
                button.Text = "Relaunch";
                button.Font = new Font("Segoe UI", 24, FontStyle.Bold);
                button.BackColor = Color.White;
                button.ForeColor = Color.Black;
                button.Dock = System.Windows.Forms.DockStyle.Fill;
                button.DialogResult = System.Windows.Forms.DialogResult.OK;
                dialog.Controls.Add(button);
                if(SupervisorGuestTools.Switchable) {
                    button.Dock=DockStyle.None;
                    button.SetBounds(0,0,420,80);
                    alternate.SetBounds(0,80,420,80);
                    alternate.Text=SupervisorGuestTools.secondary?"Return to first user":"Open as second user";
                    alternate.Font=new Font("Segoe UI",16,FontStyle.Bold);
                    alternate.DialogResult=DialogResult.Retry;
                    dialog.Controls.Add(alternate);
                }
                dialog.Shown+=delegate {
                    SupervisorGuestTools.RelaunchButton(button.Handle,SupervisorGuestTools.Switchable?alternate.Handle:IntPtr.Zero);
                    dialog.Activate();
                    button.Focus();
                };
                var result=dialog.ShowDialog();
                SupervisorGuestTools.RelaunchButton(IntPtr.Zero,IntPtr.Zero);
                if(result==DialogResult.Retry) {
                    dialog.Hide();
                    System.Threading.Thread.Sleep(250);
                    if(isPeer) {
                        if(!SupervisorGuestTools.YieldTurn()) return 11;
                    } else if(!SupervisorGuestTools.Visit()) return 10;
                    continue;
                }
                if(isPeer && result!=DialogResult.OK) return 11;
                if (result != System.Windows.Forms.DialogResult.OK) return 0;
            }
        }
        return 0;
    }
}
"""


def entrypoint(command):
    """Accept a Python module or script, never a shell or arbitrary flags."""
    try:
        parts = shlex.split(command, posix=False)
    except (TypeError, ValueError, AttributeError):
        return None
    if parts[:1] == ["&"]:
        parts.pop(0)
    if not parts:
        return None
    exe = parts.pop(0).strip("'\"").replace("\\", "/").split("/")[-1]
    match = re.fullmatch(r"(py|pythonw?)(3(\.\d+)?)?(\.exe)?", exe, re.I)
    allowed = (None, "3", f"3.{sys.version_info.minor}")
    if not match or match[2] not in allowed:
        return None
    if match[1].lower() == "py" and parts and parts[0].startswith("-3"):
        if parts.pop(0)[1:] not in allowed:
            return None
    while parts and parts[0] in ("-E", "-s", "-S", "-B"):
        parts.pop(0)
    if len(parts) == 2 and parts[0] == "-m" and re.fullmatch(r"[a-zA-Z_]\w*(\.[a-zA-Z_]\w*)*", parts[1], re.ASCII):
        return "-m " + parts[1]
    if len(parts) == 1:
        script = parts[0].strip("'\"").replace("\\", "/").removeprefix("./")
        if re.fullmatch(r"\w[\w-]*(/[\w-]+)*\.py", script, re.ASCII):
            return script
    return None


def sources(entry, files):
    module = entry.startswith("-m ")
    name = entry[3:].replace(".", "/") if module else entry
    target = next((n for n in ([name + "/__main__.py", name + ".py"] if module else [name]) if n in files), None)
    if not target:
        raise ValueError("Python entry point is absent from this candidate")
    prefix = target.split("/")[0] + "/" if "/" in target else ""
    selected = []
    seen = set()
    for path in files:
        if not path.startswith(prefix) or (not prefix and "/" in path):
            continue
        parts = PurePosixPath(relative(path)).parts
        if (not parts or "/".join(parts) != path or any(part.startswith(".") or part.casefold() in
                ("__pycache__", "venv", "node_modules", "site-packages", "credentials.py", "secrets.py", "local_settings.py") for part in parts)):
            continue
        if Path(path).suffix.lower() not in (".py", ".pyw", ".ps1", ".cs", ".ico", ".png", ".gif", ".tcl"):
            continue
        if (path.casefold() in seen or any(part.endswith((" ", ".")) or
                re.search(r'[\x00-\x1f<>:"|?*]', part) or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)", part)
                for part in parts)):
            raise ValueError("Unsafe Windows source file name")
        seen.add(path.casefold())
        selected.append(path)
    if target not in selected or len(selected) > 4096:
        raise ValueError("Invalid Windows source inventory")
    return sorted(selected)


def checked(root, name):
    path = root / relative(name)
    if not path.is_file() or path.resolve(strict=True) != path or not path.is_relative_to(root):
        raise ValueError("Linked or missing Windows source input")
    return path


def compiler():
    return Path(os.environ["SystemRoot"]) / "Microsoft.NET/Framework64/v4.0.30319/csc.exe"


def accessibility_references():
    if os.name != "nt" or not os.environ.get("SystemRoot"):
        return []
    folder = compiler().parent / "WPF"
    files = [folder/name for name in ("WindowsBase.dll","UIAutomationClient.dll","UIAutomationTypes.dll")]
    return files if all(p.is_file() for p in files) else []


def speech_reference():
    if os.name != "nt" or not os.environ.get("SystemRoot"):
        return None
    folder = Path(os.environ["SystemRoot"]) / "Microsoft.NET/assembly/GAC_MSIL/System.Speech"
    matches = sorted(folder.glob("*/System.Speech.dll"))
    return matches[0] if len(matches)==1 else None


@lru_cache(maxsize=2)
def runtime_files(desktop=True):
    root = Path(sys.base_prefix).resolve(strict=True)
    if (os.name != "nt" or sys.implementation.name != "cpython" or sys.maxsize < 2**32
            or (desktop and (not compiler().is_file() or not (root / "DLLs/_tkinter.pyd").is_file()))):
        raise ValueError("Windows source QA requires a complete x64 CPython with Tk and .NET Framework")
    paths = ["python.exe", "pythonw.exe", "LICENSE.txt", "DLLs/_sqlite3.pyd", "DLLs/_tkinter.pyd"]
    if not desktop:
        paths = ["python.exe", "LICENSE.txt"]
    for folder in (root, root / "DLLs", root / "Lib", root / "tcl"):
        if not desktop and folder.name == "tcl":
            continue
        for path in (folder.iterdir() if folder == root else folder.rglob("*")):
            name = path.relative_to(root)
            if "__pycache__" in name.parts or "site-packages" in name.parts or not path.is_file():
                continue
            if folder == root:
                if not re.fullmatch(r"(python3[\dt]*|vcruntime140(_1)?)\.dll", path.name, re.I):
                    continue
            elif folder.name == "Lib":
                if (name.parts[1].split(".")[0] not in sys.stdlib_module_names
                        or name.parts[1] in ("test", "ensurepip", "idlelib")
                        or path.suffix != ".py"):
                    continue
            elif folder.name == "DLLs":
                if not ((path.suffix == ".pyd" and path.stem in sys.stdlib_module_names)
                        or re.fullmatch(r"(libcrypto.*|libssl.*|libffi.*|libtommath|sqlite3|tcl\d+(tk\d+)?t?|tk\d+t?|zlib1)\.dll", path.name, re.I)):
                    continue
            # Tcl auto-loads core commands through extensionless indexes and versioned modules.
            elif not (path.name == "tclIndex" and len(name.parts) == 3) and path.suffix.lower() not in (
                ".zip", ".tcl", ".tm", ".enc", ".msg", ".gif", ".png"
            ):
                continue
            paths.append(name.as_posix())
    return {name: sha(checked(root, name)) for name in sorted(set(paths))}


def kit_digest():
    """Only the operator can opt in. Never resolve an archive from candidate data."""
    path = os.environ.get("SUPERVISOR_QA_WINDOWS_KIT")
    if not path:
        return None
    expected = os.environ.get("SUPERVISOR_QA_WINDOWS_KIT_SHA256","")
    if not re.fullmatch("[0-9a-f]{64}",expected) or not Path(path).is_absolute():
        raise ValueError("Windows QA kit requires an absolute path and a pinned SHA-256")
    if Path(path).stat().st_size > 96 * 1024**2 or sha(Path(path)) != expected:
        raise ValueError("Windows QA kit missing, oversized or changed")
    return expected


def stage_kit(destination, digest, stop):
    from io import BytesIO
    raw = Path(os.environ["SUPERVISOR_QA_WINDOWS_KIT"]).read_bytes()
    if hashlib.sha256(raw).hexdigest() != digest:
        raise ValueError("Windows QA kit changed during staging")
    with zipfile.ZipFile(BytesIO(raw)) as kit:
        entries = kit.infolist()
        if len(entries) > 6000 or sum(e.file_size for e in entries) > 256 * 1024**2:
            raise ValueError("Windows QA kit exceeds its runtime budget")
        seen = set()
        for index, entry in enumerate(entries):
            if index % 32 == 0 and stop():
                raise RuntimeError("Windows QA kit staging cancelled")
            name = relative(entry.filename)
            parts = PurePosixPath(name).parts
            if (not parts or "/".join(parts)!=name or name.casefold() in seen
                    or any(p.endswith((" ", ".")) or re.match(r"(?i)^(con|prn|aux|nul|com\d|lpt\d)(\.|$)",p)
                           for p in parts)):
                raise ValueError("Unsafe Windows QA kit member")
            seen.add(name.casefold())
        if not {"probe.py","individual.py","runtime/python.exe"} <= seen:
            raise ValueError("Incomplete Windows QA kit")
    destination.write_bytes(raw)


def recipe(entry, vm):
    import json
    speech = speech_reference()
    raw = os.environ.get("SUPERVISOR_QA_PROFILE_FIXTURE")
    fixture = json.loads(raw) if raw else {}
    if not raw and vm.get("backend") == "qemu" and vm.get("backing_chain"):
        from supervisor.native_selection import enrolled_profiles
        fixture = enrolled_profiles() or {}
    paired = (vm.get("backend")=="qemu" and contracts.digest(vm)==fixture.get("template")
              and Path(vm["disk"]).resolve().is_relative_to(Path(fixture["root"]).resolve()))
    return {"provider": "windows_python_source", "entry": entry,
            **({"profile_fixture":True} if paired else {}),
            **({"tool_lab":True} if os.environ.get("SUPERVISOR_QA_LAB_DEVICES") and kit_digest() else {}),
            "accessibility": [sha(p) for p in accessibility_references()],
            "speech_reference": sha(speech) if speech else None,
            "runtime_digest": contracts.digest(runtime_files()), "adapter": contracts.digest(ADAPTER),
            "flaui": flaui_stage.inventory(), "kit": kit_digest(),
            "deployment": {"kind": "windows", "config": {"vm": vm, "template": "base",
                "app": "candidate", "node_app": {"extension": "exe", "executable": "SupervisorSource.exe",
                "install_args": ["--stage", "{install}"]}}}}


class SourceBuilds(Builds):
    """Use the normal candidate cache, receipts, locks and replay checks."""
    def _resolve(self, key, candidate, recipe, source, files, stop):
        folder = self.root / key
        receipt = folder / "receipt.json"
        if receipt.exists() or source is None or files is None:
            return super()._resolve(key, candidate, recipe, source, files, stop)
        import json
        folder.mkdir(exist_ok=True)
        stage(recipe, source, files, folder / "artifact", stop)
        data = {"key": key, "candidate": candidate, "recipe": recipe,
                "inputs": contracts.digest(files), "sha256": sha(folder / "artifact"), "seconds": 0}
        pending = folder / "receipt.tmp"
        pending.write_text(json.dumps(data, sort_keys=True), encoding="utf-8")
        pending.replace(receipt)
        return self.config(data, folder)


def stage(recipe_data, source, files, destination, stop):
    entry = recipe_data["entry"]
    if entrypoint("python " + entry) != entry or recipe_data != recipe(entry, recipe_data["deployment"]["config"]["vm"]):
        raise ValueError("Windows source runtime or launch specification changed")
    with tempfile.TemporaryDirectory(prefix='sqa-src-') as tmp:
        tmp = Path(tmp)
        archive = tmp / "source.zip"
        size = 0
        with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as bundle:
            bundle.writestr("entry.txt", entry)
            if recipe_data.get("kit"):
                stage_kit(tmp / "kit.zip",recipe_data["kit"],stop)
            if recipe_data["flaui"]:
                flaui_stage.stage(bundle)
            for prefix, root, hashes in (("source/", Path(source).resolve(), {n: files[n] for n in sources(entry, files)}),
                                         ("runtime/", Path(sys.base_prefix).resolve(), runtime_files())):
                for index, (name, expected) in enumerate(hashes.items()):
                    if index % 32 == 0 and stop():
                        raise RuntimeError("Windows source staging cancelled")
                    path = checked(root, name)
                    size += path.stat().st_size
                    if size > 192 * 1024**2:
                        raise ValueError("Windows source payload exceeds size budget")
                    data = path.read_bytes()
                    if hashlib.sha256(data).hexdigest() != expected:
                        raise ValueError("Windows source or runtime changed during staging")
                    bundle.writestr(prefix + name, data)
        refs = accessibility_references() if recipe_data.get("accessibility") else []
        if [sha(p) for p in refs] != recipe_data.get("accessibility", []):
            raise ValueError("Accessibility assemblies changed")
        (tmp / "adapter.cs").write_text(ADAPTER, encoding="utf-8")
        result = subprocess.run([str(compiler()), "/nologo", "/noconfig", "/target:winexe", "/platform:x64",
            "/reference:System.dll", "/reference:System.Core.dll", "/reference:System.Drawing.dll", "/reference:System.Windows.Forms.dll", "/reference:System.IO.Compression.dll",
            *(["/define:SUPERVISOR_UIA", *[f"/reference:{p}" for p in refs]] if refs else []),
            *([f"/reference:{speech_reference()}", "/define:SUPERVISOR_SPEECH"] if recipe_data["speech_reference"] else []),
            *(["/resource:kit.zip,kit.zip"] if recipe_data.get("kit") else []),
            *(["/define:SUPERVISOR_PROFILE_FIXTURE"] if recipe_data.get("profile_fixture") else []),
            *(["/define:SUPERVISOR_TOOL_LAB"] if recipe_data.get("tool_lab") else []),
            "/resource:source.zip,source.zip", "/out:adapter.exe", "adapter.cs"], cwd=tmp,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), capture_output=True, timeout=45)
        if result.returncode:
            raise ValueError("Windows source adapter compilation failed: " + result.stdout.decode(errors="replace")[-450:])
        shutil.copyfile(tmp / "adapter.exe", destination)
