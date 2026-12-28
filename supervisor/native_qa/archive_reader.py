"""Independent decoder for the versioned native snapshot archive."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import time
import zlib

from . import contracts as c
from .build import sha
from .logical import receive

MAGIC = b"SQA-SNAPSHOT-1\0\0"
CHUNK = 65536
MAX_MANIFEST = 128 * 1024 * 1024
MAX_CHUNKS = 1048576  # 64 GiB at the fixed 64 KiB archive chunk size


def unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("Duplicate archive manifest field")
        result[key] = value
    return result


class RepositoryReader:
    def __init__(self, sock, size, deadline, authorize):
        self.sock, self.size = sock, size
        self.deadline, self.authorize = deadline, authorize

        self.cache_start, self.cache = -1, b""

    def read_at(self, offset, length):
        if offset < 0 or length < 0 or offset + length > self.size:
            raise ValueError("Archive read exceeds the repository")
        result = bytearray()
        while length:
            start = offset // (1024**2) * (1024**2)
            if start != self.cache_start:
                if time.monotonic() >= self.deadline:
                    raise TimeoutError("Archive verification budget expired")
                self.authorize()
                size = min(1024**2, self.size - start)
                self.sock.sendall(struct.pack(">IHHQQI", 0x25609513, 0, 0, start, start, size))
                magic, error, handle = struct.unpack(">IIQ", receive(self.sock, 16))
                if magic != 0x67446698 or error or handle != start:
                    raise ValueError("Archive repository read failed")
                self.cache_start, self.cache = start, receive(self.sock, size)
            pos = offset - start
            count = min(length, len(self.cache) - pos)
            result.extend(self.cache[pos:pos+count])
            offset += count
            length -= count
        return bytes(result)


@contextmanager
def open_repository(image, executable, tool_sha, expected_size, deadline, authorize):
    from .recovery import immutable_identity
    image, executable = Path(image).resolve(strict=True), Path(executable).resolve(strict=True)
    before = immutable_identity(image)
    if sha(executable) != c.sha(tool_sha) or expected_size % 512:
        raise ValueError("Archive reader tool or size differs")
    authorize()
    with socket.socket() as reservation:
        reservation.bind(("127.0.0.1", 0))
        port = reservation.getsockname()[1]
    export = secrets.token_hex(24)
    from .bounded_nbd import bind_child_lifetime, parent_death_signal
    import sys
    proc = subprocess.Popen([str(executable), "--bind=127.0.0.1", "--port=" + str(port),
        "--persistent", "--read-only", "--format=qcow2", "--export-name=" + export, str(image)],
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        **({"preexec_fn": parent_death_signal} if sys.platform == "linux" else {}))
    close_job = None
    try:
        try:
            close_job = bind_child_lifetime(proc)
        except BaseException:
            proc.terminate()
            proc.wait(timeout=10)
            raise
        sock = None
        while time.monotonic() < deadline:
            if proc.poll() is not None:
                raise RuntimeError("Archive repository server failed")
            try:
                sock = socket.create_connection(("127.0.0.1", port), timeout=2)
                break
            except OSError:
                time.sleep(0.05)
        if sock is None:
            raise TimeoutError("Archive repository server startup timed out")
        with sock:
            sock.settimeout(max(1, deadline - time.monotonic()))
            magic, options, flags = struct.unpack(">QQH", receive(sock, 18))
            if magic != 0x4e42444d41474943 or options != 0x49484156454f5054 or not flags & 1:
                raise ValueError("Invalid archive repository handshake")
            client_flags = 1 | (2 if flags & 2 else 0)
            sock.sendall(struct.pack(">I", client_flags))
            name = export.encode("ascii")
            sock.sendall(struct.pack(">QII", options, 1, len(name)) + name)
            size, flags = struct.unpack(">QH", receive(sock, 10))
            if not client_flags & 2:
                receive(sock, 124)
            if size != expected_size or not flags & 2:
                raise ValueError("Archive repository size or access differs")
            yield RepositoryReader(sock, size, deadline, authorize)
            sock.sendall(struct.pack(">IHHQQI", 0x25609513, 0, 2, 0, 0, 0))
        if immutable_identity(image) != before:
            raise ValueError("Archive repository changed while being verified")
    finally:
        proc.terminate()
        try:
            proc.wait(timeout=10)
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.wait()
        if close_job:
            close_job()
        if proc.stderr:
            proc.stderr.close()


def cipher_for(master_key, salt):
    """Use the pinned vetted implementation for HKDF and AES-256-GCM."""
    import cryptography
    if cryptography.__version__ != "51.0.1" or len(master_key) != 32 or len(salt) != 32:
        raise ValueError("Native archive crypto runtime or key differs")
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.hkdf import HKDF
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    key = HKDF(algorithm=hashes.SHA256(), length=32, salt=salt,
               info=b"SQA-SNAPSHOT-1").derive(master_key)
    return AESGCM(key)


def key_path(keys, expected):
    from .recovery import plain_file
    from .key_media import private_permissions
    c.sha(expected)
    path = Path(keys[expected])
    if not path.is_absolute():
        raise ValueError("Archive key path must be absolute")
    plain_file(path)
    private_permissions(path)
    if path.stat().st_size != 32 or sha(path) != expected:
        raise ValueError("External archive key identity differs")
    return path


def load_key(keys, expected):
    return key_path(keys, expected).read_bytes()


def _check_manifest(manifest, expected_bytes, expected_sha):
    if (
        not isinstance(manifest, dict)
        or set(manifest) != {"version", "logical_bytes", "logical_sha256", "chunk_bytes", "chunks"}
        or manifest["version"] != 1
        or manifest["logical_bytes"] != expected_bytes
        or manifest["logical_sha256"] != expected_sha
        or manifest["chunk_bytes"] != CHUNK
        or not isinstance(manifest["chunks"], list)
        or len(manifest["chunks"]) != expected_bytes // CHUNK
    ):
        raise ValueError("Archive manifest does not describe the sealed source")


def decode(reader, expected_bytes, expected_sha, master_key, *, chunk_index=None):
    """Authenticate and hash every decoded chunk and the complete disk."""
    from cryptography.exceptions import InvalidTag
    c.sha(expected_sha)
    if expected_bytes <= 0 or expected_bytes % CHUNK or expected_bytes // CHUNK > MAX_CHUNKS:
        raise ValueError("Unsupported archive logical size")
    header = reader.read_at(0, 56)
    magic, manifest_size, reserved, salt = struct.unpack(">16sII32s", header)
    if magic != MAGIC or reserved or not 16 < manifest_size <= MAX_MANIFEST:
        raise ValueError("Unsupported native archive format")
    cipher = cipher_for(master_key, salt)
    encrypted = reader.read_at(56, manifest_size)
    try:
        raw = cipher.decrypt(bytes(12), encrypted, MAGIC + salt)
    except InvalidTag:
        raise ValueError("Archive manifest authentication failed") from None
    manifest = json.loads(raw.decode("utf-8"), object_pairs_hook=unique_object)
    _check_manifest(manifest, expected_bytes, expected_sha)
    offset = 56 + manifest_size
    logical = hashlib.sha256()
    for index, entry in enumerate(manifest["chunks"]):
        if not isinstance(entry, dict) or set(entry) != {"compressed_bytes", "sha256"}:
            raise ValueError("Invalid archive chunk")
        length = entry["compressed_bytes"]
        if type(length) is not int or not 16 < length <= CHUNK + 1040:
            raise ValueError("Invalid compressed archive chunk size")
        c.sha(entry["sha256"])
        encrypted_chunk = reader.read_at(offset, length)
        offset += length
        aad = MAGIC + salt + index.to_bytes(8, "big") + bytes.fromhex(entry["sha256"])
        try:
            compressed = cipher.decrypt((index + 1).to_bytes(12, "big"), encrypted_chunk, aad)
        except InvalidTag:
            raise ValueError("Archive chunk authentication failed") from None
        decoder = zlib.decompressobj()
        chunk = decoder.decompress(compressed, CHUNK + 1)
        if (len(chunk) != CHUNK or not decoder.eof or decoder.unused_data or decoder.unconsumed_tail
                or hashlib.sha256(chunk).hexdigest() != entry["sha256"]):
            raise ValueError("Archive chunk failed independent decoding")
        logical.update(chunk)
        if chunk_index is not None:
            chunk_index.extend(bytes.fromhex(entry["sha256"]))
    if logical.hexdigest() != expected_sha:
        raise ValueError("Decoded archive differs from the sealed source")
    return {"format": "SQA-SNAPSHOT-1", "logical_bytes": expected_bytes,
            "logical_sha256": logical.hexdigest(), "snapshot_sha256": hashlib.sha256(encrypted).hexdigest(),
            "archive_bytes": offset}


def verify(image, tool, tool_sha, repository_bytes, logical_bytes, logical_sha, master_key, deadline, authorize, *, chunk_index=None):
    with open_repository(image, tool, tool_sha, repository_bytes, deadline, authorize) as reader:
        return decode(reader, logical_bytes, logical_sha, master_key, chunk_index=chunk_index)
