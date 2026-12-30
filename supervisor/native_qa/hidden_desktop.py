"""Private Windows desktop lifetime and guest preview. No visible connection fallback."""
import base64
import hmac
from pathlib import Path
import secrets
import struct
import subprocess
import time
import uuid

from .locking import try_lock

# Compiled and called only inside the disposable guest before any test app.
GUEST_AUDIO = r"""
[ComImport,Guid("BCDE0395-E52F-467C-8E3D-C4579291692E")]class Enumerator{}
[ComImport,Guid("A95664D2-9614-4F35-A746-DE8DB63617E6"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface Devices{void EnumAudioEndpoints();void GetDefaultAudioEndpoint(int f,int role,out Device d);}
[ComImport,Guid("D666063F-1587-4E43-81F1-B948E807363F"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface Device{void Activate(ref Guid g,int c,IntPtr p,[MarshalAs(UnmanagedType.IUnknown)]out object o);}
[ComImport,Guid("5CDF2C82-841E-4546-9722-0CF74078229A"),InterfaceType(ComInterfaceType.InterfaceIsIUnknown)]
interface Vol{// Unused IAudioEndpointVolume slots. Only SetMute and GetMute are called.
 void RegisterControlChangeNotify();void UnregisterControlChangeNotify();void GetChannelCount();
 void SetMasterVolumeLevel();void SetMasterVolumeLevelScalar();void GetMasterVolumeLevel();void GetMasterVolumeLevelScalar();
 void SetChannelVolumeLevel();void SetChannelVolumeLevelScalar();void GetChannelVolumeLevel();void GetChannelVolumeLevelScalar();
void SetMute([MarshalAs(UnmanagedType.Bool)]bool x,ref Guid g);void GetMute([MarshalAs(UnmanagedType.Bool)]out bool value);}
public class GuestSound{
 public static void Silence(){
 if(Environment.UserName!="WDAGUtilityAccount" || !(System.IO.File.Exists(@"C:\SupervisorInput\session.json") || System.IO.File.Exists(@"C:\Payload\bootstrap")))throw new Exception();
 var e=(Devices)new Enumerator();
 for(int i=0;i<3;i++){
 Device dev;e.GetDefaultAudioEndpoint(0,i,out dev);
 object v;Guid id=typeof(Vol).GUID;
 dev.Activate(ref id,23,IntPtr.Zero,out v);
 var volume=(Vol)v;Guid context=Guid.Empty;
 volume.SetMute(true,ref context);bool muted;volume.GetMute(out muted);
 if(!muted)throw new Exception("Guest endpoint did not mute");
 }
 }
}
"""

