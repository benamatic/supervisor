"""A local, explicitly operator-invoked deployment adapter for disposable demos."""
import json
from pathlib import Path
import uuid

import governance as gov
from project_runner import prepare_work, check_files
from inventory import verify_plain_tree


def load_pointer(root):
    path = root / "current.json"
    if not path.exists():
        return None
    pointer = json.loads(path.read_text(encoding="utf-8"))
    validate_release(root, pointer)
    journal = json.loads((root / "releases" / pointer["release"] / "deployment.json").read_text(encoding="utf-8"))
    if journal.get("status") not in ("verified", "committed") or journal.get("target") != pointer or not pointer.get("verification"):
        raise ValueError("Deployment pointer lacks matching verification provenance")
    return pointer


def validate_release(root, pointer):
    name = pointer["release"]
    if not isinstance(name, str) or len(name) != 32 or any(c not in "0123456789abcdef" for c in name):
        raise ValueError("Invalid demo release identity")
    release = root / "releases" / name
    if not release.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
        raise ValueError("Release escapes the deployment root")
    manifest = json.loads((release / "manifest.json").read_text(encoding="utf-8"))
    if gov.digest(manifest) != pointer["manifest_sha256"] or manifest["candidate"] != pointer["candidate"]:
        raise ValueError("Deployed manifest differs from the verified release")
    payload = release / "payload"
    check_files(payload, payload, manifest["files"])
    return payload


def deploy(root, source, identity, files, verify, *, post_activate=None):
    """Prepare, verify and atomically activate one immutable local release."""
    root = Path(root).resolve()
    source = Path(source).resolve(strict=True)
    if root.is_relative_to(source) or source.is_relative_to(root):
        raise ValueError("Deployment root and source must be separate")
    if root.exists():
        verify_plain_tree(root)
        marker = root / "demo-deployment.json"
        if not marker.is_file() or json.loads(marker.read_text(encoding="utf-8")) != {"version": 1}:
            raise ValueError("Use a new or supervisor-managed disposable deployment root")
    else:
        root.mkdir(parents=True)
        gov.atomic(root / "demo-deployment.json", {"version": 1})
    previous = load_pointer(root)
    release_id = uuid.uuid4().hex
    release = root / "releases" / release_id
    release.mkdir(parents=True)
    payload = release / "payload"
    prepare_work(source, payload, files)
    manifest = {"candidate": identity, "files": files}
    gov.atomic(release / "manifest.json", manifest)
    pointer = {"release": release_id, "candidate": identity, "manifest_sha256": gov.digest(manifest)}
    journal = release / "deployment.json"
    gov.atomic(journal, {"status": "verifying", "previous": previous, "target": pointer})
    try:
        evidence = verify(validate_release(root, pointer))
        if not evidence:
            raise ValueError("Deployment acceptance verification failed")
        validate_release(root, pointer)
        pointer["verification"] = evidence
        gov.atomic(journal, {"status": "verified", "previous": previous, "target": pointer})
        gov.atomic(root / "current.json", pointer)
        try:
            if load_pointer(root) != pointer:
                raise ValueError("Activated deployment pointer differs")
            if post_activate:
                post_activate(root, pointer)
        except BaseException:
            if previous:
                gov.atomic(root / "current.json", previous)
            else:
                (root / "current.json").unlink(missing_ok=True)
            raise
    except BaseException as exc:
        gov.atomic(journal, {"status": "rolled_back", "previous": previous, "target": pointer, "reason": str(exc)})
        raise
    gov.atomic(journal, {"status": "committed", "previous": previous, "target": pointer})
    return pointer
