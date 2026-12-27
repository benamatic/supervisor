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


def windows_user_sid():
    identity = subprocess.run([windows_system_executable("whoami.exe"), "/user", "/fo", "csv", "/nh"],
                              capture_output=True, check=True, text=True, timeout=15,
                              creationflags=subprocess.CREATE_NO_WINDOW).stdout
    sid = next(csv.reader(identity.splitlines()))[1]
    if not sid.startswith("S-1-") or any(ch not in "S-0123456789" for ch in sid):
        raise ValueError("Cannot establish private archive key owner")
    return sid


def windows_private_permissions(path):
    """Inspect the actual file DACL and fail closed on missing or unreadable ACLs."""
    import ctypes
    from ctypes import wintypes as w
    adv = ctypes.WinDLL("advapi32", use_last_error=True)
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    pointer = ctypes.c_void_p
    adv.GetNamedSecurityInfoW.argtypes = (w.LPWSTR, w.DWORD, w.DWORD, pointer, pointer,
                                         ctypes.POINTER(pointer), pointer, ctypes.POINTER(pointer))
    adv.GetNamedSecurityInfoW.restype = w.DWORD
    adv.GetSecurityDescriptorControl.argtypes = (pointer, ctypes.POINTER(w.WORD), ctypes.POINTER(w.DWORD))
    adv.GetSecurityDescriptorControl.restype = w.BOOL
    adv.GetAclInformation.argtypes = (pointer, pointer, w.DWORD, ctypes.c_int)
    adv.GetAclInformation.restype = w.BOOL
    adv.GetAce.argtypes = (pointer, w.DWORD, ctypes.POINTER(pointer))
    adv.GetAce.restype = w.BOOL
    adv.ConvertSidToStringSidW.argtypes = (pointer, ctypes.POINTER(w.LPWSTR))
    adv.ConvertSidToStringSidW.restype = w.BOOL
    kernel.LocalFree.argtypes = (pointer,)
    kernel.LocalFree.restype = pointer
    dacl, descriptor = pointer(), pointer()
    error = adv.GetNamedSecurityInfoW(str(path), 1, 4, None, None, ctypes.byref(dacl), None,
                                      ctypes.byref(descriptor))
    if error:
        raise ctypes.WinError(error)
    try:
        control, revision = w.WORD(), w.DWORD()
        if not adv.GetSecurityDescriptorControl(descriptor, ctypes.byref(control), ctypes.byref(revision)):
            raise ctypes.WinError(ctypes.get_last_error())
        if not dacl or not control.value & 0x1000:
            raise ValueError("Archive key DACL is absent or unprotected")
        class AclSize(ctypes.Structure):
            _fields_ = [("count", w.DWORD), ("used", w.DWORD), ("free", w.DWORD)]
        info = AclSize()
        if not adv.GetAclInformation(dacl, ctypes.byref(info), ctypes.sizeof(info), 2):
            raise ctypes.WinError(ctypes.get_last_error())
        allowed = {"S-1-5-18", "S-1-5-32-544", windows_user_sid()}
        for index in range(info.count):
            ace = pointer()
            if not adv.GetAce(dacl, index, ctypes.byref(ace)):
                raise ctypes.WinError(ctypes.get_last_error())
            kind = ctypes.cast(ace, ctypes.POINTER(ctypes.c_ubyte))[0]
            if kind == 1:  # Deny ACE cannot broaden access.
                continue
            if kind != 0:  # Reject unsupported ACE formats.
                raise ValueError("Unsupported archive key DACL entry")
            sid = w.LPWSTR()
            if not adv.ConvertSidToStringSidW(ace.value + 8, ctypes.byref(sid)):
                raise ctypes.WinError(ctypes.get_last_error())
            try:
                if sid.value not in allowed:
                    raise ValueError("Archive key permissions are too broad")
            finally:
                kernel.LocalFree(ctypes.cast(sid, pointer))
    finally:
        kernel.LocalFree(descriptor)


def private_permissions(path):
    if os.name == "nt":
        windows_private_permissions(path)
    elif Path(path).stat().st_mode & 0o077:
        raise ValueError("Archive key permissions are too broad")


def private_file(path, data):
    """Create with restricted permissions before writing any key material."""
    path = Path(path)
    if not path.is_absolute() or path.parent.resolve(strict=True) != path.parent:
        raise ValueError("Archive key directory is not owned")
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt
        sid = windows_user_sid()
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
