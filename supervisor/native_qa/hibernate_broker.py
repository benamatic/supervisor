"""Lease-local fixed native hibernation transport for disposable QA guests."""
import hmac
import json
import os
from pathlib import Path
import secrets
import socket
import struct
import subprocess
import threading
import time

from . import contracts as c, key_media

MAX_REQUEST = 4096


def binding(lease, candidate, recovery):
    return {"lease": c.identifier(lease), "candidate_sha256": c.digest(c.candidate_identity(candidate)),
            "target_sha256": c.digest([c.sha(recovery["target_base_sha256"]), recovery["target_logical_bytes"]]),
            "contract_sha256": c.sha(recovery["contract_sha256"])}


def verify_receipt(receipt, expected, operation_id):
    if (not isinstance(receipt, dict) or set(receipt) != {"binding", "operation_id", "handoff_sha256", "exit_code"}
            or receipt["binding"] != expected or receipt["operation_id"] != operation_id
            or receipt["exit_code"] != 0):
        raise ValueError("Native hibernation receipt differs")
    c.sha(receipt["handoff_sha256"])
    return receipt


def validate_request(request, expected, nonces):
    fields = {"action", "lease", "candidate_sha256", "target_sha256", "operation_id", "nonce", "handoff_sha256"}
    if (not isinstance(request, dict) or set(request) != fields or request["action"] != "hibernate"
            or any(request[k] != expected[k] for k in ("lease", "candidate_sha256", "target_sha256"))
            or request["operation_id"] not in nonces
            or not isinstance(request["nonce"], str)
            or not hmac.compare_digest(request["nonce"], nonces[request["operation_id"]])):
        raise ValueError("Hibernation request is outside the owned lease")
    c.sha(request["handoff_sha256"])
    return request["operation_id"]


def native_hibernate():
    command = ([key_media.windows_system_executable("shutdown.exe"), "/h"]
               if os.name == "nt" else ["/usr/bin/systemctl", "hibernate"])
    return subprocess.run(command, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=300,
                          creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0).returncode


class Broker:
    """Only the fixed OS action can run. A consumed nonce never authorizes a second request."""
    def __init__(self, directory, expected, operations, expires, account, authorize):
        self.directory, self.expected, self.expires = Path(directory), expected, expires
        self.authorize, self.closed = authorize, threading.Event()
        self.operations = [c.identifier(op) for op in operations]
        if not 1 <= len(set(self.operations)) == len(self.operations) <= 2:
            raise ValueError("Invalid hibernation operation set")
        self.nonces, self.account, self.lock = {}, account, threading.RLock()
        self.results, self.used, self.committed = {}, set(), set()
        self.uid = None
        if os.name == "nt":
            self.sock = socket.socket()
            self.sock.bind(("127.0.0.1", 0))
            self.address = {"transport": "tcp", "port": self.sock.getsockname()[1]}
        else:
            import pwd
            self.uid = pwd.getpwnam(account["name"]).pw_uid
            self.sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            name = "supervisor-hibernate-" + secrets.token_hex(24)
            self.sock.bind("\0" + name)
            self.address = {"transport": "unix-abstract", "address": name}
        self.sock.listen(4)
        self.sock.settimeout(1)
        self.path = self.directory / "hibernate-broker.json"
        self.write_descriptor(self.path)
        self.thread = threading.Thread(target=self.serve, daemon=True)
        self.thread.start()

    def write_descriptor(self, path):
        descriptor = dict(self.expected, **self.address, nonces=self.nonces)
        key_media.private_file(path, json.dumps(descriptor, sort_keys=True).encode())
        if os.name == "nt":
            icacls = key_media.windows_system_executable("icacls.exe")
            subprocess.run([icacls, str(path), "/grant", self.account["name"] + ":R"],
                           check=True, capture_output=True, timeout=30)
        else:
            import pwd
            user = pwd.getpwnam(self.account["name"])
            os.chown(path, 0, user.pw_gid)
            path.chmod(0o440)

    def arm(self, op):
        """Only the authenticated coordinator can issue the next nonce."""
        with self.lock:
            self.authorize()
            if (self.closed.is_set() or time.time() >= self.expires or len(self.used) >= len(self.operations)
                    or op != self.operations[len(self.used)] or self.nonces
                    or any(r["exit_code"] != 0 for r in self.results.values())):
                raise ValueError("Hibernation operation cannot be armed")
            self.nonces = {op: secrets.token_hex(32)}
            pending = self.path.with_name("hibernate-broker-" + secrets.token_hex(16) + ".tmp")
            self.write_descriptor(pending)
            pending.replace(self.path)
            return {"armed": op, "binding": self.expected}

    def serve(self):
        while not self.closed.is_set():
            try:
                conn, _ = self.sock.accept()
            except socket.timeout:
                continue
            except OSError:
                return
            with conn:
                conn.settimeout(3)
                try:
                    if self.uid is not None:
                        _, uid, _ = struct.unpack("3i", conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
                        if uid != self.uid:
                            raise ValueError("Hibernation broker peer is outside the restricted account")
                    with conn.makefile("rb") as stream:
                        line = stream.readline(MAX_REQUEST + 1)
                    if not line.endswith(b"\n") or len(line) > MAX_REQUEST:
                        raise ValueError("Invalid hibernation request")
                    request = json.loads(line)
                    with self.lock:
                        op = validate_request(request, self.expected, self.nonces)
                        self.authorize()
                        if self.closed.is_set() or time.time() >= self.expires or op in self.used:
                            raise ValueError("Hibernation request expired or consumed")
                        key_media.private_file(self.directory / ("hibernate-" + op + ".used"),
                                               json.dumps({"handoff_sha256": request["handoff_sha256"]}).encode())
                        self.used.add(op)
                        self.nonces = {}
                        self.results[op] = {"binding": self.expected, "operation_id": op,
                                            "handoff_sha256": request["handoff_sha256"], "exit_code": None}
                    conn.sendall(b'{"accepted":true}\n')
                except (ValueError, OSError, KeyError, TypeError):
                    try:
                        conn.sendall(b'{"accepted":false}\n')
                    except OSError:
                        pass

    def commit(self, op):
        """The coordinator releases the fixed action after retaining the product result."""
        with self.lock:
            self.authorize()
            if (self.closed.is_set() or time.time() >= self.expires or op not in self.results
                    or op in self.committed):
                raise ValueError("Hibernation request cannot be committed")
            self.committed.add(op)
            threading.Thread(target=self.perform, args=(op,), daemon=True).start()
            return {"committed": op, "binding": self.expected}

    def perform(self, op):
        if self.closed.wait(2):
            return
        try:
            self.authorize()
            if time.time() >= self.expires:
                return
            code = native_hibernate()
        except (ValueError, OSError, subprocess.SubprocessError):
            code = -1
        self.results[op]["exit_code"] = code

    def receipt(self, op):
        result = self.results.get(c.identifier(op))
        if not result or result["exit_code"] != 0:
            raise ValueError("Native hibernation request has not completed")
        return dict(result)

    def close(self):
        self.closed.set()
        self.sock.close()
        self.thread.join(timeout=5)
