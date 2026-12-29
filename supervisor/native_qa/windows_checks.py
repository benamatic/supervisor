"""Two disposable boots for the fixed Windows QEMU readiness controls only."""
import json
from pathlib import Path

from . import contracts as c, setup
from .build import sha
from .integration import readiness_receipt
from .manager import Manager
from .vm import VM, backend_for


def eligible(spec):
    cfg = spec.get("config", {})
    vm = cfg.get("vm", {})
    return (cfg.get("app") == "fixture" and vm.get("qemu") and backend_for(vm) == "qemu"
            and cfg.get("candidate", {}).get("candidate_id") == "native-setup"
            and spec.get("actions") == setup.desktop_actions("windows")
            and not any(spec.get(k) for k in ("build", "project_build", "guest_job")))


class FixtureVM(VM):
    build_receipt = None

    def boot(self, lease):
        node = super().boot(lease)
        if self.build_receipt is None:
            vm = json.loads(lease["config"])["vm"]
            self.build_receipt = setup.build_role_probe(node, "windows", vm)
        return node


def paired_checks(manager, binding, actions):
    """Run the fixed desktop access probe before launching the positive fixture."""
    job = setup.restricted_job("windows")
    role_id = c.digest(["restricted-job-readiness", "windows", job])
    positive_id = c.digest(["setup-smoke", actions])
    lease = manager.acquire(**binding, memory_mb=4096)
    try:
        role = manager.execute(lease, role_id, job, keep=True)
        detail = json.loads(Path(manager.describe(role)["artifact"]).read_bytes())
        readiness_receipt(detail, role)
        positive = manager.execute(lease, positive_id, actions)
    finally:
        if manager.lease(lease)["state"] == "ready":
            manager.close(lease)
    if not manager.verify(role, **binding, test_id=role_id, actions=job):
        raise ValueError("Restricted interactive role evidence is invalid: " + role)
    if not manager.verify(positive, **binding, test_id=positive_id, actions=actions):
        detail = manager.describe(positive)
        reason = (detail.get("diagnostics") or {}).get("exception") or detail["status"]
        raise ValueError("Native smoke assertion failed: " + positive + " " + str(reason)[:1000])
    return positive, dict(job=c.digest(job), evidence=role, status="passed",
                          template=c.digest(binding["config"]["vm"]))


def run(root, spec):
    cfg = spec["config"]
    vm = cfg["vm"]
    if sha(Path(cfg["artifact"]["path"])) != c.sha(cfg["artifact"]["sha256"]):
        raise ValueError("Smoke artifact checksum differs")
    provider = FixtureVM(root / "smoke-vms", "windows", "qemu")
    # Initial enrollment has just measured the build role. Reverification has not.
    provider.build_receipt = spec.get("build_role")
    manager = Manager(root / "smoke", {"windows": provider}, 1, 4096)
    binding = dict(project="setup", platform="windows", candidate=cfg["candidate"], config=cfg)
    actions = spec["actions"]
    positive, role = paired_checks(manager, binding, actions)
    build = provider.build_receipt
    if build["status"] != "passed" or build["template"] != c.digest(vm):
        raise ValueError("Restricted build receipt is invalid")
    negative = setup.negative_control(actions)
    test = c.digest(["setup-negative", negative])
    lease = manager.acquire(**binding, memory_mb=4096)
    control = manager.execute(lease, test, negative)
    if not manager.matches(control, **binding, test_id=test, actions=negative, failed=True):
        raise ValueError("Native negative control did not produce an assertion failure")
    return dict(smoke=positive, negative_control=control, actions=actions, project="setup",
                endpoint=c.digest(spec["endpoint"]), template=c.digest(vm), verified=True,
                managed_node=True, node=spec["endpoint"], vm=vm, guest_job=role, build_role=build)
