"""Trusted host lifecycle for one reviewed, retained QEMU QA lease.

This journal is external to the target and contains lifecycle observations,
not product capture/restore assertions or native acceptance receipts.
"""
import json
import os
from pathlib import Path
import shutil
import stat
import subprocess
import time

import governance as gov
from . import contracts as c, qemu
from .build import sha


def directory(path):
    path.mkdir(exist_ok=True)
    if path.resolve(strict=True) != path or not path.is_dir():
        raise ValueError("Recovery resource directory is not owned")
    return path


def plain_file(path):
    if path.resolve(strict=True) != path:
        raise ValueError("Recovery resource is a linked path")
    info = path.stat()
    if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1:
        raise ValueError("Recovery resource must be a single-link regular file")
    return info


def identity(path):
    info = plain_file(path)
    return [info.st_dev, info.st_ino]


def immutable_identity(path):
    info = plain_file(path)
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns]


def launch_identity(state):
    return {key: state.get(key) for key in ("name", "disk", "qmp_port", "pid", "recovery")}


def image_info(image, path):
    return json.loads(subprocess.run([str(image), "info", "--output=json", str(path)],
                      capture_output=True, check=True, timeout=60, text=True,
                      creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0).stdout)


class RecoveryOperation:
    def __init__(self, manager_root, provider, lease, approved_plan, authorize):
        self.root = Path(manager_root).resolve(strict=True)
        self.provider, self.lease = provider, lease
        self.authorize = authorize
        self.config = json.loads(lease["config"])
        self.vm = self.config["vm"]
        self.contract = c.recovery_contract(self.config.get("recovery"))
        if c.sha(approved_plan) != self.contract["plan_sha256"]:
            raise ValueError("Recovery contract differs from the reviewed plan")
        if provider.backend != "qemu" or not self.vm.get("qemu") or lease["platform"] not in ("windows", "linux"):
            raise ValueError("Recovery requires an owned pinned desktop QEMU lease")
        candidate = c.candidate_identity(json.loads(lease["candidate"]))
        if self.config.get("candidate") != candidate:
            raise ValueError("Recovery candidate differs from the lease deployment")
        c.sha(self.config["artifact"]["sha256"])
        c.sha(self.vm["sha256"])
        self.binding = c.digest([lease["id"], lease["project"], lease["platform"], candidate,
                                 lease["memory"], lease["expires"], self.config])
        self.vm_directory = provider.directory(lease)
        self.target = self.vm_directory / "guest.qcow2"
        self.base = Path(self.vm["disk"]).resolve(strict=True)
        self.media = self.root / "recovery-media" / (self.contract["media_sha256"] + ".iso")
        self.workspace = self.root / "recovery-data" / c.identifier(lease["id"])
        self.repository = self.workspace / "repository.qcow2"
        self.journal = self.workspace / "operation.json"
        self.state_path = self.vm_directory / "vm.json"
        if (self.workspace.is_relative_to(self.vm_directory) or self.media.is_relative_to(self.vm_directory)
                or self.base in (self.target, self.media, self.repository)):
            raise ValueError("Recovery resources overlap the target")

    def state(self):
        plain_file(self.state_path)
        value = json.loads(self.state_path.read_text(encoding="utf-8"))
        if (value.get("name") != "sqa-" + self.lease["id"] or Path(value["disk"]).resolve() != self.target
                or not value.get("machine") or value["machine"].get("bootstrap") is not False
                or value.get("base_identity") != [str(self.base), *immutable_identity(self.base), self.vm["sha256"]]):
            raise ValueError("Recovery requires the original owned QA machine and overlay")
        return value

    def verify_media(self):
        plain_file(self.media)
        if sha(self.media) != self.contract["media_sha256"]:
            raise ValueError("Recovery medium checksum differs")

    def record(self, current, phase, detail=None):
        current["phase"] = phase
        current["history"].append({"phase": phase, "time": time.time(), "observation": detail})
        gov.atomic(self.journal, current)
        return current

    def load(self):
        plain_file(self.journal)
        current = json.loads(self.journal.read_text(encoding="utf-8"))
        if (current.get("binding") != self.binding or current.get("contract") != self.contract
                or current.get("target") != identity(self.target) or current.get("base") != immutable_identity(self.base)
                or current.get("machine") != self.state()["machine"]):
            raise ValueError("Recovery operation identity changed")
        if current.get("phase") == "preparing":
            raise ValueError("Interrupted recovery preparation requires resource reconciliation")
        self.verify_media()
        if current.get("repository") != identity(self.repository):
            raise ValueError("Recovery repository identity changed")
        return current

    def prepare(self):
        self.verify_media()
        state = self.state()
        directory(directory(self.root / "recovery-data") / self.workspace.name)
        if self.journal.exists():
            return self.load()
        if self.repository.exists():
            raise ValueError("Recovery repository exists without its operation journal")
        status = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-status")
        if status.get("running") is not True or qemu.exited(state.get("pid")):
            raise ValueError("Initial recovery lease must be observed running")
        if shutil.disk_usage(self.workspace).free < self.contract["repository_bytes"]:
            raise ValueError("Insufficient host space for approved recovery repository")
        current = {"version": 1, "binding": self.binding, "contract": self.contract,
                   "lease": self.lease["id"], "candidate": json.loads(self.lease["candidate"]),
                   "target": identity(self.target), "base": immutable_identity(self.base),
                   "machine": state["machine"], "launch": launch_identity(state), "history": [],
                   "product_verified": False}
        self.record(current, "preparing", status)
        _, image = qemu.tools(self.vm["qemu"])
        self.authorize()
        subprocess.run([str(image), "create", "-f", "qcow2", str(self.repository), str(self.contract["repository_bytes"])],
                       capture_output=True, check=True, timeout=60,
                       creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        current["repository"] = identity(self.repository)
        self.check_repository(image)
        return self.record(current, "prepared")

    def check_repository(self, image):
        info = image_info(image, self.repository)
        if (info.get("format") != "qcow2" or info.get("backing-filename") or info.get("full-backing-filename")
                or info.get("virtual-size") != self.contract["repository_bytes"]):
            raise ValueError("Recovery repository must be the approved standalone image")
        return info

    def check_offline_capacity(self):
        _, image = qemu.tools(self.vm["qemu"])
        target = image_info(image, self.target)
        repo = self.check_repository(image)
        # A thin target and repository can both grow to their full logical
        # sizes. Charge potential growth to the relevant host volume.
        required = {}
        for path, info in ((self.target, target), (self.repository, repo)):
            volume = path.stat().st_dev
            growth = max(0, info["virtual-size"] - info["actual-size"]) + max(8 * 1024**2, info["virtual-size"] // 128)
            free, charged = required.get(volume, (shutil.disk_usage(path.parent).free, 0))
            required[volume] = (free, charged + growth)
        if any(free < charged for free, charged in required.values()):
            raise ValueError("Insufficient host space for approved recovery attachments")

    def boot_description(self, mode):
        value = {"operation_id": self.contract["operation_id"], "mode": mode, "target_access": "read_only"}
        if mode == "recovery":
            value.update(repository=str(self.repository), media=str(self.media),
                         serial="sqa-" + c.digest([self.lease["id"], "repo"])[:12])
        return value

    def boot(self, current, mode):
        state = self.state()
        qemu.confirm_stopped(state)
        self.check_offline_capacity()
        description = self.boot_description(mode)
        self.record(current, mode + "_booting", description)
        qemu.launch(self.vm_directory, state, self.vm, self.lease["memory"], self.state_path,
                    self.lease["platform"], retained=True, recovery=description, authorize=self.authorize)
        return current

    def observe_running(self, current, mode):
        state = self.state()
        if state.get("recovery") != self.boot_description(mode) or qemu.exited(state.get("pid")):
            raise ValueError("Recovery boot identity or running process is unverified")
        blocks = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-block")
        found = {str(Path(item["inserted"]["file"]).resolve()): item["inserted"].get("ro") for item in blocks
                 if item.get("inserted", {}).get("file")}
        expected = {str(self.target): mode == "recovery"}
        if mode == "recovery":
            expected.update({str(self.repository): False, str(self.media): True})
        if found != expected:
            raise ValueError("Recovery boot attachments differ from approved devices")
        status = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-status")
        if status.get("running") is not True:
            raise ValueError("Recovery boot running state is unverified")
        current["launch"] = launch_identity(state)
        return self.record(current, mode + "_running", {"qmp": status, "attachments": found})

    def step(self, operation):
        expected = {"observe_system_stopped": ("prepared", "system_stopped"),
                    "boot_recovery": ("system_stopped", "recovery_booting"),
                    "observe_recovery": ("recovery_booting", "recovery_running"),
                    "observe_recovery_stopped": ("recovery_running", "recovery_stopped"),
                    "boot_system": ("recovery_stopped", "system_booting"),
                    "observe_system": ("system_booting", "system_running"),
                    "finish": ("system_running", "finished")}
        if not isinstance(operation, str) or operation not in expected:
            raise ValueError("Unsupported trusted recovery step")
        current = self.load()
        before, after = expected[operation]
        if current["phase"] == after:
            return current
        if current["phase"] != before:
            raise ValueError("Recovery step is out of order or requires reconciliation")
        if operation.startswith("boot_"):
            if current["launch"] != launch_identity(self.state()):
                raise ValueError("Recorded recovery launch identity changed")
            return self.boot(current, operation.removeprefix("boot_"))
        if operation.endswith("_stopped"):
            state = self.state()
            if current["launch"] != launch_identity(state):
                raise ValueError("Recorded recovery launch identity changed")
            qemu.confirm_stopped(state)
            return self.record(current, after, {"process_exit_verified": True})
        if operation == "finish":
            if current["launch"] != launch_identity(self.state()):
                raise ValueError("Recorded recovery launch identity changed")
            reconnected = self.provider.ready(self.lease)
            if reconnected.get("passed") is not True:
                raise ValueError("Authenticated original guest readiness is unavailable")
            return self.record(current, after, {"guest_ready": True, "product_verified": False})
        return self.observe_running(current, operation.removeprefix("observe_"))
