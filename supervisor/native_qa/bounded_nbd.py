"""Strict loopback NBD write filter for an independently reviewed restore plan.

The caller owns the process for the entire QEMU lease. No discard, write-zeroes,
resize, structured replies or metadata operations are negotiated.
"""
import hashlib
import secrets
import socket
import struct
import subprocess
import threading
import time

from .build import sha
from .logical import receive

MAGIC = 0x4e42444d41474943
OPTIONS = 0x49484156454f5054
REPLY = 0x3e889045565a9
REQUEST = 0x25609513
SIMPLE = 0x67446698
CLUSTER = 65536
MAX_REQUEST = 32 * 1024**2


def permitted(offset, length, size, clusters):
    return (type(offset) is int and type(length) is int and length > 0
            and offset >= 0 and offset % 512 == 0 and length % 512 == 0
            and length <= MAX_REQUEST and offset + length <= size
            and all(i in clusters for i in range(offset // CLUSTER, (offset + length - 1) // CLUSTER + 1)))


def option_reply(sock, option, kind, payload=b""):
    sock.sendall(struct.pack(">QIII", REPLY, option, kind, len(payload)) + payload)


def bind_child_lifetime(process):
    """Kill the owned qemu-nbd child if its service process disappears."""
    import os
    if os.name != "nt":
        return None
    import ctypes
    from ctypes import wintypes
    kernel = ctypes.WinDLL("kernel32", use_last_error=True)
    kernel.CreateJobObjectW.argtypes = (ctypes.c_void_p, wintypes.LPCWSTR)
    kernel.CreateJobObjectW.restype = wintypes.HANDLE
    kernel.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    kernel.SetInformationJobObject.restype = wintypes.BOOL
    kernel.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    kernel.AssignProcessToJobObject.restype = wintypes.BOOL
    kernel.CloseHandle.argtypes = (wintypes.HANDLE,)
    kernel.CloseHandle.restype = wintypes.BOOL
    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD), ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t), ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]
    class IO(ctypes.Structure):
        _fields_ = [(name, ctypes.c_uint64) for name in ("ReadOperationCount", "WriteOperationCount",
                    "OtherOperationCount", "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]
    class Extended(ctypes.Structure):
        _fields_ = [("BasicLimitInformation", Basic), ("IoInfo", IO), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t)]
    job = kernel.CreateJobObjectW(None, None)
    if not job:
        raise ctypes.WinError(ctypes.get_last_error())
    limits = Extended()
    limits.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
    if (not kernel.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
            or not kernel.AssignProcessToJobObject(job, wintypes.HANDLE(int(process._handle)))):
        error = ctypes.get_last_error()
        kernel.CloseHandle(job)
        raise ctypes.WinError(error)
    return lambda: kernel.CloseHandle(job)


def parent_death_signal():
    """Linux qemu-nbd must not survive its owning filter service."""
    import ctypes
    import os
    import signal
    parent = os.getppid()
    if ctypes.CDLL(None, use_errno=True).prctl(1, signal.SIGTERM, 0, 0, 0) != 0 or os.getppid() != parent:
        os._exit(1)


class Backend:
    def __init__(self, tool, tool_sha, image, size, authorize):
        from pathlib import Path
        import os
        self.tool = Path(tool).resolve(strict=True)
        if sha(self.tool) != tool_sha:
            raise ValueError("NBD tool checksum differs")
        self.authorize = authorize
        authorize()
        with socket.socket() as reserved:
            reserved.bind(("127.0.0.1", 0))
            port = reserved.getsockname()[1]
        self.name = secrets.token_hex(24)
        flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
        self.process = subprocess.Popen([str(self.tool), "--bind=127.0.0.1", "--port=" + str(port),
            "--persistent", "--cache=writethrough", "--discard=ignore", "--detect-zeroes=off",
            "--format=qcow2", "--export-name=" + self.name, str(image)],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=flags,
            **({"preexec_fn": parent_death_signal} if os.name == "posix" and __import__("sys").platform == "linux" else {}))
        self.close_job = None
        try:
            self.close_job = bind_child_lifetime(self.process)
        except BaseException:
            self.process.terminate()
            self.process.wait(timeout=10)
            raise
        self.socket = None
        try:
            deadline = time.monotonic() + 10
            while time.monotonic() < deadline and self.process.poll() is None:
                try:
                    self.socket = socket.create_connection(("127.0.0.1", port), timeout=2)
                    break
                except OSError:
                    time.sleep(0.05)
            if self.socket is None:
                raise RuntimeError("Owned NBD backend did not start")
            s = self.socket
            s.settimeout(30)
            magic, opts, flags = struct.unpack(">QQH", receive(s, 18))
            if magic != MAGIC or opts != OPTIONS or not flags & 1:
                raise ValueError("Invalid NBD backend")
            client_flags = 1 | (2 if flags & 2 else 0)
            s.sendall(struct.pack(">I", client_flags))
            name = self.name.encode("ascii")
            s.sendall(struct.pack(">QII", OPTIONS, 1, len(name)) + name)
            actual_size, flags = struct.unpack(">QH", receive(s, 10))
            if not client_flags & 2:
                receive(s, 124)
            if actual_size != size or flags & 2:
                raise ValueError("NBD backend size or access differs")
        except BaseException:
            self.close()
            raise

    def request(self, command, offset, length, data=b""):
        self.authorize()
        if self.process.poll() is not None:
            raise RuntimeError("Owned NBD backend exited")
        self.socket.sendall(struct.pack(">IHHQQI", REQUEST, 0, command, 0, offset, length) + data)
        magic, error, handle = struct.unpack(">IIQ", receive(self.socket, 16))
        if magic != SIMPLE or error or handle:
            raise IOError("Owned NBD backend request failed")
        return receive(self.socket, length) if command == 0 else b""

    def close(self):
        if self.socket:
            self.socket.close()
        self.process.terminate()
        try:
            self.process.wait(timeout=10)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        if self.close_job:
            self.close_job()
            self.close_job = None


class WriteFilter:
    """One authenticated QEMU client; lifetime is owned by its coordinator."""
    def __init__(self, tool, tool_sha, image, size, allowed, authorize, quota=None):
        if size <= 0 or size % CLUSTER:
            raise ValueError("Invalid bounded target size")
        self.allowed = frozenset(allowed)
        if any(type(i) is not int or i < 0 or i >= size // CLUSTER for i in self.allowed):
            raise ValueError("Invalid bounded target ranges")
        self.size, self.authorize, self.quota = size, authorize, quota
        self.backend = Backend(tool, tool_sha, image, size, authorize)
        self.name = secrets.token_hex(24)
        self.listener = socket.socket()
        self.listener.bind(("127.0.0.1", 0))
        self.listener.listen(1)
        self.port = self.listener.getsockname()[1]
        self.client = None
        self.error = None
        self.thread = threading.Thread(target=self._serve, daemon=True)
        self.thread.start()

    def _serve(self):
        def check_flags(flags):
            if not flags & 1 or flags & ~3:
                raise ValueError("Invalid NBD client flags")

        def check_options(magic, length):
            if magic != OPTIONS or length > 4096:
                raise ValueError("Invalid NBD option")

        def valid_extent(length, offset):
            return length > 0 and offset % 512 == 0 and length % 512 == 0 and offset + length <= self.size

        def flush_request(command, offset, length):
            return command == 3 and offset == 0 and length == 0

        def permitted_write(command, valid_range):
            return command == 1 and valid_range and self.quota is not None

        def unmetered_write(command, offset, length):
            return command == 1 and self.quota is None and permitted(offset, length, self.size, self.allowed)

        try:
            self.client, _ = self.listener.accept()
            with self.client as sock:
                sock.settimeout(None)
                sock.sendall(struct.pack(">QQH", MAGIC, OPTIONS, 3))
                flags = struct.unpack(">I", receive(sock, 4))[0]
                check_flags(flags)
                while True:
                    magic, opt, length = struct.unpack(">QII", receive(sock, 16))
                    check_options(magic, length)
                    payload = receive(sock, length)
                    if opt == 1:  # EXPORT_NAME
                        if payload != self.name.encode():
                            raise ValueError("Unknown NBD export")
                        sock.sendall(struct.pack(">QH", self.size, 5) + (b"" if flags & 2 else bytes(124)))
                        break
                    if opt in (6, 7):  # INFO, GO
                        if len(payload) < 6:
                            raise ValueError("Invalid NBD information request")
                        n = struct.unpack_from(">I", payload)[0]
                        if payload[4:4+n] != self.name.encode():
                            option_reply(sock, opt, 0x80000006)
                            continue
                        option_reply(sock, opt, 3, struct.pack(">HQH", 0, self.size, 5))
                        option_reply(sock, opt, 1)
                        if opt == 7:
                            break
                        continue
                    if opt == 2:  # ABORT
                        option_reply(sock, opt, 1)
                        return
                    option_reply(sock, opt, 0x80000001)
                while True:
                    magic, flags, command, handle, offset, length = struct.unpack(">IHHQQI", receive(sock, 28))
                    if magic != REQUEST or length > MAX_REQUEST:
                        raise ValueError("Invalid NBD request")
                    if command == 2:
                        return
                    data = receive(sock, length) if command == 1 else b""
                    valid_range = (valid_extent(length, offset))
                    error, response = 0, b""
                    if flags or command not in (0, 1, 3):
                        error = 22
                    elif flush_request(command, offset, length):
                        self.backend.request(3, 0, 0)
                    elif command == 0 and valid_range:
                        response = self.backend.request(0, offset, length)
                    elif permitted_write(command, valid_range):
                        if self.quota.reserve(offset, length):
                            self.backend.request(1, offset, length, data)
                        else:
                            error = 28
                    elif unmetered_write(command, offset, length):
                        self.backend.request(1, offset, length, data)
                    else:
                        error = 22
                    sock.sendall(struct.pack(">IIQ", SIMPLE, error, handle) + response)
        except (EOFError, OSError, ValueError, RuntimeError) as exc:
            self.error = exc

    def close(self):
        if self.client:
            try:
                self.client.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            self.client.close()
        self.listener.close()
        self.backend.close()
        self.thread.join(timeout=2)
        if self.quota:
            self.quota.close()

def scan_index(image, tool, tool_sha, size, deadline, authorize):
    """Independently index full logical clusters from a stopped target."""
    from .logical import logical_digest
    if size <= 0 or size % CLUSTER:
        raise ValueError("Invalid indexed logical size")
    index = bytearray()
    def chunk(offset, data):
        if offset != len(index) // 32 * CLUSTER or len(data) % CLUSTER:
            raise ValueError("Unaligned logical index")
        for pos in range(0, len(data), CLUSTER):
            index.extend(hashlib.sha256(data[pos:pos + CLUSTER]).digest())
    digest = logical_digest(image, tool, tool_sha, size, deadline, authorize, chunk)
    return digest, bytes(index)


def make_plan(image, tool, tool_sha, size, source_index, source_index_sha,
              source_logical_sha, binding, deadline, authorize):
    """Compare a previously sealed source index with independently read target."""
    from pathlib import Path
    from .recovery import immutable_identity
    from . import contracts as c
    c.sha(source_index_sha)
    c.sha(source_logical_sha)
    c.sha(binding)
    if (len(source_index) != size // CLUSTER * 32 or
            hashlib.sha256(source_index).hexdigest() != source_index_sha):
        raise ValueError("Sealed source index differs")
    image = Path(image).resolve(strict=True)
    before = immutable_identity(image)
    target_sha, index = scan_index(image, tool, tool_sha, size, deadline, authorize)
    if before != immutable_identity(image):
        raise ValueError("Target changed during independent indexing")
    changed = [i for i in range(size // CLUSTER)
               if source_index[i*32:(i+1)*32] != index[i*32:(i+1)*32]]
    return {"version": 1, "binding": binding, "target": str(image), "target_identity": before,
            "size": size, "source_index_sha256": source_index_sha,
            "source_logical_sha256": source_logical_sha, "target_logical_sha256": target_sha,
            "changed_clusters": changed}


def bounded_allocation(tool, image, size, changed):
    from .extent_budget import allocation_bound, image_command
    info = image_command(tool, ["info", "--output=json", "-f", "qcow2", image])
    bound = allocation_bound(tool, image, info)
    if bound["virtual_bytes"] != size:
        raise ValueError("Bounded image size differs")
    # A mapped QCOW cluster can still be a sparse host-file hole. Count
    # every permitted cluster as new physical allocation, even when mapped.
    new = len(set(changed)) * CLUSTER
    return {"new_data_bytes": new, "format_metadata_bytes": bound["format_metadata_bytes"],
            "host_headroom_bytes": bound["host_headroom_bytes"],
            "additional_bytes": new + bound["format_metadata_bytes"] + bound["host_headroom_bytes"]}


def open_reviewed_filter(plan, expected_plan_sha, binding, tool, tool_sha, image_tool, image_tool_sha, authorize, deadline):
    """Revalidate the stopped target and plan before allowing a writable backend."""
    import shutil
    from .build import sha
    from pathlib import Path
    from . import contracts as c
    from .recovery import immutable_identity
    from .logical import logical_digest
    if sha(Path(image_tool)) != c.sha(image_tool_sha):
        raise ValueError("QCOW allocation tool checksum differs")
    if c.digest(plan) != c.sha(expected_plan_sha) or plan.get("binding") != c.sha(binding):
        raise ValueError("Bounded restore approval differs")
    if plan.get("version") != 1:
        raise ValueError("Unsupported bounded restore plan")
    image = Path(plan["target"]).resolve(strict=True)
    if immutable_identity(image) != plan["target_identity"]:
        raise ValueError("Bounded restore target identity differs")
    size = plan["size"]
    changed = plan["changed_clusters"]
    if changed != sorted(set(changed)) or any(type(i) is not int or not 0 <= i < size // CLUSTER for i in changed):
        raise ValueError("Invalid bounded restore ranges")
    observed = logical_digest(image, tool, tool_sha, size, deadline, authorize)
    if observed != plan["target_logical_sha256"] or immutable_identity(image) != plan["target_identity"]:
        raise ValueError("Bounded restore target changed")
    budget = bounded_allocation(image_tool, image, size, changed)
    if shutil.disk_usage(image.parent).free < budget["additional_bytes"]:
        raise ValueError("Insufficient bounded restore capacity")
    authorize()
    service = WriteFilter(tool, tool_sha, image, size, changed, authorize)
    try:
        # Recheck after the backend holds its image lock and before publishing
        # the endpoint. A replacement between scan and open must fail closed.
        if immutable_identity(image) != plan["target_identity"]:
            raise ValueError("Bounded restore target changed before backend lock")
        authorize()
        return service
    except BaseException:
        service.close()
        raise


def open_system_quota(plan, expected_plan_sha, tool, tool_sha, image_tool, image_tool_sha, authorize, ledger):
    """Open a reviewed system overlay with a durable unique-cluster quota."""
    import shutil
    from pathlib import Path
    from . import contracts as c
    from .recovery import immutable_identity, image_info
    from .extent_budget import allocation_bound
    from .write_quota import WriteQuota, CLUSTER, MAX_BYTES
    if (c.digest(plan) != c.sha(expected_plan_sha) or plan.get("kind") != "system_quota"
            or sha(Path(image_tool)) != c.sha(image_tool_sha)):
        raise ValueError("System quota plan or image tool differs")
    image = Path(plan["target"]).resolve(strict=True)
    if immutable_identity(image) != plan["target_identity"]:
        raise ValueError("System quota target changed")
    size, quota = plan["size"], plan["quota_bytes"]
    if type(quota) is not int or not 64 * 1024**2 <= quota <= MAX_BYTES or quota % CLUSTER:
        raise ValueError("System quota is outside policy")
    bound = allocation_bound(image_tool, image, image_info(image_tool, image))
    if bound["virtual_bytes"] != size or shutil.disk_usage(image.parent).free < (
            quota + bound["format_metadata_bytes"] + bound["host_headroom_bytes"]):
        raise ValueError("Insufficient host capacity for system write quota")
    authorize()
    q = WriteQuota(ledger, size, quota)
    service = None
    try:
        service = WriteFilter(tool, tool_sha, image, size, (), authorize, quota=q)
        if immutable_identity(image) != plan["target_identity"]:
            raise ValueError("System quota target changed before backend lock")
        authorize()
        return service
    except BaseException:
        if service:
            service.close()
        q.close()
        raise
