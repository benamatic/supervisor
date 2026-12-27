"""Pinned, isolated runtime entry point for native archive verification."""
import hashlib
import json
from pathlib import Path
import sys
import time

from . import archive_reader, capacity, contracts as c
from .build import sha
from .locking import try_lock
from .manager import Manager
from .recovery import plain_file


def run(path, expected):
    path = Path(path).resolve(strict=True)
    plain_file(path)
    if sha(path) != c.sha(expected):
        raise ValueError("Archive verification request changed")
    spec = json.loads(path.read_text(encoding="utf-8"))
    root = Path(spec["manager_root"]).resolve(strict=True)
    lease_id = c.identifier(spec["lease"])
    folder = root / "recovery-data" / lease_id
    if spec.get("secondary") is True:
        folder = folder / "secondary"
    if path.parent != folder / "archive-verifications":
        raise ValueError("Archive verification request is outside the owned lease")
    image = folder / "repository.qcow2"
    journal = folder / "operation.json"
    manager = Manager(root, {}, readonly=True)
    lease = manager.lease(lease_id)
    def authorize():
        from .recovery import immutable_identity
        if spec.get("secondary") is True and immutable_identity(folder.parent / "repository.qcow2") != spec["parent_repository_identity"]:
            raise ValueError("Secondary archive parent changed")
        live = manager.lease(lease_id)
        if (path.with_suffix(".cancel").exists() or live["state"] != "ready" or live["cancelled"]
                or live["expires"] <= time.time() or live["config"] != lease["config"]
                or live["candidate"] != lease["candidate"] or live["expires"] != lease["expires"]
                or c.digest([live["config"], live["candidate"], live["expires"]]) != spec["lease_binding"]
                or sha(journal) != spec["journal_sha256"] or not capacity.exclusive(lease_id, root)):
            raise ValueError("Archive verification authority changed")
        lock = try_lock(root / "locks" / (lease_id + ".lock"))
        if lock is not None:
            lock.close()
            raise ValueError("Archive coordinator no longer owns the lease")
    authorize()
    key = archive_reader.load_key({spec["key_sha256"]: spec["key_path"]}, spec["key_sha256"])
    chunks = bytearray() if spec.get("index_chunks") is True else None
    result = archive_reader.verify(image, spec["tool"], spec["tool_sha256"], spec["repository_bytes"],
                                  spec["logical_bytes"], spec["logical_sha256"], key,
                                  time.monotonic() + spec["budget_seconds"], authorize, chunk_index=chunks)
    authorize()
    from .recovery import immutable_identity
    if chunks is not None:
        index = folder / "archive-chunks.bin"
        if index.exists():
            plain_file(index)
            if index.read_bytes() != chunks:
                raise ValueError("Authenticated archive chunk index changed")
        else:
            with index.open("xb") as stream:
                stream.write(chunks)
        result["chunk_index_sha256"] = sha(index)
    return dict(result, repository_identity=immutable_identity(image), key_sha256=spec["key_sha256"])


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2]), sort_keys=True))
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        sys.exit(1)
