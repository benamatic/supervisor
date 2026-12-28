"""Host-owned storage observation from a paused disposable QEMU overlay."""
from pathlib import Path
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
import zipfile

from . import qemu, contracts
from .vm import verify_template

WHEELS = {
    "defusedxml-0.7.1-py2.py3-none-any.whl": "a352e7e428770286cc899e2542b6cdaedb2b4953ff269a210103ec58f6198a61",
    "dissect_cstruct-4.7-py3-none-any.whl": "0427621ce67baa3106df2dc63a320d0a7f5c2da88ba3faf2ef5886a1a6b458fd",
    "dissect_hypervisor-3.21-py3-none-any.whl": "fd845a3e7bc20efca575d4cfbb49a21ca53e8d89efb8afeec180de8a6b62fd2f",
    "dissect_ntfs-3.16-py3-none-any.whl": "35625b3adae0ce6b0db16bbbd04179b92537816fa7e7135bb7d4ddd2fc530243",
    "dissect_util-3.24-cp310-abi3-win_amd64.whl": "5bc368d495afeb867b8bf5711f752bd023ae22334b474b375f5ac9a326fea89c",
    "dissect_volume-3.18-py3-none-any.whl": "f8f321adccacbd948c503cf14a14d4a6626d1b86ddcbe55c532b59caad833d79",
}


def dependency_stage(destination):
    from .build import relative
    selected = os.environ.get("SUPERVISOR_QA_STORAGE_WHEELHOUSE")
    if not selected:
        raise ValueError("Read-only disk observer dependencies unavailable")
    folder=Path(selected).resolve(strict=True)
    seen=set()
    for name,digest in WHEELS.items():
        path=folder/name
        if hashlib.sha256(path.read_bytes()).hexdigest()!=digest:
            raise ValueError("Disk reader wheel hash differs")
        with zipfile.ZipFile(path) as wheel:
            for entry in wheel.infolist():
                if entry.is_dir():
                    continue
                filename=relative(entry.filename)
                if filename.split("/")[0].endswith(".data"):
                    continue
                if filename.casefold() in seen:
                    raise ValueError("Duplicate disk dependency path")
                seen.add(filename.casefold())
                target=destination/filename
                target.parent.mkdir(parents=True,exist_ok=True)
                target.write_bytes(wheel.read(entry))


def observe(state, lease, scope, path, *, table=None, columns=None, guard=lambda:None):
    """Read durable disk bytes only, with the guest paused during capture."""
    vm=json.loads(lease["config"])["vm"]
    base=verify_template(vm)
    disk=Path(state["disk"]).resolve(strict=True)
    if disk.name!="guest.qcow2" or disk.parent.name!=lease["id"] or state["name"]!="sqa-"+lease["id"]:
        raise ValueError("Storage observation lease mismatch")
    chain=[str(disk),str(base)]
    for item in vm.get("backing_chain",[]):
        name=str(Path(item["path"]).resolve(strict=True))
        if name not in chain:
            chain.append(name)
    request={"chain":chain,"scope":scope,"path":path,"table":table,"columns":columns or []}
    worker=Path(__file__).resolve().parents[2]/"tools/qa_disk_reader.py"
    guard()
    with tempfile.TemporaryDirectory(prefix="sqa-storage-") as temporary:
        dependencies=Path(temporary)/"dependencies"
        dependency_stage(dependencies)
        def command(op):
            return qemu.qmp(state["qmp_port"],state["name"],disk,query=op)
        if command("query-status")["status"]!="running":
            raise ValueError("Owned guest not running before observation")
        command("stop")
        try:
            if command("query-status")["status"]!="paused":
                raise ValueError("Owned guest did not pause")
            python=os.environ.get("SUPERVISOR_QA_STORAGE_PYTHON",sys.executable)
            result=subprocess.run([python,"-I","-S","-B",str(worker),str(dependencies)],
                input=json.dumps(request),capture_output=True,text=True,timeout=25)
            measured=json.loads(result.stdout)
            if result.returncode or "error" in measured:
                raise ValueError("Disk observer unavailable: "+measured.get("error","worker failed"))
        finally:
            command("cont")
    guard()
    return {"backend":"host_disk","lease":lease["id"],"candidate":lease["candidate"],
            "scope":scope,"path":path,"table":table,"columns":columns or [],
            "observed":measured,"measured_at_ns":time.time_ns(),
            "tool_sha256":hashlib.sha256(worker.read_bytes()).hexdigest(),
            "dependencies_sha256":contracts.digest(WHEELS)}
