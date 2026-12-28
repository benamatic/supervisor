"""Own subprocess trees for the duration of a foreground agency operation."""
from __future__ import annotations

import ctypes
import os
import signal
import subprocess
import time
from pathlib import Path
from typing import Callable


class Interrupted(Exception):
    pass


if os.name == "nt":
    from ctypes import wintypes as w

    k = ctypes.WinDLL("kernel32", use_last_error=True)

    class BasicLimits(ctypes.Structure):
        _fields_ = [("ProcessTime", ctypes.c_longlong), ("JobTime", ctypes.c_longlong),
                    ("Flags", w.DWORD), ("MinWS", ctypes.c_size_t), ("MaxWS", ctypes.c_size_t),
                    ("ActiveLimit", w.DWORD), ("Affinity", ctypes.c_size_t),
                    ("Priority", w.DWORD), ("Scheduling", w.DWORD)]

    class IoCounters(ctypes.Structure):
        _fields_ = [(name, ctypes.c_ulonglong) for name in
                    ("ReadOps", "WriteOps", "OtherOps", "ReadBytes", "WriteBytes", "OtherBytes")]

    class ExtendedLimits(ctypes.Structure):
        _fields_ = [("Basic", BasicLimits), ("Io", IoCounters),
                    ("ProcessMemory", ctypes.c_size_t), ("JobMemory", ctypes.c_size_t),
                    ("PeakProcessMemory", ctypes.c_size_t), ("PeakJobMemory", ctypes.c_size_t)]

    class Startup(ctypes.Structure):
        _fields_ = [("cb", w.DWORD), ("lpReserved", w.LPWSTR), ("lpDesktop", w.LPWSTR),
                    ("lpTitle", w.LPWSTR), ("dwX", w.DWORD), ("dwY", w.DWORD), ("dwXSize", w.DWORD),
                    ("dwYSize", w.DWORD), ("dwXCountChars", w.DWORD), ("dwYCountChars", w.DWORD),
                    ("dwFillAttribute", w.DWORD), ("dwFlags", w.DWORD), ("wShowWindow", w.WORD),
                    ("cbReserved2", w.WORD), ("lpReserved2", w.LPBYTE),
                    ("hStdInput", w.HANDLE), ("hStdOutput", w.HANDLE), ("hStdError", w.HANDLE)]

    class StartupEx(ctypes.Structure):
        _fields_ = [("StartupInfo", Startup), ("AttributeList", w.LPVOID)]

    class ProcessInfo(ctypes.Structure):
        _fields_ = [("hProcess", w.HANDLE), ("hThread", w.HANDLE), ("dwProcessId", w.DWORD),
                    ("dwThreadId", w.DWORD)]

    for name, args, result in [
        ("CreateJobObjectW", [w.LPVOID, w.LPCWSTR], w.HANDLE),
        ("SetInformationJobObject", [w.HANDLE, ctypes.c_int, w.LPVOID, w.DWORD], w.BOOL),
        ("TerminateJobObject", [w.HANDLE, w.UINT], w.BOOL),
        ("CloseHandle", [w.HANDLE], w.BOOL),
        ("GetCurrentProcess", [], w.HANDLE),
        ("DuplicateHandle", [w.HANDLE, w.HANDLE, w.HANDLE, ctypes.POINTER(w.HANDLE),
                             w.DWORD, w.BOOL, w.DWORD], w.BOOL),
        ("InitializeProcThreadAttributeList", [w.LPVOID, w.DWORD, w.DWORD,
                                                ctypes.POINTER(ctypes.c_size_t)], w.BOOL),
        ("UpdateProcThreadAttribute", [w.LPVOID, w.DWORD, ctypes.c_size_t, w.LPVOID,
                                       ctypes.c_size_t, w.LPVOID, w.LPVOID], w.BOOL),
        ("DeleteProcThreadAttributeList", [w.LPVOID], None),
        ("CreateProcessW", [w.LPCWSTR, w.LPWSTR, w.LPVOID, w.LPVOID, w.BOOL, w.DWORD,
                            w.LPVOID, w.LPCWSTR, w.LPVOID, ctypes.POINTER(ProcessInfo)], w.BOOL),
        ("ResumeThread", [w.HANDLE], w.DWORD),
        ("TerminateProcess", [w.HANDLE, w.UINT], w.BOOL),
        ("WaitForSingleObject", [w.HANDLE, w.DWORD], w.DWORD),
        ("GetExitCodeProcess", [w.HANDLE, ctypes.POINTER(w.DWORD)], w.BOOL),
    ]:
        fn = getattr(k, name)
        fn.argtypes, fn.restype = args, result

    def checked(value):
        if not value:
            raise ctypes.WinError(ctypes.get_last_error())
        return value

    class WindowsProcess:
        """Create inside the owned job atomically, including before first execution."""
        def __init__(self, argv, job, *, cwd, stdin, stdout, stderr, env):
            import msvcrt
            self.args = argv
            self.handle = None
            self.returncode = None
            handles = []
            size = ctypes.c_size_t()
            k.InitializeProcThreadAttributeList(None, 2, 0, ctypes.byref(size))
            buffer = ctypes.create_string_buffer(size.value)
            attrs = ctypes.cast(buffer, w.LPVOID)
            initialized = False
            pi = ProcessInfo()
            try:
                checked(k.InitializeProcThreadAttributeList(attrs, 2, 0, ctypes.byref(size)))
                initialized = True
                with open(os.devnull, "rb") as devnull:
                    current = k.GetCurrentProcess()
                    for stream in (devnull if stdin == subprocess.DEVNULL else stdin, stdout, stderr):
                        duplicate = w.HANDLE()
                        checked(k.DuplicateHandle(current, msvcrt.get_osfhandle(stream.fileno()),
                                                  current, ctypes.byref(duplicate), 0, True, 2))
                        handles.append(duplicate.value)
                    inherited = (w.HANDLE * len(handles))(*handles)
                    jobs = (w.HANDLE * 1)(job)
                    checked(k.UpdateProcThreadAttribute(attrs, 0, 0x00020002, inherited,
                                                        ctypes.sizeof(inherited), None, None))
                    checked(k.UpdateProcThreadAttribute(attrs, 0, 0x0002000D, jobs,
                                                        ctypes.sizeof(jobs), None, None))
                    startup = StartupEx()
                    startup.StartupInfo.cb = ctypes.sizeof(startup)
                    startup.StartupInfo.dwFlags = 0x100
                    startup.StartupInfo.hStdInput, startup.StartupInfo.hStdOutput, startup.StartupInfo.hStdError = handles
                    startup.AttributeList = attrs
                    command = ctypes.create_unicode_buffer(subprocess.list2cmdline([str(arg) for arg in argv]))
                    block = None if env is None else ctypes.create_unicode_buffer(
                        "\0".join(key + "=" + str(value) for key, value in sorted(env.items(), key=lambda item: item[0].upper())) + "\0\0")
                    checked(k.CreateProcessW(None, command, None, None, True,
                            0x00080000 | 0x00000400 | 0x00000004 | subprocess.CREATE_NEW_PROCESS_GROUP,
                            block, str(cwd), ctypes.byref(startup), ctypes.byref(pi)))
                self.handle = pi.hProcess
                self.pid = pi.dwProcessId
                if k.ResumeThread(pi.hThread) == 0xffffffff:
                    raise ctypes.WinError(ctypes.get_last_error())
            except BaseException:
                if pi.hProcess:
                    k.TerminateProcess(pi.hProcess, 1)
                    k.CloseHandle(pi.hProcess)
                    self.handle = None
                raise
            finally:
                if pi.hThread:
                    k.CloseHandle(pi.hThread)
                if initialized:
                    k.DeleteProcThreadAttributeList(attrs)
                for handle in handles:
                    k.CloseHandle(handle)

        def poll(self):
            if self.returncode is None:
                status = k.WaitForSingleObject(self.handle, 0)
                if status == 0x102:
                    return None
                if status != 0:
                    raise ctypes.WinError(ctypes.get_last_error())
                code = w.DWORD()
                checked(k.GetExitCodeProcess(self.handle, ctypes.byref(code)))
                self.returncode = code.value
            return self.returncode

        def wait(self, timeout=None):
            status = k.WaitForSingleObject(self.handle, 0xffffffff if timeout is None else max(0, int(timeout * 1000)))
            if status == 0x102:
                raise subprocess.TimeoutExpired(self.args, timeout)
            if status != 0:
                raise ctypes.WinError(ctypes.get_last_error())
            return self.poll()

        def kill(self):
            if self.poll() is None:
                checked(k.TerminateProcess(self.handle, 1))

        def close_handle(self):
            if self.handle:
                k.CloseHandle(self.handle)
                self.handle = None


