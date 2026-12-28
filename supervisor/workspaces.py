"""Operator workspace directory. Names are labels, never paths or approval identities."""
import os
from pathlib import Path
import re
import sys
import time
import uuid


def name(value):
    if not isinstance(value, str) or not 1 <= len(value.strip()) <= 80 or not value.isprintable():
        raise ValueError("Enter a project name of 1 to 80 printable characters.")
    return value.strip()


def register(anchor):
    from local_service import control, write, read
    anchor = Path(anchor).resolve(strict=True)
    path = control(anchor)/"workspace.json"
    record = {"anchor":str(anchor)}
    if read(path, {}) != record:
        write(path,record)


def _entry(folder):
    from local_service import read, control
    pointer = read(folder/"agency/current-intake.json", {})
    anchor = read(folder/"workspace.json", {}).get("anchor")
    if not anchor and pointer:
        # v0.4.2 service jobs retained the control anchor independently of product source.
        for job in (folder/"local-jobs").glob("*/state.json"):
            record = read(job, {})
            if record.get("source") and record.get("control") == str(folder):
                anchor = record["source"]
                break
    if not anchor and pointer:
        profile = folder/"agency/profile/project.json"
        anchor = read(profile,{}).get("source_root")
    if not anchor or not Path(anchor).is_absolute() or str(anchor).startswith(("//","\\\\")):
        return
    path = Path(anchor)
    if not path.is_dir() or control(path) != folder:
        return
    label = pointer.get("project_name")
    if not label and re.fullmatch("[a-f0-9]{32}",pointer.get("intake_id","")):
        profile = folder/"agency/intakes"/pointer["intake_id"]/"profile/project.json"
        legacy = read(profile, {})
        label = Path(legacy.get("source_root") or "").name
    if not label or label in ("source", "product"):
        label = path.name
    return path, name(label)


def entries(root):
    if root.parent.name != "projects":
        return
    for folder in root.parent.iterdir():
        if not re.fullmatch("[0-9a-f]{24}", folder.name) or folder.is_symlink():
            continue
        try:
            entry = _entry(folder)
            if entry:
                yield folder.name, *entry
        except (OSError, ValueError, KeyError, TypeError, AttributeError):
            continue


def catalog(root):
    from dashboard_data import text
    rows = [dict(id=key, name=text(label, 80), anchor=text(path.name, 100))
            for key,path,label in entries(root)]
    return dict(current=root.name, projects=sorted(rows,key=lambda p:p["name"].casefold()))


def switch(root, key):
    from local_service import control, request, detached, ENTRY, read, alive
    if key == "new":
        anchor = root.parent.parent/"workspaces"/("New project "+uuid.uuid4().hex[:8])
        anchor.mkdir(parents=True)
    elif key == "browse":
        from supervisor.infrastructure import browse
        value = browse("folder")["path"]
        if not value:
            return {}
        anchor = Path(value).resolve(strict=True)
        directory = control(anchor)
        if not any((directory/p).is_file() for p in ("agency/current-intake.json","profile-binding.json",
                                                      "agency/profile/project.json","workspace.json")):
            raise ValueError("Select the original Supervisor control folder, not the product folder.")
    else:
        anchor = next((p for i,p,_ in entries(root) if i == key), None)
        if not anchor:
            raise ValueError("Workspace unavailable. Refresh the project list.")
    directory = control(anchor)
    if directory == root:
        return {}
    endpoint = directory/"local-endpoint.json"
    proc = None
    if not alive(read(endpoint, {}).get("pid")):
        proc = detached([sys.executable,"-B",str(ENTRY),"serve","--workspace",str(anchor),
                         "--no-operator-link"],directory/"dashboard.log")
    for _ in range(80):
        if proc and proc.poll() is not None:
            break
        if not proc or read(endpoint, {}).get("pid") == proc.pid:
            try:
                result = request(anchor, "operator-link", {})
                if re.fullmatch(r"http://127\.0\.0\.1:\d{1,5}/#operator=[\w-]+",result.get("url","")):
                    return {"url":result["url"]}
                break
            except (OSError, ValueError):
                if not proc:
                    break
        time.sleep(.15)
    raise ValueError("Could not open this workspace. Check its service and try again.")
