"""Managed Windows fixture grouping and authenticated boot regressions."""
from pathlib import Path
from queue import Queue
import socket
import tempfile
import threading
import unittest
from unittest.mock import Mock, patch

from native_qa import enrollment, node_server, remote, setup, windows_checks


class WindowsChecks(unittest.TestCase):
    def test_stalled_handshake(self):
        try:
            enrollment.openssl()
        except ValueError as exc:
            self.skipTest(str(exc))
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            keys = root / "keys"
            enrollment.certificates(keys)
            stop = root / "stop"
            def credentials(role):
                return dict(ca=str(keys / "ca.crt"), cert=str(keys / (role + ".crt")),
                            key=str(keys / (role + ".key")))
            config = dict(**credentials("server"), platform="windows", disposable_guest=True,
                          client_sha256=[enrollment.fingerprint(keys / "client.crt")],
                          bind="127.0.0.1", port=0, state_dir=str(root / "state"),
                          max_active=1, max_memory_mb=4096)
            addresses = Queue()
            activate = node_server.ThreadingHTTPServer.server_activate
            def ready(server):
                activate(server)
                addresses.put(server.server_address)
            with patch.object(node_server.ThreadingHTTPServer, "server_activate", ready):
                thread = threading.Thread(target=node_server.serve, args=(config, stop), daemon=True)
                thread.start()
                addr = addresses.get(timeout=5)
                try:
                    endpoint = dict(**credentials("client"), host=addr[0], port=addr[1], server_name="localhost")
                    with socket.create_connection(addr, timeout=2):
                        result = remote.Node(endpoint, "windows").request("health", {}, timeout=3)
                        self.assertEqual(result["platform"], "windows")
                        config_bad = dict(endpoint, server_name="wrong.invalid")
                        import ssl
                        with self.assertRaises(ssl.SSLCertVerificationError):
                            remote.Node(config_bad, "windows").request("health", {}, timeout=3)
                finally:
                    stop.touch()
                    if thread.is_alive():
                        try:
                            socket.create_connection(addr, timeout=1).close()
                        except OSError:
                            pass
                    thread.join(timeout=6)
                    self.assertFalse(thread.is_alive())

    def test_restricted_failure_closes_retained_vm(self):
        manager = Mock()
        manager.acquire.return_value = "owned"
        manager.lease.return_value = {"state": "ready"}
        manager.execute.side_effect = RuntimeError("interrupted")
        with self.assertRaisesRegex(RuntimeError, "interrupted"):
            windows_checks.paired_checks(manager, {}, [])
        manager.close.assert_called_once_with("owned")
        manager.verify.assert_not_called()

    def test_custom_fixture_excluded(self):
        spec = dict(config=dict(app="fixture", vm=dict(qemu={"accel":"whpx"}),
                                candidate=dict(candidate_id="native-setup")),
                    actions=setup.desktop_actions("windows"))
        self.assertTrue(windows_checks.eligible(spec))
        self.assertFalse(windows_checks.eligible(dict(spec, guest_job={"custom":True})))
        self.assertFalse(windows_checks.eligible(dict(spec, actions=[])))