class OwnedProcess:
    def __init__(self, argv, *, cwd, stdin, stdout, stderr, env=None):
        self.job = None
        self.process = None
        if os.name == "nt":
            job = checked(k.CreateJobObjectW(None, None))
            self.job = job
            try:
                limits = ExtendedLimits()
                limits.Basic.Flags = 0x2000  # JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE
                checked(k.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits)))
                self.process = WindowsProcess(argv, job, cwd=cwd, stdin=stdin, stdout=stdout, stderr=stderr, env=env)
            except BaseException:
                if self.process is not None:
                    self.process.kill()
                    self.process.wait()
                    self.process.close_handle()
                k.CloseHandle(job)
                self.job = None
                raise
        else:
            self.process = subprocess.Popen(argv, cwd=cwd, stdin=stdin, stdout=stdout,
                                            stderr=stderr, env=env, start_new_session=True)

    def terminate(self):
        p = self.process
        if os.name == "nt":
            if self.job:
                checked(k.TerminateJobObject(self.job, 1))
        else:
            try:
                os.killpg(p.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass

    def close(self):
        if os.name == "nt" and self.job:
            k.CloseHandle(self.job)
            self.job = None
        elif os.name != "nt" and self.process.poll() is None:
            self.terminate()
        try:
            if self.process.poll() is None:
                self.process.wait(timeout=10)
        finally:
            if os.name == "nt":
                self.process.close_handle()


def run_owned(argv: list[str], *, cwd: Path, stdin_path: Path | None, stdout_path: Path,
              stderr_path: Path, env: dict | None, should_stop: Callable[[], bool],
              timeout: float | None = None, process_record: Path | None = None) -> int:
    """Run one owned process tree, preserving output even when interrupted."""
    import contextlib
    timeout = 600 if timeout is None else timeout
    if timeout <= 0:
        raise ValueError("Process timeout must be positive")
    with contextlib.ExitStack() as stack:
        stdin = stack.enter_context(stdin_path.open("rb")) if stdin_path else subprocess.DEVNULL
        stdout = stack.enter_context(stdout_path.open("wb"))
        stderr = stack.enter_context(stderr_path.open("wb"))
        if should_stop():
            raise Interrupted("Control requested before launch")
        record = None
        if process_record is not None:
            import governance
            record = {"schema_version": 1, "state": "starting", "owner_pid": os.getpid(),
                      "argv_sha256": governance.digest(argv), "cwd": str(cwd), "started_at": governance.utc()}
            governance.atomic(process_record, record)
        owner = OwnedProcess(argv, cwd=str(cwd), stdin=stdin, stdout=stdout, stderr=stderr, env=env)
        start = time.monotonic()
        if record is not None:
            record.update(state="owned", pid=owner.process.pid)
            governance.atomic(process_record, record)
        try:
            while owner.process.poll() is None:
                if should_stop() or (timeout is not None and time.monotonic() - start > timeout):
                    owner.terminate()
                    owner.process.wait(timeout=10)
                    if should_stop():
                        raise Interrupted("Control requested")
                    raise TimeoutError("Owned process timed out")
                time.sleep(0.1)
            return owner.process.returncode
        finally:
            owner.close()
            if record is not None:
                record.update(state="released", finished_at=governance.utc(), exit_code=owner.process.returncode)
                governance.atomic(process_record, record)
