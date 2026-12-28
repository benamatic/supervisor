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
    def __init__(self, manager_root, provider, lease, approval_sha256, authorize, *, restore=False, restore_contract=None, secondary=False):
        self.root = Path(manager_root).resolve(strict=True)
        self.provider, self.lease = provider, lease
        self.authorize = authorize
        self.config = json.loads(lease["config"])
        self.vm = self.config["vm"]
        self.approval_sha256 = c.sha(approval_sha256)
        self.restore = restore
        self.secondary = secondary
        capture_config = c.recovery_contract(self.config.get("recovery"))
        if secondary and (capture_config["version"] != 3 or not capture_config.get("secondary_operation_id")):
            raise ValueError("Secondary recovery requires an approved capture identity")
        if restore:
            approval_path = self.root / "recovery-approvals" / (c.identifier(lease["id"]) + ("-restore-b.json" if secondary else "-restore.json"))
            if restore_contract is None:
                plain_file(approval_path)
                if sha(approval_path) != self.approval_sha256:
                    raise ValueError("Reviewed restore approval checksum differs")
                restore_contract = json.loads(approval_path.read_text(encoding="utf-8"))["contract"]
            self.contract = c.recovery_contract(restore_contract)
            if self.contract["version"] != 2:
                raise ValueError("Restore requires an explicit version 2 contract")
        else:
            self.contract = capture_config
            if secondary:
                self.contract = dict(capture_config, operation_id=capture_config["secondary_operation_id"])
                del self.contract["secondary_operation_id"]
        if provider.backend != "qemu" or not self.vm.get("qemu") or lease["platform"] not in ("windows", "linux"):
            raise ValueError("Recovery requires an owned pinned desktop QEMU lease")
        candidate = c.candidate_identity(json.loads(lease["candidate"]))
        if self.config.get("candidate") != candidate:
            raise ValueError("Recovery candidate differs from the lease deployment")
        c.sha(self.config["artifact"]["sha256"])
        c.sha(self.vm["sha256"])
        self.binding = c.digest([lease["id"], lease["project"], lease["platform"], candidate,
                                 lease["memory"], lease["expires"], self.config, self.approval_sha256]
                                + ([self.contract] if restore else []) + (["secondary"] if secondary else []))
        self.vm_directory = provider.directory(lease)
        self.target = self.vm_directory / "guest.qcow2"
        self.base = Path(self.vm["disk"]).resolve(strict=True)
        self.media = self.root / "recovery-media" / (self.contract["media_sha256"] + ".iso")
        self.workspace = self.root / "recovery-data" / c.identifier(lease["id"])
        if secondary:
            self.workspace = self.workspace / "secondary"
        self.approval = self.root / "recovery-approvals" / (lease["id"] + (("-restore-b.json" if secondary else "-restore.json") if restore else ("-capture-b.json" if secondary else ".json")))
        self.capture_proof = self.root / "recovery-approvals" / (lease["id"] + ("-capture-proof-b.json" if secondary else "-capture.json"))
        self.capture_journal = self.workspace / "operation.json"
        self.source_index = self.workspace / "source-index.bin"
        self.bounded_plan = self.workspace / "restore-plan.json"
        self.plan = self.root / "recovery-approvals" / "plans" / (self.contract["plan_sha256"] + ".json")
        self.repository = self.workspace / "repository.qcow2"
        self.journal = self.workspace / ("restore-operation.json" if restore else "operation.json")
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
        from .media import inspect_iso
        inspect_iso(self.media)

    def verify_approval(self):
        # The trusted caller stages the actual previously approved plan and
        # its operation-specific approval under fixed coordinator-owned paths.
        plain_file(self.plan)
        if sha(self.plan) != self.contract["plan_sha256"]:
            raise ValueError("Reviewed recovery plan bytes differ")
        plan = json.loads(self.plan.read_text(encoding="utf-8-sig"))
        if not isinstance(plan, dict) or not {"brief", "requirements", "tasks", "checks"} <= set(plan):
            raise ValueError("Recovery approval requires the actual approved project plan")
        plain_file(self.approval)
        if sha(self.approval) != self.approval_sha256:
            raise ValueError("Reviewed recovery operation approval checksum differs")
        expected = self.approval_record()
        if json.loads(self.approval.read_text(encoding="utf-8-sig")) != expected:
            raise ValueError("Reviewed recovery approval differs from the exact lease and resources")

    def approval_record(self):
        record = {"version": 1, "lease": self.lease["id"], "project": self.lease["project"],
                    "platform": self.lease["platform"], "candidate": json.loads(self.lease["candidate"]),
                    "artifact_sha256": self.config["artifact"]["sha256"], "template_sha256": self.vm["sha256"],
                    "expires": self.lease["expires"], "contract": self.contract,
                    "plan": str(self.plan), "machine_sha256": c.digest(self.state()["machine"]),
                    "target": {"path": str(self.target), "identity": identity(self.target)},
                    "media": {"path": str(self.media), "sha256": self.contract["media_sha256"]},
                    "repository": {"path": str(self.repository), "virtual_bytes": self.contract["repository_bytes"]}}
        if self.contract["version"] in (2, 3):
            key = Path(self.contract["archive_key_path"])
            plain_file(key)
            if (key.is_relative_to(self.vm_directory) or key.is_relative_to(self.workspace)
                    or key.stat().st_size != 32 or sha(key) != self.contract["archive_key_sha256"]):
                raise ValueError("External recovery key identity differs")
        if self.secondary:
            parent = self.workspace.parent / "repository.qcow2"
            proof = self.root / "recovery-approvals" / (self.lease["id"] + "-capture.json")
            plain_file(proof)
            record["parent_repository"] = {"path": str(parent), "identity": immutable_identity(parent),
                                           "capture_proof_sha256": sha(proof)}
        if self.restore:
            record.update(capture_proof_sha256=sha(self.capture_proof),
                          capture_journal_sha256=sha(self.capture_journal),
                          repository_identity=immutable_identity(self.repository))
        return record

    def verify_capture_provenance(self):
        """Bind restore to the captured archive and original stopped-source seal."""
        plain_file(self.capture_proof)
        plain_file(self.capture_journal)
        plain_file(self.source_index)
        proof = json.loads(self.capture_proof.read_text(encoding="utf-8"))
        captured = json.loads(self.capture_journal.read_text(encoding="utf-8"))
        seal = captured["capture_seal"]
        data = seal["data"]

        def capture_identity_mismatch(captured, seal, data):
            return (
                captured["phase"] != "finished"
                or captured["lease"] != self.lease["id"]
                or captured["candidate"] != json.loads(self.lease["candidate"])
                or captured["target"] != identity(self.target)
                or captured["repository"] != identity(self.repository)
                or seal["sha256"] != c.digest(data)
                or data["binding"] != captured["binding"]
            )

        def capture_contract_mismatch(data, captured):
            return (
                data["lease"] != self.lease["id"]
                or data["candidate"] != captured["candidate"]
                or data["machine_sha256"] != c.digest(captured["machine"])
                or data["plan_sha256"] != self.contract["plan_sha256"]
                or data["media_sha256"] != self.contract["media_sha256"]
                or data["logical_sha256"] != self.contract["target_logical_sha256"]
                or data["logical_bytes"] != self.contract["target_logical_bytes"]
            )

        if (capture_identity_mismatch(captured, seal, data)
                or capture_contract_mismatch(data, captured)
                or proof["journal_sha256"] != sha(self.capture_journal)
                or proof["snapshot_sha256"] != self.contract["snapshot_sha256"]
                or proof["repository_identity"] != immutable_identity(self.repository)
                or proof["lease"] != self.lease["id"]
                or data.get("index_sha256") != sha(self.source_index)
                or self.contract["repository_bytes"] != captured["contract"]["repository_bytes"]):
            raise ValueError("Restore lacks matching independently verified capture provenance")

        def secondary_mismatch(secondary, captured, seal_b):
            return (
                secondary.get("phase") != "finished"
                or secondary.get("lease") != self.lease["id"]
                or secondary.get("candidate") != captured["candidate"]
                or secondary.get("machine") != captured["machine"]
                or secondary.get("contract", {}).get("operation_id")
                != self.config["recovery"]["secondary_operation_id"]
                or seal_b.get("sha256") != c.digest(seal_b.get("data"))
                or seal_b["data"].get("lease") != self.lease["id"]
            )

        if self.secondary:
            primary_restore = self.root / "recovery-data" / self.lease["id"] / "restore-operation.json"
            plain_file(primary_restore)
            prior = json.loads(primary_restore.read_text(encoding="utf-8"))
            if (prior.get("phase") != "finished" or prior.get("lease") != self.lease["id"]
                    or prior.get("candidate") != captured["candidate"] or prior.get("machine") != captured["machine"]
                    or prior.get("contract", {}).get("target_logical_sha256") == self.contract["target_logical_sha256"]):
                raise ValueError("Secondary restore requires a distinct completed primary restore")
        elif self.config["recovery"].get("secondary_operation_id"):
            folder = self.workspace / "secondary"
            proof_path = self.root / "recovery-approvals" / (self.lease["id"] + "-capture-proof-b.json")
            plain_file(proof_path)
            plain_file(folder / "operation.json")
            secondary = json.loads((folder / "operation.json").read_text(encoding="utf-8"))
            proof_b = json.loads(proof_path.read_text(encoding="utf-8"))
            seal_b = secondary.get("capture_seal") or {}
            if (secondary_mismatch(secondary, captured, seal_b)
                    or seal_b["data"].get("candidate") != captured["candidate"]
                    or seal_b["data"].get("plan_sha256") != self.contract["plan_sha256"]
                    or seal_b["data"]["logical_sha256"] == data["logical_sha256"]
                    or proof_b.get("lease") != self.lease["id"]
                    or proof_b.get("journal_sha256") != sha(folder / "operation.json")
                    or proof_b.get("repository_identity") != immutable_identity(folder / "repository.qcow2")):
                raise ValueError("Primary restore requires a distinct independently sealed secondary capture")
        return captured

    def record(self, current, phase, detail=None):
        current["phase"] = phase
        current["history"].append({"phase": phase, "time": time.time(), "observation": detail})
        gov.atomic(self.journal, current)
        return current

    def load(self):
        plain_file(self.journal)
        current = json.loads(self.journal.read_text(encoding="utf-8"))
        if (current.get("binding") != self.binding or current.get("contract") != self.contract
                or current.get("approval_sha256") != self.approval_sha256 or current.get("product_verified") is not False
                or current.get("lease") != self.lease["id"]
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
        parent = directory(directory(self.root / "recovery-data") / self.lease["id"])
        if self.secondary:
            directory(parent / "secondary")
        if self.journal.exists():
            return self.load()
        if self.repository.exists() and not self.restore:
            raise ValueError("Recovery repository exists without its operation journal")
        if self.secondary and not self.restore:
            primary = self.root / "recovery-data" / self.lease["id"] / "operation.json"
            plain_file(primary)
            previous = json.loads(primary.read_text(encoding="utf-8"))
            if (previous.get("phase") != "finished" or previous.get("lease") != self.lease["id"]
                    or previous.get("candidate") != json.loads(self.lease["candidate"])
                    or previous.get("contract") != self.config["recovery"]
                    or previous.get("target") != identity(self.target)
                    or previous.get("machine") != state["machine"]):
                raise ValueError("Secondary capture requires the completed primary machine")
        if self.restore:
            self.verify_capture_provenance()
        if self.restore:
            qemu.confirm_stopped(state)
            qemu.verify_host_slot()
            status = {"stopped": True}
        else:
            status = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-status")
            if status.get("running") is not True or qemu.exited(state.get("pid")):
                raise ValueError("Initial recovery lease must be observed running")
            qemu.verify_host_slot(state["pid"])
        if not self.restore and shutil.disk_usage(self.workspace).free < self.contract["repository_bytes"]:
            raise ValueError("Insufficient host space for approved recovery repository")
        current = {"version": 1, "binding": self.binding, "contract": self.contract,
                   "lease": self.lease["id"], "candidate": json.loads(self.lease["candidate"]),
                   "target": identity(self.target), "base": immutable_identity(self.base),
                   "approval_sha256": self.approval_sha256,
                   "machine": state["machine"], "launch": launch_identity(state), "history": [],
                   "product_verified": False}
        self.record(current, "preparing", status)
        _, image = qemu.tools(self.vm["qemu"])
        self.verify_approval()
        self.verify_media()
        self.authorize()
        if not self.restore:
            if self.secondary:
                parent = self.workspace.parent / "repository.qcow2"
                args = [str(image), "create", "-f", "qcow2", "-F", "qcow2", "-b", str(parent), str(self.repository)]
            else:
                args = [str(image), "create", "-f", "qcow2", str(self.repository), str(self.contract["repository_bytes"])]
            subprocess.run(args, capture_output=True, check=True, timeout=60,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)
        current["repository"] = identity(self.repository)
        self.check_repository(image)
        return self.record(current, "prepared")

    def check_repository(self, image):
        info = image_info(image, self.repository)
        backing = info.get("full-backing-filename") or info.get("backing-filename")
        if self.secondary:
            parent = self.workspace.parent / "repository.qcow2"
            expected = self.approval_record()["parent_repository"]
            if not backing or Path(backing).resolve() != parent or immutable_identity(parent) != expected["identity"]:
                raise ValueError("Secondary repository backing differs from the approved immutable parent")
        elif backing:
            raise ValueError("Primary repository must be standalone")
        if info.get("format") != "qcow2" or info.get("virtual-size") != self.contract["repository_bytes"]:
            raise ValueError("Recovery repository geometry differs")
        return info

    def check_offline_capacity(self, mode):
        if mode not in ("system", "recovery"):
            raise ValueError("Invalid recovery attachment mode")
        _, image = qemu.tools(self.vm["qemu"])
        target = image_info(image, self.target)
        repo = self.check_repository(image)
        if (target.get("format") != "qcow2" or
                (self.contract["version"] in (2, 3) and target.get("virtual-size") != self.contract["target_logical_bytes"])):
            raise ValueError("Recovery target is not the retained QCOW2 overlay")
        if self.contract["version"] in (2, 3) and (self.restore or mode == "system"):
            # Independently authorized filters check writable capacity before launch.
            return
        if self.restore and mode == "recovery":
            # The approved bounded service checks target growth before launch.
            # The repository is attached read-only for this operation.
            return
        # Recovery restore may write both devices. Combine budgets on the
        # same host filesystem before admitting the boot.
        from .extent_budget import allocation_bound
        paths = [(self.target, target)] if mode == "system" else [(self.repository, repo)]
        if mode == "recovery" and self.contract["target_access"] == "restore_write":
            paths.append((self.target, target))
        volumes = {}
        for path, info in paths:
            bound = allocation_bound(image, path, info)
            volume = path.stat().st_dev
            entry = volumes.setdefault(volume, {"path": path, "required": 0})
            entry["required"] += bound["additional_bytes"]
        for entry in volumes.values():
            if shutil.disk_usage(entry["path"].parent).free < entry["required"]:
                raise ValueError("Insufficient host space for approved recovery attachments")
        return volumes



    def boot_description(self, mode, current=None):
        access = self.contract["target_access"] if mode == "recovery" else "read_only"
        value = {"operation_id": self.contract["operation_id"], "mode": mode, "target_access": access}
        if self.secondary:
            value["secondary"] = True
        if mode == "recovery":
            value.update(repository=str(self.repository), media=str(self.media),
                         serial="sqa-" + c.digest([self.lease["id"], "repo"])[:12])
            if self.contract["version"] in (2, 3):
                value["key_media"] = str(self.workspace / "archive-key.raw")
                value["key_sha256"] = self.contract["archive_key_sha256"]
            if self.restore:
                value["repository_read_only"] = True
                if current and current.get("bounded_transport"):
                    value["bounded_transport"] = current["bounded_transport"]
        else:
            if self.contract["version"] in (2, 3):
                if not current or not current.get("system_transport"):
                    raise ValueError("System boot requires an owned quota transport")
                value["bounded_transport"] = current["system_transport"]
            if self.contract["version"] == 3:
                value.update(repository=str(self.repository), repository_read_only=True,
                             serial="sqa-" + c.digest([self.lease["id"], "repo"])[:12])
        return value

    def boot(self, current, mode):
        if mode == "recovery" and self.contract["version"] == 2 and not self.restore:
            raise ValueError("Writable recovery requires a separately bound bounded restore")
        state = self.state()
        qemu.confirm_stopped(state)
        qemu.verify_host_slot()
        self.check_offline_capacity(mode)
        if self.restore and mode == "recovery":
            from . import filter_service
            self.verify_capture_provenance()
            plain_file(self.bounded_plan)
            plan = json.loads(self.bounded_plan.read_text(encoding="utf-8"))
            if c.digest(plan) != self.contract.get("bounded_plan_sha256"):
                raise ValueError("Reviewed bounded restore plan differs")
            root = Path(self.vm["qemu"]["root"])
            suffix = ".exe" if os.name == "nt" else ""
            descriptor = filter_service.start({"manager_root": str(self.root), "lease_id": self.lease["id"],
                "approval_path": str(self.approval), "approval_sha256": self.approval_sha256,
                "plan": plan, "plan_sha256": self.contract["bounded_plan_sha256"], "binding": plan["binding"],
                "nbd_tool": str(root / ("qemu-nbd" + suffix)), "nbd_sha256": self.contract["nbd_sha256"],
                "image_tool": str(root / ("qemu-img" + suffix)), "image_sha256": self.vm["qemu"]["image_sha256"],
                "deadline_seconds": int(self.lease["expires"] - time.time() - 120)}, self.authorize)
            current["bounded_transport"] = descriptor
        if mode == "system" and self.contract["version"] in (2, 3):
            from . import filter_service
            root = Path(self.vm["qemu"]["root"])
            suffix = ".exe" if os.name == "nt" else ""
            current["system_transport"] = filter_service.start_quota({"manager_root": str(self.root),
                "lease_id": self.lease["id"], "approval_path": str(self.approval),
                "approval_sha256": self.approval_sha256, "nbd_tool": str(root / ("qemu-nbd" + suffix)),
                "nbd_sha256": self.contract["nbd_sha256"], "image_tool": str(root / ("qemu-img" + suffix)),
                "image_sha256": self.vm["qemu"]["image_sha256"],
                "deadline_seconds": int(self.lease["expires"] - time.time() - 120)}, self.authorize)
        description = self.boot_description(mode, current)
        def authorize_launch():
            self.verify_approval()
            self.verify_media()
            if current["repository"] != identity(self.repository):
                raise ValueError("Recovery repository identity changed before launch")
            self.authorize()
        try:
            if mode == "recovery" and self.contract["version"] in (2, 3):
                from . import key_media
                key_media.stage(self.workspace, self.contract["archive_key_path"], self.contract["archive_key_sha256"])
            self.record(current, mode + "_booting", description)
            qemu.launch(self.vm_directory, state, self.vm, self.lease["memory"], self.state_path,
                        self.lease["platform"], retained=True, recovery=description, authorize=authorize_launch)
        except BaseException:
            try:
                if mode == "recovery" and self.contract["version"] in (2, 3):
                    from . import key_media
                    qemu.confirm_stopped(self.state())
                    key_media.remove(self.workspace, self.contract["archive_key_sha256"])
            finally:
                transport = current.get("bounded_transport") if mode == "recovery" else current.get("system_transport")
                if transport:
                    from .filter_service import stop
                    stop(transport, self.authorize)
            raise
        return current

    def observe_running(self, current, mode):
        state = self.state()
        if state.get("recovery") != self.boot_description(mode, current) or qemu.exited(state.get("pid")):
            raise ValueError("Recovery boot identity or running process is unverified")
        qemu.verify_host_slot(state["pid"])
        blocks = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-block")
        def attachment(path):
            return path if path.startswith("nbd://") else str(Path(path).resolve())
        found = {attachment(item["inserted"]["file"]): item["inserted"].get("ro") for item in blocks
                 if item.get("inserted", {}).get("file")}
        transport = (current.get("bounded_transport") if self.restore and mode == "recovery"
                     else current.get("system_transport") if mode == "system" else None)
        target = transport["url"] if transport else str(self.target)
        expected = {target: mode == "recovery" and self.contract["target_access"] == "read_only"}
        if mode == "recovery":
            expected.update({str(self.repository): self.restore, str(self.media): True})
            if self.contract["version"] in (2, 3):
                expected[str(self.workspace / "archive-key.raw")] = True
        elif self.contract["version"] == 3:
            expected[str(self.repository)] = True
        if found != expected:
            raise ValueError("Recovery boot attachments differ from approved devices")
        status = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-status")
        if status.get("running") is not True:
            raise ValueError("Recovery boot running state is unverified")
        current["launch"] = launch_identity(state)
        return self.record(current, mode + "_running", {"qmp": status, "attachments": found})

    def seal_capture(self, current):
        """Measure the stopped original target before exposing it read-only.

        This seal describes source bytes. It does not certify that the product
        subsequently captured or authenticated those bytes in its repository.
        """
        from .bounded_nbd import scan_index
        state = self.state()
        if current["launch"] != launch_identity(state):
            raise ValueError("Recorded recovery launch identity changed")
        qemu.confirm_stopped(state)
        qemu.verify_host_slot()
        self.authorize()
        before = immutable_identity(self.target)
        size = self.contract["target_logical_bytes"]
        budget = size / (32 * 1024**2) + 120
        if budget > 3400:
            raise ValueError("Logical verification exceeds supported operation budget")
        tool = Path(self.vm["qemu"]["root"]) / ("qemu-nbd.exe" if os.name == "nt" else "qemu-nbd")
        digest, index = scan_index(self.target, tool, self.contract["nbd_sha256"], size,
                                   time.monotonic() + budget, self.authorize)
        if self.source_index.exists():
            raise ValueError("Capture source index already exists")
        with self.source_index.open("xb") as stream:
            stream.write(index)
            stream.flush()
            os.fsync(stream.fileno())
        qemu.confirm_stopped(state)
        if immutable_identity(self.target) != before:
            raise ValueError("Stopped capture target changed during verification")
        data = {"binding": self.binding, "lease": self.lease["id"], "candidate": current["candidate"],
                "plan_sha256": self.contract["plan_sha256"], "media_sha256": self.contract["media_sha256"],
                "machine_sha256": c.digest(current["machine"]), "target_identity": before,
                "logical_bytes": size, "logical_sha256": digest, "index_sha256": sha(self.source_index)}
        current["capture_seal"] = {"data": data, "sha256": c.digest(data)}

    def verify_capture_seal(self, current):
        seal = current.get("capture_seal") or {}
        data = seal.get("data") or {}
        if (seal.get("sha256") != c.digest(data) or data.get("binding") != self.binding
                or data.get("lease") != self.lease["id"] or data.get("candidate") != current["candidate"]
                or data.get("plan_sha256") != self.contract["plan_sha256"]
                or data.get("media_sha256") != self.contract["media_sha256"]
                or data.get("machine_sha256") != c.digest(current["machine"])
                or data.get("logical_bytes") != self.contract["target_logical_bytes"]
                or data.get("target_identity") != immutable_identity(self.target)
                or data.get("index_sha256") != sha(self.source_index)):
            raise ValueError("Independent capture seal differs from the owned target")
        c.sha(data.get("logical_sha256"))

    def verify_restored_target(self, current):
        """Independently read every logical byte while the owned machine is stopped."""
        from .logical import logical_digest
        state = self.state()
        if current["launch"] != launch_identity(state):
            raise ValueError("Recorded recovery launch identity changed")
        qemu.confirm_stopped(state)
        qemu.verify_host_slot()
        self.authorize()
        target_before = immutable_identity(self.target)
        tool = Path(self.vm["qemu"]["root"]) / ("qemu-nbd.exe" if os.name == "nt" else "qemu-nbd")
        budget = self.contract["target_logical_bytes"] / (32 * 1024**2) + 120
        if budget > 3400:
            raise ValueError("Logical verification exceeds supported operation budget")
        actual = logical_digest(self.target, tool, self.contract["nbd_sha256"],
                                self.contract["target_logical_bytes"], time.monotonic() + budget,
                                self.authorize)
        qemu.confirm_stopped(state)
        if immutable_identity(self.target) != target_before or actual != self.contract["target_logical_sha256"]:
            raise ValueError("Restored logical target identity differs")
        self.record(current, "recovery_stopped", {"logical_sha256": actual,
                    "logical_bytes": self.contract["target_logical_bytes"],
                    "snapshot_sha256": self.contract["snapshot_sha256"], "independently_read": True})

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

        def validate_transition(current, before):
            if current["phase"] != before:
                raise ValueError("Recovery step is out of order or requires reconciliation")
            if operation == "boot_system" and self.contract["version"] == 2:
                if self.restore:
                    self.verify_capture_provenance()
                self.verify_restored_target(current)
            if operation == "boot_system" and self.contract["version"] == 3:
                self.verify_capture_seal(current)

        validate_transition(current, before)
        if operation.startswith("boot_"):
            if current["launch"] != launch_identity(self.state()):
                raise ValueError("Recorded recovery launch identity changed")
            return self.boot(current, operation.removeprefix("boot_"))
        if operation.endswith("_stopped"):
            state = self.state()
            if current["launch"] != launch_identity(state):
                raise ValueError("Recorded recovery launch identity changed")
            qemu.confirm_stopped(state)
            if operation == "observe_recovery_stopped" and self.contract["version"] in (2, 3):
                from . import key_media
                key_media.remove(self.workspace, self.contract["archive_key_sha256"])
            if operation == "observe_system_stopped" and self.contract["version"] == 3:
                if self.secondary:
                    # The prior system boot owns the quota transport until shutdown.
                    transport = (state.get("recovery") or {}).get("bounded_transport")
                    if not transport:
                        raise ValueError("Secondary capture requires the owned prior system transport")
                    from .filter_service import stop
                    stop(transport, self.authorize)
                self.seal_capture(current)
            if operation == "observe_recovery_stopped" and self.contract["version"] == 3:
                self.verify_capture_seal(current)
            if operation == "observe_recovery_stopped" and self.restore:
                from .filter_service import stop
                stop(current["bounded_transport"], self.authorize)
            return self.record(current, after, {"process_exit_verified": True})
        if operation == "finish":
            state = self.state()
            if current["launch"] != launch_identity(state):
                raise ValueError("Recorded recovery launch identity changed")
            qemu.verify_host_slot(state["pid"])
            if self.contract["version"] in (2, 3):
                from .filter_service import verify_quota
                verify_quota(current["system_transport"])
            status = qemu.qmp(state["qmp_port"], state["name"], self.target, query="query-status")
            if status.get("running") is not True:
                raise ValueError("Resumed guest power state is unverified")
            reconnected = self.provider.ready(self.lease)
            if reconnected.get("passed") is not True:
                raise ValueError("Authenticated original guest readiness is unavailable")
            detail = {"guest_ready": True, "product_verified": False}
            if self.contract.get("hibernate_broker"):
                from .hibernate_broker import binding, verify_receipt
                from .lease_budget import recovery_binding
                receipt = self.provider.hibernate_receipt(self.lease, self.contract["operation_id"])
                expected = binding(self.lease["id"], json.loads(self.lease["candidate"]),
                                   recovery_binding(self.config["recovery"], self.vm["sha256"]))
                verify_receipt(receipt, expected, self.contract["operation_id"])
                detail["hibernate_receipt"] = receipt
            return self.record(current, after, detail)
        return self.observe_running(current, operation.removeprefix("observe_"))
