import json
import os
from pathlib import Path
import socket
import tempfile
import time
import unittest
from unittest.mock import patch

from supervisor.native_qa import hibernate_broker as hb, key_media
from supervisor.native_qa.lease_budget import recovery_binding, validate_binding


class HibernateBrokerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.directory = Path(self.tmp.name).resolve()
        self.expected = {"lease": "a" * 32, "candidate_sha256": "b" * 64,
                         "target_sha256": "c" * 64, "contract_sha256": "d" * 64}
        # The test account owns its temporary directory. Production additionally
        # grants the dedicated restricted account read access.
        def descriptor(broker, path):
            data = dict(broker.expected, **broker.address, nonces=broker.nonces)
            key_media.private_file(path, json.dumps(data).encode())
        self.descriptor_patch = patch.object(hb.Broker, "write_descriptor", descriptor)
        self.descriptor_patch.start()
        self.addCleanup(self.descriptor_patch.stop)
        self.authorized = True
        def authorize():
            if not self.authorized:
                raise ValueError("Lease revoked")
        if os.name == "nt":
            account = {}
        else:
            import pwd
            account = {"name": pwd.getpwuid(os.getuid()).pw_name}
        self.broker = hb.Broker(self.directory, self.expected, ["capture-a", "capture-b"],
                                time.time() + 120, account, authorize)
        self.addCleanup(self.broker.close)

    def request(self, **changes):
        descriptor = json.loads(self.broker.path.read_text())
        op = next(iter(descriptor["nonces"]), "capture-a")
        request = dict(action="hibernate", lease=self.expected["lease"],
                       candidate_sha256=self.expected["candidate_sha256"],
                       target_sha256=self.expected["target_sha256"], operation_id=op,
                       nonce=descriptor["nonces"].get(op, "invalid"), handoff_sha256="e" * 64)
        request.update(changes)
        if descriptor["transport"] == "unix-abstract":
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            sock.settimeout(3)
            sock.connect("\0" + descriptor["address"])
        else:
            sock = socket.create_connection(("127.0.0.1", descriptor["port"]), timeout=3)
        with sock:
            sock.sendall(json.dumps(request).encode() + b"\n")
            return json.loads(sock.makefile("rb").readline())["accepted"]

    def test_scoped_sequential_one_use_requests(self):
        with patch.object(hb.Broker, "perform", lambda broker, op: broker.results[op].update(exit_code=0)):
            self.assertFalse(self.request())
            self.assertRaises(ValueError, self.broker.arm, "capture-b")
            self.broker.arm("capture-a")
            for changes in ({"lease": "f" * 32}, {"candidate_sha256": "f" * 64},
                            {"target_sha256": "f" * 64}, {"operation_id": "capture-b"},
                            {"nonce": "wrong"}, {"handoff_sha256": "bad"}, {"action": "command"}):
                self.assertFalse(self.request(**changes))
            old = json.loads(self.broker.path.read_text())["nonces"]["capture-a"]
            self.assertTrue(self.request())
            self.assertRaises(ValueError, self.broker.receipt, "capture-a")
            self.assertRaises(ValueError, self.broker.arm, "capture-b")
            self.broker.commit("capture-a")
            self.assertRaises(ValueError, self.broker.commit, "capture-a")
            for _ in range(100):
                if self.broker.results["capture-a"]["exit_code"] == 0:
                    break
                time.sleep(.01)
            receipt = self.broker.receipt("capture-a")
            hb.verify_receipt(receipt, self.expected, "capture-a")
            self.assertRaises(ValueError, hb.verify_receipt, receipt, self.expected, "capture-b")
            self.assertFalse(self.request(nonce=old, operation_id="capture-a"))
            self.assertRaises(ValueError, self.broker.arm, "capture-a")
            self.broker.arm("capture-b")
            self.assertFalse(self.request(nonce=old, operation_id="capture-a"))
            self.assertTrue(self.request())
            self.broker.commit("capture-b")

    def test_revocation_and_expiry_fail_closed(self):
        self.broker.arm("capture-a")
        self.authorized = False
        self.assertFalse(self.request())
        self.authorized = True
        self.broker.expires = time.time() - 1
        self.assertFalse(self.request())
        self.assertRaises(ValueError, self.broker.receipt, "capture-a")

    def test_receipt_rejects_incomplete_and_foreign_identity(self):
        receipt = dict(binding=self.expected, operation_id="capture-a", handoff_sha256="e" * 64, exit_code=None)
        self.assertRaises(ValueError, hb.verify_receipt, receipt, self.expected, "capture-a")
        receipt["exit_code"] = 0
        self.assertRaises(ValueError, hb.verify_receipt, receipt, dict(self.expected, lease="foreign"), "capture-a")

    def test_system_utility_rejects_unapproved_names(self):
        self.assertRaises(ValueError, key_media.windows_system_executable, "cmd.exe")
        self.assertRaises(ValueError, key_media.windows_system_executable, "../icacls.exe")
        if os.name == "nt":
            self.assertTrue(Path(key_media.windows_system_executable("icacls.exe")).is_absolute())

    def test_guest_enrollment_accepts_only_explicit_boolean_broker_opt_in(self):
        from tools.native_companion import validate_restricted_config
        validate_restricted_config({"build_account": {"name": "runner"}, "allow_recovery_leases": True,
                                    "allow_hibernate_broker": True})
        for config in ({"allow_hibernate_broker": True}, {"allow_hibernate_broker": "true"},
                       {"allow_recovery_leases": True, "arbitrary_command": "anything"}):
            self.assertRaises(ValueError, validate_restricted_config, config)
