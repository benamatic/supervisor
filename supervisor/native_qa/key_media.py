"""Private, lease-local read-only recovery key media. Key bytes never enter argv."""
import csv
import hashlib
import os
from pathlib import Path
import secrets
import stat
import subprocess

from . import contracts as c

NAME = "archive-key.raw"


def windows_system_executable(name):
    """Resolve a fixed system utility without trusting PATH or environment overrides."""
    if name not in {"whoami.exe", "icacls.exe", "shutdown.exe"} or os.name != "nt":
        raise ValueError("Unsupported Windows system utility")
    import ctypes
    from ctypes import wintypes
    get_directory = ctypes.WinDLL("kernel32", use_last_error=True).GetSystemDirectoryW
    get_directory.argtypes = (wintypes.LPWSTR, wintypes.UINT)
    get_directory.restype = wintypes.UINT
    buffer = ctypes.create_unicode_buffer(32768)
    size = get_directory(buffer, len(buffer))
    if not 0 < size < len(buffer):
        raise ctypes.WinError(ctypes.get_last_error())
    path = Path(buffer.value) / name
    if not path.is_absolute() or not path.is_file():
        raise ValueError("Windows system utility is unavailable")
    return str(path)


def regular(path):
    path = Path(path)
    if not path.is_absolute() or path.resolve(strict=True) != path:
        raise ValueError("Archive key path is linked or relative")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Archive key must be a single-link regular file")
    return info


def private_permissions(path):
    if os.name != "nt":
        if Path(path).stat().st_mode & 0o077:
            raise ValueError("Archive key permissions are too broad")
        return
    import json
    script = """$a=Get-Acl -LiteralPath $env:SQA_KEY_CHECK_PATH
$rules=@($a.GetAccessRules($true,$true,[System.Security.Principal.SecurityIdentifier]) |
    Where-Object {$_.AccessControlType -eq 'Allow'} |
    ForEach-Object {$_.IdentityReference.Value})
@{protected=$a.AreAccessRulesProtected; rules=$rules;
  user=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value} | ConvertTo-Json -Compress
"""
    env = dict(os.environ, SQA_KEY_CHECK_PATH=str(path))
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                            capture_output=True, check=True, text=True, timeout=20, env=env,
                            creationflags=subprocess.CREATE_NO_WINDOW)
    acl = json.loads(result.stdout)
    rules = set(acl["rules"])
    unexpected = rules - {"S-1-5-18", "S-1-5-32-544", acl["user"]}
    if not acl["protected"] or unexpected:
        details = {"protected": acl["protected"], "rule_count": len(rules),
                   "unexpected_count": len(unexpected), "current_user_present": acl["user"] in rules}
        raise ValueError("Archive key permissions are too broad: " + json.dumps(details, sort_keys=True))


def private_file(path, data):
    """Create with restricted permissions before writing any key material."""
    path = Path(path)
    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
        raise ValueError("Archive key directory is not owned")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt
        identity = subprocess.run([windows_system_executable("whoami.exe"), "/user", "/fo", "csv", "/nh"], capture_output=True,
                                  check=True, text=True, timeout=15,
                                  creationflags=subprocess.CREATE_NO_WINDOW).stdout
        sid = next(csv.reader(identity.splitlines()))[1]
        if not sid.startswith("S-1-") or any(ch not in "S-0123456789" for ch in sid):
            raise ValueError("Cannot establish private archive key owner")
        advapi = ctypes.WinDLL("advapi32", use_last_error=True)
        kernel = ctypes.WinDLL("kernel32", use_last_error=True)
        convert = advapi.ConvertStringSecurityDescriptorToSecurityDescriptorW
        convert.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, ctypes.POINTER(ctypes.c_void_p),
                            ctypes.POINTER(wintypes.DWORD))
        convert.restype = wintypes.BOOL
        class Attributes(ctypes.Structure):
            _fields_ = [("length", wintypes.DWORD), ("descriptor", ctypes.c_void_p),
                        ("inherit", wintypes.BOOL)]
        kernel.CreateFileW.argtypes = (wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD,
                                       ctypes.POINTER(Attributes), wintypes.DWORD, wintypes.DWORD, wintypes.HANDLE)
        kernel.CreateFileW.restype = wintypes.HANDLE
        kernel.LocalFree.argtypes = (ctypes.c_void_p,)
        kernel.LocalFree.restype = ctypes.c_void_p
        descriptor = ctypes.c_void_p()
        sddl = "D:P(A;;FA;;;SY)(A;;FA;;;BA)(A;;FA;;;" + sid + ")"
        if not convert(sddl, 1, ctypes.byref(descriptor), None):
            raise ctypes.WinError(ctypes.get_last_error())
        try:
            attrs = Attributes(ctypes.sizeof(Attributes), descriptor, False)
            handle = kernel.CreateFileW(str(path), 0x40000000, 0, ctypes.byref(attrs), 1, 0x80, None)
            if handle == wintypes.HANDLE(-1).value:
                raise ctypes.WinError(ctypes.get_last_error())
        finally:
            kernel.LocalFree(descriptor)
        fd = msvcrt.open_osfhandle(handle, os.O_WRONLY | os.O_BINARY)
    else:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0), 0o600)
    with os.fdopen(fd, "wb") as stream:
        stream.write(data)
        stream.flush()
        os.fsync(stream.fileno())
    return path


def create_key(path):
    """Provision a new operator-owned key and return its public binding."""
    key = secrets.token_bytes(32)
    private_file(path, key)
    return hashlib.sha256(key).hexdigest()


def stage(workspace, key_path, expected_sha256):
    workspace = Path(workspace)
    regular(Path(key_path))
    key = Path(key_path).read_bytes()
    if len(key) != 32 or hashlib.sha256(key).hexdigest() != c.sha(expected_sha256):
        raise ValueError("Archive key identity differs")
    private_permissions(key_path)
    path = private_file(workspace / NAME, key + bytes(480))
    return verify(path, expected_sha256)


def verify(path, expected_sha256):
    path = Path(path)
    regular(path)
    private_permissions(path)
    data = path.read_bytes()
    if (len(data) != 512 or data[32:] != bytes(480)
            or hashlib.sha256(data[:32]).hexdigest() != c.sha(expected_sha256)):
        raise ValueError("Archive key medium differs")
    return path


def remove(workspace, expected_sha256):
    path = Path(workspace) / NAME
    if path.exists():
        verify(path, expected_sha256)
        path.unlink()
