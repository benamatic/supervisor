"""Reviewed, atomic resource selection for an approved, unprepared workspace."""
import copy
import hashlib
import json
import os
from pathlib import Path


def sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read(path):
    return json.loads(Path(path).read_text(encoding="utf-8-sig"))

def validate_delegation(state, approval, plan_hash):
    if (approval.get("mode") != "delegated" or approval.get("plan_sha256") != plan_hash
            or approval.get("source") != state.get("source")
            or approval.get("source_id") != state.get("source_id")
            or approval.get("authority") != state.get("objective")
            or approval.get("scope") != state.get("scope")
            or approval.get("decision_policy") != state.get("decision_policy")
            or approval.get("source_excludes", []) != state.get("source_excludes", [])
            or (approval.get("review") or {}).get("accepted") is not True):
        raise ValueError("Delegated approval differs from the saved authority")


def validate_change(previous, incoming, root, registration, reviewed_build_vm_sha256=None):
    """Allow a separately reviewed build VM without changing its contract."""
    expected = copy.deepcopy(previous)
    native = expected["native_qa"]
    native["install_root"] = str(root)
    native["builds"]["windows"]["deployment"]["config"]["vm"] = registration["vm"]
    if reviewed_build_vm_sha256:
        from native_qa.contracts import digest
        vm = incoming["native_qa"]["builds"]["windows"]["guest_build"]["vm"]
        if digest(vm) != reviewed_build_vm_sha256:
            raise ValueError("Reviewed build VM identity differs")
        native["builds"]["windows"]["guest_build"]["vm"] = vm
    if incoming != expected:
        raise ValueError("Resource replacement changed project commands, build contract, or other scope")
    guest = native["builds"]["windows"].get("guest_build")
    if not guest or guest.get("platform") != "windows" or not guest.get("name") or not guest.get("contract"):
        raise ValueError("An explicitly approved Windows build contract is required")
    return guest


def verify_build_role(root, guest, identity):
    """Measure an isolated authenticated build guest without building product code."""
    from native_qa import contracts as c
    from native_qa.manager import Manager
    from native_qa.vm import BuildVM, backend_for
    from native_qa.remote import Node
    vm = guest["vm"]
    provider = BuildVM(root / "build-vms", "windows", backend_for(vm))
    manager = Manager(root / "build-leases", {"windows": provider}, 1, guest.get("memory_mb", 4096))
    manager.recover()
    contract = {"name": guest["name"], "sha256": c.digest(guest["contract"]), "approved_contract": True}
    lease = manager.acquire("resource-review", "windows", {"source_id": identity, "tree_id": identity,
                            "candidate_id": "resource-review"}, {"vm": vm, "build_contract": contract},
                            guest.get("memory_mb", 4096), 1200)
    try:
        state = read(provider.directory({"id": lease}) / "vm.json")
        report = Node(state["endpoint"], "windows").request("health", {}, timeout=10)
        role = report.get("roles", {}).get("build")
        if not isinstance(role, dict) or role.get("missing"):
            raise ValueError("Build guest did not report a configured isolated build role")
        if role.get("contracts", {}).get(contract["name"]) != contract["sha256"] and role.get("approved_contracts") is not True:
            raise ValueError("Build guest does not authorize the exact approved contract")
        return {"lease": lease, "contract_sha256": contract["sha256"], "role": "configured",
                "authorization": "named" if role.get("contracts", {}).get(contract["name"]) == contract["sha256"] else "approved_contract"}
    finally:
        manager.close(lease)


