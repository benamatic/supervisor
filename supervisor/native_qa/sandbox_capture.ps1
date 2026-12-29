param([guid]$Id, [string]$OutputFile)
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null=[Windows.Graphics.Capture.GraphicsCaptureItem,Windows.Graphics.Capture,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Capture.Direct3D11CaptureFramePool,Windows.Graphics.Capture,ContentType=WindowsRuntime]
$null=[Windows.Graphics.DirectX.Direct3D11.IDirect3DDevice,Windows.Graphics.DirectX,ContentType=WindowsRuntime]
$null=[Windows.Graphics.Imaging.SoftwareBitmap,Windows.Graphics.Imaging,ContentType=WindowsRuntime]
$null=[Windows.Storage.Streams.Buffer,Windows.Storage.Streams,ContentType=WindowsRuntime]
Add-Type @'
using System;
using System.IO;
using System.Runtime.InteropServices;
public static class Display {
 [DllImport("d3d11.dll")] static extern int D3D11CreateDevice(IntPtr a,int driver,IntPtr s,uint flags,IntPtr l,uint count,uint sdk,out IntPtr device,out int level,out IntPtr context);
 [DllImport("d3d11.dll")] static extern int CreateDirect3D11DeviceFromDXGIDevice(IntPtr dxgi,out IntPtr device);
 [DllImport("combase.dll")] static extern int WindowsCreateString([MarshalAs(UnmanagedType.LPWStr)]string name,int length,out IntPtr h);
 [DllImport("combase.dll")] static extern int RoGetActivationFactory(IntPtr h, ref Guid iid,out IntPtr obj);
 [UnmanagedFunctionPointer(CallingConvention.StdCall)] delegate int FromWindow(IntPtr obj,IntPtr hwnd,ref Guid iid,out IntPtr item);
 [DllImport("user32.dll")] static extern bool IsIconic(IntPtr h);
 delegate bool Visit(IntPtr h,IntPtr data);
 [DllImport("user32.dll")] static extern bool EnumChildWindows(IntPtr h,Visit v,IntPtr data);
 [DllImport("user32.dll",CharSet=CharSet.Unicode)] static extern int GetClassName(IntPtr h,System.Text.StringBuilder name,int size);
 [DllImport("user32.dll")] static extern bool GetClientRect(IntPtr h, out Rect r);
 [DllImport("user32.dll")] static extern bool ClientToScreen(IntPtr h, ref Point p);
 [DllImport("dwmapi.dll")] static extern int DwmGetWindowAttribute(IntPtr h,int k,out Rect r,int size);
 [DllImport("user32.dll")] static extern IntPtr SetThreadDpiAwarenessContext(IntPtr c);
 [DllImport("user32.dll")] static extern uint GetWindowThreadProcessId(IntPtr h,out int p);
 struct Rect {public int l,t,r,b;}
 struct Point {public int x,y;}
 public static object Device(){
  IntPtr d,c,x,v; int l;
  Marshal.ThrowExceptionForHR(D3D11CreateDevice(IntPtr.Zero,1,IntPtr.Zero,32,IntPtr.Zero,0,7,out d,out l,out c));
  var iid=new Guid("54ec77fa-1377-44e6-8c32-88fd5f44c84c");
  Marshal.ThrowExceptionForHR(Marshal.QueryInterface(d,ref iid,out x));
  Marshal.ThrowExceptionForHR(CreateDirect3D11DeviceFromDXGIDevice(x,out v));
  return Marshal.GetObjectForIUnknown(v);
 }
 public static object Item(IntPtr hwnd,int pid){
  SetThreadDpiAwarenessContext(new IntPtr(-4));
  int actual;
  if(GetWindowThreadProcessId(hwnd,out actual)==0 || actual!=pid || IsIconic(hwnd)) throw new Exception("Keep the owned Sandbox window open and restored.");
  string name="Windows.Graphics.Capture.GraphicsCaptureItem";
  IntPtr h,f,v;
  Marshal.ThrowExceptionForHR(WindowsCreateString(name,name.Length,out h));
  var iid=new Guid("3628e81b-3cac-4c60-b7f4-23ce0e0c3356");
  Marshal.ThrowExceptionForHR(RoGetActivationFactory(h,ref iid,out f));
  var method=(FromWindow)Marshal.GetDelegateForFunctionPointer(Marshal.ReadIntPtr(Marshal.ReadIntPtr(f),3*IntPtr.Size),typeof(FromWindow));
  iid=new Guid("79c3f95b-31f7-4ec2-a464-632ef5d30760");
  Marshal.ThrowExceptionForHR(method(f,hwnd,ref iid,out v));
  return Marshal.GetObjectForIUnknown(v);
 }
 public static void Save(IntPtr hwnd,int w,int h,byte[] pixels,string path){
  Rect bounds,client; Point p=new Point();
  Marshal.ThrowExceptionForHR(DwmGetWindowAttribute(hwnd,9,out bounds,16));
  IntPtr desktop=IntPtr.Zero;
  EnumChildWindows(hwnd,delegate(IntPtr hChild,IntPtr data){
    var name=new System.Text.StringBuilder(128);
    GetClassName(hChild,name,128);
    if(name.ToString()=="UIContainerClass") desktop=hChild;
    return true;
  },IntPtr.Zero);
  if(desktop==IntPtr.Zero||!GetClientRect(desktop,out client)||!ClientToScreen(desktop,ref p)||w!=bounds.r-bounds.l||h!=bounds.b-bounds.t)throw new Exception("Sandbox resized");
  int left=p.x-bounds.l,top=p.y-bounds.t;
  if(left<0||top<0||client.r+left>w+1||client.b+top>h+1)throw new Exception("Unexpected Sandbox geometry");
  client.r=Math.Min(client.r,w-left);
  client.b=Math.Min(client.b,h-top);
  using(var file=File.Create(path)){
   byte[] header=System.Text.Encoding.ASCII.GetBytes("P6\n"+client.r+" "+client.b+"\n255\n");
   file.Write(header,0,header.Length);
   byte[] line=new byte[client.r*3];
   for(int y=top;y<top+client.b;y++){
    for(int x=0;x<client.r;x++){
     int i=((y*w)+left+x)*4;
     line[x*3]=pixels[i+2];line[x*3+1]=pixels[i+1];line[x*3+2]=pixels[i];
    }
    file.Write(line,0,line.Length);
   }
  }
 }
}
'@
$view=@(Get-CimInstance Win32_Process -Filter "Name='WindowsSandboxRemoteSession.exe'" | Where-Object {$_.CommandLine -match ("--id\s+"+$Id+"(\s|$)")})
if($view.Count -ne 1){throw "Missing owned Sandbox viewer"}
$client=Get-Process -Id $view[0].ProcessId
$hwnd=$client.MainWindowHandle
$item=[Display]::Item($hwnd,$client.Id)
$device=[Display]::Device()
$m=[Windows.Graphics.Capture.Direct3D11CaptureFramePool].GetMethod('CreateFreeThreaded')
$pool=$m.Invoke($null,@($device,[Enum]::ToObject($m.GetParameters()[1].ParameterType,87),2,$item.Size))
$session=$pool.CreateCaptureSession($item)
$session.StartCapture()
for($i=0;$i -lt 100;$i++){Start-Sleep -Milliseconds 40;$frame=$pool.TryGetNextFrame();if($frame){break}}
if(!$frame){throw 'No Sandbox frame'}
$copy=[Windows.Graphics.Imaging.SoftwareBitmap].GetMethods()|Where-Object {$_.Name -eq "CreateCopyFromSurfaceAsync" -and $_.GetParameters().Count -eq 1}
$op=$copy.Invoke($null,@($frame.Surface))
$method=[System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {$_.Name -eq 'AsTask' -and $_.IsGenericMethod -and $_.GetGenericArguments().Count -eq 1 -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -like 'IAsyncOperation?1'} | Select-Object -First 1
$bmp=$method.MakeGenericMethod([Windows.Graphics.Imaging.SoftwareBitmap]).Invoke($null,@($op)).GetAwaiter().GetResult()
$buffer=[Windows.Storage.Streams.Buffer]::new($bmp.PixelWidth*$bmp.PixelHeight*4)
$bmp.CopyToBuffer($buffer)
[Display]::Save($hwnd,$bmp.PixelWidth,$bmp.PixelHeight,[System.Runtime.InteropServices.WindowsRuntime.WindowsRuntimeBufferExtensions]::ToArray($buffer),$OutputFile)
$session.Dispose()
$pool.Dispose()
