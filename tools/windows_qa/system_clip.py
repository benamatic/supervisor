"""Win32 system clipboard transaction. Never persist or log the original data."""

import ctypes as ct
from ctypes import wintypes as w
import win32clipboard as cb
import win32gui as gui

kernel = ct.WinDLL("kernel32", use_last_error=True)
user = ct.WinDLL("user32", use_last_error=True)


def bind(lib, name, result, *args):
    fn = getattr(lib, name)
    fn.restype = result
    fn.argtypes = args
    return fn


alloc = bind(kernel, "GlobalAlloc", w.HANDLE, w.UINT, ct.c_size_t)
lock = bind(kernel, "GlobalLock", ct.c_void_p, w.HANDLE)
unlock = bind(kernel, "GlobalUnlock", w.BOOL, w.HANDLE)
free = bind(kernel, "GlobalFree", w.HANDLE, w.HANDLE)
put = bind(user, "SetClipboardData", w.HANDLE, w.UINT, w.HANDLE)


def snapshot():
    data = {}
    f = 0
    bitmap = False
    while f := cb.EnumClipboardFormats(f):
        if f == 2:
            bitmap = True
            continue
        if f >= 49152:
            name = cb.GetClipboardFormatName(f)
            if name in ("DataObject", "Ole Private Data"):
                continue  # transient OLE owner references, not transferable payloads
            if name not in (
                "PNG",
                "CanUploadToCloudClipboard",
                "CanIncludeInClipboardHistory",
                "HTML Format",
                "Rich Text Format",
                "ExcludeClipboardContentFromMonitorProcessing",
            ):
                raise ValueError("unsupported registered clipboard format")
        elif f not in (1, 7, 8, 13, 15, 16, 17):
            raise ValueError("unsupported native clipboard format")
        data[f] = cb.GetGlobalMemory(cb.GetClipboardDataHandle(f))
        if not data[f]:
            raise ValueError("empty clipboard handle")
    if bitmap and not (8 in data or 17 in data):
        raise ValueError("bitmap has no DIB representation")
    return data


def reserve(data):
    handle = alloc(0x42, len(data))
    if not handle:
        raise MemoryError()
    ptr = lock(handle)
    if not ptr:
        free(handle)
        raise MemoryError()
    ct.memmove(ptr, data, len(data))
    unlock(handle)
    return handle


def roundtrip(text):
    if not text or "\x00" in text:
        raise ValueError("invalid text")
    owner = gui.CreateWindow("STATIC", "Clipboard test", 0, 0, 0, 1, 1, 0, 0, 0, None)
    pending = {}
    try:
        cb.OpenClipboard(owner)
        try:
            saved = snapshot()
            for fmt, data in saved.items():
                pending[fmt] = reserve(data)
            cb.EmptyClipboard()
            try:
                cb.SetClipboardText(text, 13)
                observed = cb.GetClipboardData(13)
            finally:
                cb.EmptyClipboard()
                for fmt in list(pending):
                    if put(fmt, pending[fmt]):
                        del pending[fmt]
                if pending:
                    raise RuntimeError("payload restore failed")
                if snapshot() != saved:
                    raise RuntimeError("payload verification failed")
            return observed
        finally:
            cb.CloseClipboard()
    finally:
        for h in pending.values():
            free(h)
        gui.DestroyWindow(owner)