def rebind(work, review_path, commands_path, installation):
    import adoption
    import approved_plan
    import governance
    from agency import Lock
    from native_qa.setup import select_registration
    from native_qa.integration import desktop_recipe_ready
    from project_commands import load

    lock_key = hashlib.sha256(os.path.normcase(str(work)).encode("utf-8")).hexdigest()
    lock_root = Path(os.environ.get("LOCALAPPDATA", Path.home() / ".local" / "share"))
    with Lock(lock_root / "Supervisor" / "onboarding-locks" / (lock_key + ".lock")):
        a = work / "agency"
        progress = a / "onboarding.json"
        state, review = read(progress), read(review_path)
        if state.get("stage") != "approved" or not state.get("delegated") or (a / "profile").exists():
            raise ValueError("Resource replacement requires an approved unprepared workspace")
        plan_hash = sha(a / "plan.json")
        if plan_hash != review["plan_sha256"] or state.get("source_id") != review["source_id"]:
            raise ValueError("Reviewed plan or source identity differs")
        adoption.recheck_intake(state)
        approved_plan.verify(a / "plan.json", plan_hash, a / "compiled")
        approval = read(a / "delegation-approval.json")
        validate_delegation(state, approval, plan_hash)
        adoption.validate_provenance(read(a / "plan.json"), read(a / "intake-evidence.json"))
        current = state.get("native_resource_binding")
        if current:
            folder = a / "native-resource-bindings" / current["identity"]
            if (current.get("review_sha256") != sha(review_path)
                    or current.get("commands_sha256") != sha(commands_path)
                    or current.get("delegation_sha256") != sha(a / "delegation-approval.json")
                    or state.get("commands") != {"path": str(folder / "commands.json"),
                                                  "sha256": current.get("commands_sha256")}
                    or read(folder / "install.json")["root"] != str(installation)
                    or sha(folder / "proof.json") != current["proof_sha256"]
                    or sha(folder / "commands.json") != current["commands_sha256"]):
                raise ValueError("A different resource replacement is already committed")
            print("Reviewed native binding already committed")
            return
        old = state["commands"]
        if old["sha256"] != review["old_commands_sha256"] or sha(old["path"]) != old["sha256"]:
            raise ValueError("Prior command selection changed")
        old_install = read(a / "native-qa-install.json")["root"]
        if old_install != review["old_install_root"] or str(installation) != review["new_install_root"]:
            raise ValueError("Installation selection differs from review")
        if sha(commands_path) != review["new_commands_sha256"]:
            raise ValueError("New command selection differs from review")
        registration = select_registration(installation, "windows")
        if registration["template"] != review["template"]:
            raise ValueError("Registered template differs from review")
        previous, incoming = load(Path(old["path"])), load(commands_path)
        guest = validate_change(previous, incoming, installation, registration, review.get("build_vm_sha256"))
        desktop_recipe_ready(incoming["native_qa"], "windows")
        identity = sha(review_path)
        folder = a / "native-resource-bindings" / identity
        folder.mkdir(parents=True, exist_ok=True)
        proof_path = folder / "proof.json"
        proof = verify_build_role(folder / "probe", guest, identity)
        governance.atomic(proof_path, proof)
        governance.atomic(folder / "install.json", {"root": str(installation)})
        # Retain exact operator bytes, including the original selection and review.
        for name, source in (("commands.json", commands_path), ("previous-commands.json", Path(old["path"])),
                             ("previous-install.json", a / "native-qa-install.json"), ("review.json", review_path)):
            target = folder / name
            if target.exists() and target.read_bytes() != source.read_bytes():
                raise ValueError("Incomplete binding contains conflicting evidence")
            if not target.exists():
                with target.open("xb") as f:
                    f.write(source.read_bytes())
                    f.flush()
                    os.fsync(f.fileno())
        if load(folder / "commands.json") != incoming:
            raise ValueError("Relocated command configuration resolves different resources")
        state["native_resource_binding"] = {"identity": identity, "review_sha256": identity,
            "commands_sha256": sha(commands_path), "previous_commands": old, "previous_install_root": old_install,
            "template": registration["template"], "proof_sha256": sha(proof_path),
            "delegation_sha256": sha(a / "delegation-approval.json"),
            "authority": "explicit local operator resource review"}
        state["commands"] = {"path": str(folder / "commands.json"), "sha256": sha(commands_path)}
        # This single replace commits the selection. Original files remain intact.
        governance.atomic(progress, state)
        print("Committed reviewed native resource binding", identity)