# Separate, pre-candidate observer. An authenticated guest frame is NOT a host observation.
OBSERVER = r"""
class Preview {
 [System.Runtime.InteropServices.DllImport("user32.dll")] static extern bool SetProcessDPIAware();
 public static void Start(){
  SetProcessDPIAware();
  // The Remote Audio endpoint may still be negotiating at sign-in.
  for(int attempt=0;attempt<30;attempt++){
   try { GuestSound.Silence();break; }
   catch { if(attempt==29)return;Thread.Sleep(500); }
  }
  byte[] key=File.ReadAllBytes(@"C:\Payload\bootstrap");
  var r=Screen.PrimaryScreen.Bounds;
  if(r.Width>4096 || r.Height>4096 || r.X!=0 || r.Y!=0)return;
  var work=Screen.PrimaryScreen.WorkingArea;
  int visible=(work.Top==0 && work.Bottom>0 && work.Bottom<=r.Height)?work.Bottom:r.Height;
  using(var mac=new System.Security.Cryptography.HMACSHA256(key))
  using(var bmp=new System.Drawing.Bitmap(r.Width,r.Height,System.Drawing.Imaging.PixelFormat.Format24bppRgb))
  using(var g=System.Drawing.Graphics.FromImage(bmp)){
   int stride=(r.Width*3+3)&~3;
   var bytes=new byte[24+stride*r.Height];
   Array.Copy(BitConverter.GetBytes(r.Width),0,bytes,8,4);
   Array.Copy(BitConverter.GetBytes(r.Height),0,bytes,12,4);
   Array.Copy(BitConverter.GetBytes(visible),0,bytes,16,4);
   int seq=0;
   // Reuse the pixels in each slot while the screen is unchanged. Still sign
   // the new sequence, acquisition time and complete image on every sample.
   var previous=new byte[2][];
   var hash=System.Security.Cryptography.SHA256.Create();
   while(true){
    long acquired=DateTime.UtcNow.ToFileTimeUtc();
    g.CopyFromScreen(0,0,0,0,r.Size);
    var bits=bmp.LockBits(r,System.Drawing.Imaging.ImageLockMode.ReadOnly,bmp.PixelFormat);
    try{
     if(bits.Stride!=stride)return;
     Marshal.Copy(bits.Scan0,bytes,24,stride*r.Height);
    }finally{bmp.UnlockBits(bits);}
    Array.Copy(BitConverter.GetBytes(acquired),bytes,8);
    Array.Copy(BitConverter.GetBytes(++seq),0,bytes,20,4);
    byte[] signature=mac.ComputeHash(bytes);
    byte[] pixels=hash.ComputeHash(bytes,24,bytes.Length-24);
    int slot=seq%2;
    bool same=previous[slot]!=null;
    for(int i=0;same && i<pixels.Length;i++)same=pixels[i]==previous[slot][i];
    try{
     using(var f=new FileStream(@"C:\Feed\frame"+(seq%2),FileMode.OpenOrCreate,FileAccess.Write,FileShare.ReadWrite)){
      if(f.Length!=bytes.Length+32){same=false;f.SetLength(bytes.Length+32);}
      f.Write(bytes,0,same?24:bytes.Length);
      f.Position=bytes.Length;
      f.Write(signature,0,signature.Length);
     }
    previous[slot]=pixels;
    }catch(IOException){previous[slot]=null;}
    Thread.Sleep(350);
   }
  }
 }
}
"""

def connect(folder, identity):
    folder = Path(folder).resolve()
    identity = str(uuid.UUID(identity))
    active = folder/"hidden.active"
    active.write_text(identity)
    ready = folder/"hidden.ready"
    ready.unlink(missing_ok=True)
    script = Path(__file__).with_name("sandbox_hidden.ps1")
    with (folder/"hidden.log").open("wb") as log:
        proc = subprocess.Popen(["powershell.exe","-NoProfile","-NonInteractive","-File",
                                 str(script),identity,str(folder)], stdout=log, stderr=log,
                                creationflags=subprocess.CREATE_NO_WINDOW)
    try:
        deadline = time.monotonic()+45
        while time.monotonic()<deadline and proc.poll() is None:
            if ready.is_file() and ready.read_text()==identity:
                return
            time.sleep(.2)
        raise RuntimeError("Private Sandbox desktop unavailable. Check the Microsoft Sandbox client.")
    except BaseException:
        active.unlink(missing_ok=True)
        raise


def disconnect(folder):
    (folder/"hidden.active").unlink(missing_ok=True)
    deadline=time.monotonic()+6
    while (folder/"hidden.ready").exists() and time.monotonic()<deadline:
        time.sleep(.1)
    if (folder/"hidden.ready").exists():
        raise RuntimeError("Private Sandbox client did not exit")


def prepare(folder):
    (folder/"feed").mkdir()
    secret = secrets.token_bytes(32)
    (folder/"observer.key").write_bytes(secret)
    (folder/"payload/bootstrap").write_bytes(secret)


