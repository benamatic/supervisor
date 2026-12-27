"""Independent read-only verification of the portable snapshot repository format."""
import hashlib
import io
import json
import sqlite3
import stat
import zlib

from . import archive_reader, contracts as c

# Two retained 64 GiB manifests can each contain 1,048,576 references.
MAX_CATALOG = 512 * 1024**2
MAX_CHECKPOINT = 160 * 1024**2
READ_BLOCK = 1024**2
MAX_WINDOW_READ = 16 * READ_BLOCK
MAX_OBJECT = archive_reader.CHUNK + 29


class Window(io.RawIOBase):
    """Bounded seekable view over a read-only NBD export."""
    def __init__(self, reader, offset, length):
        if offset < 0 or length < 4096 or offset + length > reader.size or offset % 512 or length % 512:
            raise ValueError("Invalid repository filesystem window")
        self.reader, self.offset, self.length, self.position = reader, offset, length, 0

    def readable(self): return True
    def seekable(self): return True
    def tell(self): return self.position

    def seek(self, offset, whence=0):
        position = offset + (self.position if whence == 1 else self.length if whence == 2 else 0)
        if whence not in (0, 1, 2) or not 0 <= position <= self.length:
            raise ValueError("Repository filesystem seek exceeds its window")
        self.position = position
        return position

    def read(self, size=-1):
        size = self.length - self.position if size < 0 else min(size, self.length - self.position)
        if size > MAX_WINDOW_READ:
            raise ValueError("Repository filesystem read exceeds limit")
        data = self.reader.read_at(self.offset + self.position, size)
        self.position += size
        return data


def read_node(node, limit):
    if node.filetype != stat.S_IFREG or not 0 < node.size <= limit:
        raise ValueError("Invalid repository file")
    with node.open() as stream:
        output = io.BytesIO()
        remaining = node.size
        while remaining:
            part = stream.read(min(READ_BLOCK, remaining))
            if not part or len(part) > remaining:
                raise ValueError("Truncated repository file")
            output.write(part)
            remaining -= len(part)
        if stream.read(1):
            raise ValueError("Repository file size changed")
        data = output.getvalue()
    if len(data) != node.size:
        raise ValueError("Truncated repository file")
    return data


def open_body(blob, key, aad):
    from cryptography.hazmat.primitives.ciphers.aead import AESGCM
    from cryptography.exceptions import InvalidTag
    if len(blob) < 28:
        raise ValueError("Truncated encrypted repository data")
    try:
        return AESGCM(key).decrypt(blob[:12], blob[12:], aad)
    except InvalidTag:
        raise ValueError("Repository authentication failed") from None


def catalog(fs, path, key, jobs):
    node = fs.get(path + "/catalog.sqlite")
    for suffix in ("-wal", "-journal"):
        try:
            extra = fs.get(path + "/catalog.sqlite" + suffix)
        except FileNotFoundError:
            continue
        if extra.size:
            raise ValueError("Repository catalog was not checkpointed")
    raw = read_node(node, MAX_CATALOG)
    if len(raw) < 100 or raw[:16] != b"SQLite format 3\0" or raw[18:20] not in (b"\x01\x01", b"\x02\x02"):
        raise ValueError("Invalid repository SQLite header")
    # SQLite cannot deserialize a WAL-mode header into an in-memory database.
    # The sidecars were checked above, so read the checkpointed copy in rollback mode.
    raw = bytearray(raw)
    raw[18:20] = b"\x01\x01"
    db = sqlite3.connect(":memory:")
    try:
        db.deserialize(raw)
        db.execute("PRAGMA trusted_schema=OFF")
        db.execute("PRAGMA query_only=ON")
        for name in ("settings", "checkpoints", "jobs"):
            row = db.execute("SELECT type,sql FROM sqlite_master WHERE name=?", (name,)).fetchone()
            if not row or row[0] != "table" or not row[1].upper().startswith("CREATE TABLE "):
                raise ValueError("Unexpected repository catalog schema")
        marker = db.execute("SELECT value FROM settings WHERE id=1 AND length(value)<=128").fetchone()
        if not marker or open_body(marker[0], key, b"repository-key") != b"snapshot-v1":
            raise ValueError("Repository key marker differs")
        result = []
        for job in jobs:
            rows = db.execute("SELECT checkpoint FROM jobs WHERE id=?", (job,)).fetchall()
            if len(rows) != 1 or not isinstance(rows[0][0], str):
                raise ValueError("Repository capture job is absent or ambiguous")
            ident = rows[0][0]
            c.identifier(ident)
            rows = db.execute("SELECT payload FROM checkpoints WHERE id=? AND length(payload)<=?",
                              (ident, MAX_CHECKPOINT + 28)).fetchall()
            if len(rows) != 1:
                raise ValueError("Repository checkpoint is absent or ambiguous")
            manifest = json.loads(open_body(rows[0][0], key, b"manifest:" + ident.encode()),
                                  object_pairs_hook=archive_reader.unique_object)
            if manifest.get("version") != 1 or manifest.get("id") != ident or manifest.get("state") != "complete" or manifest.get("job") != job:
                raise ValueError("Repository checkpoint identity differs")
            result.append(manifest)
        return result
    finally:
        db.close()


def objects(fs, path):
    directory = fs.get(path + "/objects")
    if directory.filetype != stat.S_IFDIR:
        raise ValueError("Invalid repository object directory")
    result = {}
    for item in directory.iterdir():
        name = item.filename
        if name in (".", ".."):
            continue
        if (len(name) != 64 or any(ch not in "0123456789abcdef" for ch in name)
                or name in result or item.filetype != stat.S_IFREG):
            raise ValueError("Invalid repository object")
        result[name] = item
    return result


