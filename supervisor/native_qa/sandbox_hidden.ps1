param([guid]$Identity,[string]$Folder)
$ErrorActionPreference='Stop'
Add-Type @"
using System;
using System.Runtime.InteropServices;
public static class Launch {
 [StructLayout(LayoutKind.Sequential,CharSet=CharSet.Unicode)] struct SI {public int cb;public string reserved,desktop,title;public int x,y,w,h,cx,cy,fill,flags; public short show,cb2;public IntPtr reserved2,input,output,error;}
 [StructLayout(LayoutKind.Sequential)] struct PI {public IntPtr process,thread;public int pid,tid;}
 [DllImport("user32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern IntPtr CreateDesktop(string name,IntPtr a,IntPtr b,int flags,int access,IntPtr sec);
 [DllImport("user32.dll")] static extern bool CloseDesktop(IntPtr d);
 [DllImport("kernel32.dll",CharSet=CharSet.Unicode,SetLastError=true)] static extern bool CreateProcess(string app,string cmd,IntPtr a,IntPtr b,bool inherit,int flags,IntPtr env,string cwd,ref SI si,out PI pi);
 [DllImport("kernel32.dll")] static extern bool CloseHandle(IntPtr h);
 [DllImport("kernel32.dll")] static extern int WaitForSingleObject(IntPtr h,int ms);
 [DllImport("kernel32.dll")] static extern bool TerminateProcess(IntPtr h,int code);

 [DllImport("user32.dll")] static extern bool EnumDesktopWindows(IntPtr desk, Callback callback, IntPtr data);
 delegate bool Callback(IntPtr h, IntPtr data);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr hwnd,out int pid);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr hwnd,System.Text.StringBuilder buffer,int size);
 static bool OwnsViewer(IntPtr desk,int pid){
  bool found=false;
  EnumDesktopWindows(desk,delegate(IntPtr hwnd,IntPtr ignored){
    int actual;GetWindowThreadProcessId(hwnd,out actual);
    if(actual==pid){
     var name=new System.Text.StringBuilder(128);
     GetClassName(hwnd,name,128);
     if(name.ToString()=="WinUIDesktopWin32WindowClass")found=true;
    }
    return !found;
  },IntPtr.Zero);
  return found;
 }
 public static void Run(string path,Guid id,string folder){
  string name="Supervisor"+id.ToString("N");
  IntPtr d=CreateDesktop(name,IntPtr.Zero,IntPtr.Zero,0,0x1ff,IntPtr.Zero);
  if(d==IntPtr.Zero)throw new System.ComponentModel.Win32Exception();
  try{
   SI s=new SI();s.cb=Marshal.SizeOf(s);s.desktop=name;PI p;
   string command="WindowsSandboxRemoteSession.exe --id "+id.ToString();
   if(!CreateProcess(path,command,IntPtr.Zero,IntPtr.Zero,false,0x08000000,IntPtr.Zero,System.IO.Path.GetDirectoryName(path),ref s,out p))
    throw new System.ComponentModel.Win32Exception();
   CloseHandle(p.thread);
   string ready=System.IO.Path.Combine(folder,"hidden.ready");
   try{
    bool seen=false;
    while(WaitForSingleObject(p.process,250)==258 && System.IO.File.Exists(System.IO.Path.Combine(folder,"hidden.active"))){
     if(!seen && OwnsViewer(d,p.pid)){
      System.IO.File.WriteAllText(ready,id.ToString());
      seen=true;
     }
    }
   }finally{
    if(WaitForSingleObject(p.process,1000)==258){
     TerminateProcess(p.process,1);
     if(WaitForSingleObject(p.process,3000)!=0)throw new Exception("Sandbox client did not exit");
    }
    CloseHandle(p.process);
    System.IO.File.Delete(ready);
   }
  }finally{CloseDesktop(d);}
 }
}
"@
$package=Get-AppxPackage -Name MicrosoftWindows.WindowsSandbox | Select-Object -First 1
$client=Join-Path $package.InstallLocation WindowsSandboxRemoteSession.exe
[Launch]::Run($client,$Identity,$Folder)
