"""Recoverable registration pointer changes. Caller holds the installation lock."""
import hashlib
import json
import os
from pathlib import Path
import uuid


def encoded(value):
    return (json.dumps(value, sort_keys=True, indent=2) + "\n").encode("utf-8")


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def replace(path, raw):
    path = Path(path)
    temp = path.with_name(path.name + "." + uuid.uuid4().hex + ".tmp")
    try:
        with temp.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temp, path)
    finally:
        temp.unlink(missing_ok=True)


def finish(root, journal, record, outcome):
    history = root / "image-activation-history"
    history.mkdir(exist_ok=True)
    record["outcome"] = outcome
    replace(history / (record["id"] + ".json"), encoded(record))
    journal.unlink()


def recover(root):
    """Roll back an interrupted pointer change only when its identity is known."""
    root = Path(root)
    journal = root / "image-activation-pending.json"
    if not journal.exists():
        return
    record = json.loads(journal.read_text(encoding="utf-8"))
    path = root / "capabilities.json"
    current = digest(path.read_bytes())
    if current == record["after_sha256"]:
        original = record["before_utf8"].encode("utf-8")
        if digest(original) != record["before_sha256"]:
            raise ValueError("Image activation journal integrity failed")
        replace(path, original)
    elif current != record["before_sha256"]:
        raise ValueError("Image registration changed outside the interrupted activation")
    finish(root, journal, record, "interrupted_rolled_back")


def activate(root, registry, verify):
    """Activate an already independently checked registration, restoring on failure."""
    root = Path(root)
    recover(root)
    path = root / "capabilities.json"
    before = path.read_bytes()
    after = encoded(registry)
    journal = root / "image-activation-pending.json"
    record = {"id": uuid.uuid4().hex, "before_sha256": digest(before),
              "after_sha256": digest(after), "before_utf8": before.decode("utf-8")}
    replace(journal, encoded(record))
    try:
        replace(path, after)
        verify()
    except BaseException:
        recover(root)
        raise
    finish(root, journal, record, "verified")