def verify_manifest(manifest, files, key, index, expected, cache=None):
    if (manifest.get("chunk_size") != archive_reader.CHUNK or manifest.get("size") != expected["logical_bytes"]
            or manifest.get("sha256") != expected["logical_sha256"]
            or not isinstance(manifest.get("ranges"), list)
            or len(manifest["ranges"]) * archive_reader.CHUNK != manifest["size"]
            or len(index) != len(manifest["ranges"]) * 32):
        raise ValueError("Repository manifest geometry differs from the authenticated export")
    cache = {} if cache is None else cache
    referenced = {}
    zero_hash = hashlib.sha256(bytes(archive_reader.CHUNK)).hexdigest()
    for i, ref in enumerate(manifest["ranges"]):
        h = c.sha(ref["hash"])
        size = ref["size"]
        if (ref.get("offset") != i * archive_reader.CHUNK or size != archive_reader.CHUNK
                or bytes.fromhex(h) != index[i*32:(i+1)*32]):
            raise ValueError("Repository reference differs from the authenticated export")
        if ref.get("zero") is True:
            if zero_hash != h:
                raise ValueError("Invalid zero object")
            continue
        if h in cache:
            referenced[h] = cache[h]
            continue
        if h not in files:
            raise ValueError("Referenced repository object is missing")
        blob = read_node(files[h], MAX_OBJECT)
        body = open_body(blob, key, h.encode())
        if body[:1] == b"C":
            decoder = zlib.decompressobj()
            data = decoder.decompress(body[1:], size + 1)
            if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                raise ValueError("Invalid compressed repository object")
        elif body[:1] == b"R":
            data = body[1:]
        else:
            raise ValueError("Invalid repository object encoding")
        if len(data) != size or hashlib.sha256(data).hexdigest() != h:
            raise ValueError("Repository object digest differs")
        cache[h] = {"bytes": len(blob), "cipher_sha256": hashlib.sha256(blob).hexdigest(),
                    "runs": files[h].dataruns(), "inode": files[h].inum}
        referenced[h] = cache[h]
    return referenced


def verify_filesystems(fs_a, fs_b, layout, key, indexes, expected):
    """Authenticate actual catalog rows and object files on both retained volumes."""
    path = layout["path"]
    jobs = [layout["parent_job"], layout["child_job"]]
    a = catalog(fs_a, path, key, jobs[:1])[0]
    parent, child = catalog(fs_b, path, key, jobs)
    if (parent != a or child.get("parent") != a["id"] or
            (child.get("machine"), child.get("disk")) != (a.get("machine"), a.get("disk"))):
        raise ValueError("Repository A/B lineage differs")
    fa, fb = objects(fs_a, path), objects(fs_b, path)
    ca = verify_manifest(a, fa, key, indexes[0], expected[0])
    child_cache = {}
    cp = verify_manifest(parent, fb, key, indexes[0], expected[0], child_cache)
    cb = verify_manifest(child, fb, key, indexes[1], expected[1], child_cache)
    if set(fa) != set(ca) or set(fb) != set(cp) | set(cb):
        raise ValueError("Repository contains unreferenced objects")
    shared = set(ca) & set(cb)
    if not shared or any(ca[h] != cp.get(h) or ca[h] != cb[h] for h in shared):
        raise ValueError("Retained objects were replaced instead of reused")
    fresh = set(cb) - set(ca)
    stored = sum(cb[h]["bytes"] for h in fresh)
    if not fresh or not stored or child.get("new_objects") != len(fresh) or child.get("stored_bytes") != stored:
        raise ValueError("Repository new-object accounting differs from actual stored bytes")
    old = set(indexes[0][i:i+32] for i in range(0, len(indexes[0]), 32))
    reused = sum(indexes[1][i:i+32] in old for i in range(0, len(indexes[1]), 32))
    new = len(indexes[1]) // 32 - reused
    if not reused or not new:
        raise ValueError("A/B exports lack distinct reused and new chunks")
    return {"parent_checkpoint": a["id"], "child_checkpoint": child["id"],
            "reused_chunks": reused, "new_chunks": new, "reused_objects": len(shared),
            "new_objects": len(fresh), "new_stored_bytes": stored}


def verify_images(spec, key, deadline, authorize):
    from dissect.extfs import ExtFS
    with archive_reader.open_repository(spec["parent"], spec["tool"], spec["tool_sha256"], spec["size"], deadline, authorize) as a:
        with archive_reader.open_repository(spec["child"], spec["tool"], spec["tool_sha256"], spec["size"], deadline, authorize) as b:
            layout = spec["layout"]
            fa = ExtFS(Window(a, layout["offset"], layout["length"]))
            fb = ExtFS(Window(b, layout["offset"], layout["length"]))
            # ext4 must be cleanly unmounted and must not require journal replay.
            if any(fs.sb.s_magic != 0xef53 or not fs.sb.s_state & 1 or fs.sb.s_feature_incompat & 4 for fs in (fa, fb)):
                raise ValueError("Repository filesystem needs journal recovery")
            indexes = []
            for item in spec["indexes"]:
                from .recovery import plain_file
                from .build import sha
                from pathlib import Path
                path = Path(item["path"])
                plain_file(path)
                if sha(path) != item["sha256"] or path.stat().st_size != item["logical_bytes"] // archive_reader.CHUNK * 32:
                    raise ValueError("Authenticated chunk index changed")
                indexes.append(path.read_bytes())
            return verify_filesystems(fa, fb, layout, key, indexes, spec["expected"])
