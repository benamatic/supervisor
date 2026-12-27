"""Isolated host process for authenticated physical repository verification."""
import json
from pathlib import Path
import sys
import time

from . import archive_reader, capacity, contracts as c, store_verifier
from .build import sha
from .locking import try_lock
from .manager import Manager
from .recovery import immutable_identity, plain_file


def run(path, expected):
    path = Path(path).resolve(strict=True)
    plain_file(path)
    if sha(path) != c.sha(expected):
        raise ValueError("Repository verification request changed")
    spec = json.loads(path.read_text(encoding="utf-8"))
    root = Path(spec["manager_root"]).resolve(strict=True)
    lease_id = c.identifier(spec["lease"])
    folder = root / "recovery-data" / lease_id
    secondary = folder / "secondary"
    if path.parent != secondary / "store-verifications":
        raise ValueError("Repository verification request is outside the owned lease")
    parent, child = folder / "repository.qcow2", secondary / "repository.qcow2"
    journals = (folder / "operation.json", secondary / "operation.json")
    manager = Manager(root, {}, readonly=True)
    lease = manager.lease(lease_id)

    def authorize():
        live = manager.lease(lease_id)
        if (path.with_suffix(".cancel").exists() or live["state"] != "ready" or live["cancelled"]
                or live["expires"] <= time.time() or live["config"] != lease["config"]
                or live["candidate"] != lease["candidate"] or live["expires"] != lease["expires"]
                or c.digest([live["config"], live["candidate"], live["expires"]]) != spec["lease_binding"]
                or [sha(p) for p in journals] != spec["journal_sha256"]
                or [immutable_identity(p) for p in (parent, child)] != spec["repository_identity"]
                or not capacity.exclusive(lease_id, root)):
            raise ValueError("Repository verification authority changed")
        lock = try_lock(root / "locks" / (lease_id + ".lock"))
        if lock is not None:
            lock.close()
            raise ValueError("Repository coordinator no longer owns the lease")

    authorize()
    # Verify the complete pinned toolchain before importing its filesystem reader.
    from inventory import verify_inventory
    toolchain = spec["reader"]
    reader_root = verify_inventory(toolchain["root"], toolchain["manifest"], toolchain["manifest_sha256"])
    sys.path.insert(0, str(reader_root))
    key = archive_reader.load_key({spec["key_sha256"]: spec["key_path"]}, spec["key_sha256"])
    request = dict(spec, parent=str(parent), child=str(child))
    result = store_verifier.verify_images(request, key, time.monotonic() + spec["budget_seconds"], authorize)
    authorize()
    return dict(result, request_sha256=sha(path), repository_identity=spec["repository_identity"],
                journal_sha256=spec["journal_sha256"], key_sha256=spec["key_sha256"],
                lease_binding=spec["lease_binding"], layout=spec["layout"])


if __name__ == "__main__":
    try:
        print(json.dumps(run(sys.argv[1], sys.argv[2]), sort_keys=True))
    except Exception as exc:
        print(json.dumps({"error": type(exc).__name__}))
        sys.exit(1)