def decode(raw, key, now, work_area=False):
    if len(raw)<56 or len(key)!=32 or not hmac.compare_digest(
            hmac.digest(key,memoryview(raw)[:-32],"sha256"),raw[-32:]):
        raise ValueError("Invalid Sandbox frame authentication")
    stamp,w,h,visible,number=struct.unpack_from("<QIIII",raw)
    age=now-(stamp/10000000-11644473600)
    stride=(w*3+3)&~3
    if (not 0<w<=4096 or not 0<visible<=h<=4096 or not number
            or len(raw)!=56+stride*h or not -1<=age<=3):
        raise ValueError("Expired or malformed Sandbox frame")
    if work_area:
        h=visible
    bgr=raw[24:24+h*stride]
    if stride!=w*3:
        bgr=b"".join(bgr[i:i+w*3] for i in range(0,len(bgr),stride))
    rgb=bytearray(len(bgr))
    rgb[0::3],rgb[1::3],rgb[2::3]=bgr[2::3],bgr[1::3],bgr[0::3]
    if not any(rgb):
        raise ValueError("Blank Sandbox frame")
    return f"P6\n{w} {h}\n255\n".encode()+rgb


def check(folder, identity):
    if ((folder/"hidden.active").read_text()!=identity or
            (folder/"hidden.ready").read_text()!=identity):
        raise ValueError("Detached Sandbox viewer")


def after_input(folder):
    # Host-only timestamp. Captures must start after the delivery acknowledgement.
    (Path(folder)/"after-input").write_text(str(time.time_ns()//100 + 116444736000000000))


def _admit(folder, number, stamp):
    lock=try_lock(folder/"sequence.lock")
    if lock is None:
        return False
    with lock:
        barrier=folder/"after-input"
        if barrier.exists() and stamp<=int(barrier.read_text()):
            return False
        cursor=folder/"sequence"
        last=int(cursor.read_text()) if cursor.exists() else 0
        if number<last:
            return False
        if number>last:
            cursor.write_text(str(number))
        return True


def frame(folder, identity, *, work_area=False, timeout=4):
    folder=Path(folder)
    check(folder,identity)
    key=(folder/"observer.key").read_bytes()
    deadline=time.monotonic()+timeout
    while time.monotonic()<deadline:
        packets=[]
        for path in (folder/"feed/frame0",folder/"feed/frame1"):
            try:
                if path.is_symlink() or path.resolve()!=path or not path.is_file():
                    continue
                with path.open("rb") as stream:
                    raw=stream.read(4096*4096*3+57)
                if len(raw)>=56:
                    packets.append((struct.unpack_from("<I",raw,20)[0],raw))
            except OSError:
                continue
        for number,raw in sorted(packets,key=lambda item:item[0],reverse=True):
            try:
                ppm=decode(raw,key,time.time(),work_area)
                if not _admit(folder,number,struct.unpack_from("<Q",raw)[0]):
                    continue
            except (ValueError,OSError):
                continue
            check(folder,identity)
            return ppm
        time.sleep(.08)
    raise ValueError("No current authenticated Sandbox preview")


def exchange(folder, identity, command):
    folder=Path(folder)
    check(folder,identity)
    token=secrets.token_hex(8)
    if len(command)>480 or "\n" in command or "\r" in command:
        raise ValueError("Invalid guest request")
    from .sandbox import guest
    guest(identity,"mail",base64.b64encode((token+" "+command).encode("ascii")).decode("ascii"))
    path=folder/"feed"/token
    deadline=time.monotonic()+(120 if command=="kit" else 15)
    while time.monotonic()<deadline:
        if path.is_file() and not path.is_symlink() and path.resolve()==path:
            with path.open("rb") as stream:
                raw=stream.read(25001)
            if len(raw)>25000:
                raise ValueError("Oversized guest response")
            if raw.endswith(b"\n"):
                check(folder,identity)
                result=raw[:-1].decode("utf8")
                if result in ("sent","close requested"):
                    after_input(folder)
                return result
        time.sleep(.04)
    raise TimeoutError("Sandbox tool did not answer")
