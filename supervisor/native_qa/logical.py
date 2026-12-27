"""Read-only logical QCOW2 verification using a pinned local QEMU NBD server."""
import hashlib
import os
import secrets
import socket
import struct
import subprocess
import time
from pathlib import Path

from .build import sha


def receive(sock, size):
    data = bytearray()
    while len(data) < size:
        part = sock.recv(size - len(data))
        if not part:
            raise EOFError("Logical verification connection closed")
        data.extend(part)
    return bytes(data)


def logical_digest(image, executable, expected_tool_sha, expected_size, deadline, authorize, on_chunk=None):
    executable = Path(executable).resolve(strict=True)
    if sha(executable) != expected_tool_sha:
        raise ValueError("Logical verification tool checksum differs")
    authorize()
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    export = secrets.token_hex(24)
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    proc = subprocess.Popen([str(executable), "--bind=127.0.0.1", "--port=" + str(port),
        "--persistent", "--read-only", "--format=qcow2", "--export-name=" + export, str(image)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, creationflags=flags)
    try:
        sock = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Logical verification server failed")
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=2)
                break
            except OSError:
                time.sleep(0.05)
        if sock is None:
            raise TimeoutError("Logical verification server startup timed out")
        with sock:
            sock.settimeout(max(1, deadline - time.monotonic()))
            magic, options, flags = struct.unpack(">QQH", receive(sock, 18))
            if magic != 0x4e42444d41474943 or options != 0x49484156454f5054 or not flags & 1:
                raise ValueError("Invalid logical verification handshake")
            client_flags = 1 | (2 if flags & 2 else 0)
            sock.sendall(struct.pack(">I", client_flags))
            name = export.encode("ascii")
            sock.sendall(struct.pack(">QII", options, 1, len(name)) + name)
            size, flags = struct.unpack(">QH", receive(sock, 10))
            if not client_flags & 2:
                receive(sock, 124)
            if size != expected_size or not flags & 2:
                raise ValueError("Logical verification size or read-only status differs")
            digest = hashlib.sha256()
            for offset in range(0, size, 1024**2):
                if time.monotonic() >= deadline or proc.poll() is not None:
                    raise TimeoutError("Logical verification budget expired")
                authorize()
                length = min(1024**2, size - offset)
                sock.sendall(struct.pack(">IHHQQI", 0x25609513, 0, 0, offset, offset, length))
                magic, error, handle = struct.unpack(">IIQ", receive(sock, 16))
                if magic != 0x67446698 or error or handle != offset:
                    raise ValueError("Logical verification read failed")
                chunk = receive(sock, length)
                digest.update(chunk)
                if on_chunk is not None:
                    on_chunk(offset, chunk)
            sock.sendall(struct.pack(">IHHQQI", 0x25609513, 0, 2, 0, 0, 0))
            return digest.hexdigest()
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if proc.stderr:
            proc.stderr.close()
