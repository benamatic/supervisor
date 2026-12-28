"""Request-local transport for Supervisor identities. Never persist the lookup as authority."""
import re
import secrets

_DIGEST = re.compile(r"[0-9a-f]{64}")
_ID = re.compile(r"[0-9a-f]{32}|[0-9a-f]{40}|[0-9a-f]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}")
_HANDLE = re.compile(r"R[0-9a-f]{8}-[1-9][0-9]*")
_IDS = {"assignment_id", "parent_assignment_id", "project_id", "operation_id", "source_id",
        "measurement_id", "observation_id", "approved_check_id", "request_id", "tree_id",
        "run_id", "attempt_id", "intake_id", "candidate_id", "workspace_id", "commit"}
_MAPS = {"file_hashes", "source_hashes", "files"}
_HINT = (" Supervisor identity fields (including sha256, digest and target_key) use short references "
         "valid only for this request. Copy supplied references exactly. Never compute or invent IDs "
         "for existing records. Keep real product literals and assertions unchanged.")


def _identity(key):
    return key in _IDS or key in ("target_key", "cache_key", "sha256", "digest", "signature") or key.endswith(
        ("_sha256", "_digest", "_fingerprint"))


class References:
    def __init__(self, *, candidate_hash=None):
        self.prefix = "R" + secrets.token_hex(4) + "-"
        self.paths = {}
        self.forward = {}
        self.reverse = {}
        self.candidate_hash = candidate_hash
        self.hint = _HINT
        if candidate_hash:
            self.hint += (" For new candidate-relative files use null in sha256. Supervisor measures "
                          "the file and independently checks its evidence or artifact binding.")

    def _ref(self, value):
        if value not in self.forward:
            token = self.prefix + str(len(self.forward) + 1)
            self.forward[value] = token
            self.reverse[token] = value
        return self.forward[value]

    def encode(self, value, key=""):
        if isinstance(value, dict):
            return {k: self.encode(v, "sha256" if key in _MAPS and isinstance(v, str)
                                   and _DIGEST.fullmatch(v) else k) for k, v in value.items()}
        if isinstance(value, list):
            return [self.encode(item, key) for item in value]
        if key == "path" and isinstance(value, str) and value in self.paths:
            return self.paths[value]
        if key in ("id", "approved_check_id") and isinstance(value, str) and re.fullmatch(
                r"protected:[0-9a-f]{64}", value):
            return self._ref(value)
        if isinstance(value, str) and _identity(key) and _ID.fullmatch(value):
            return self._ref(value)
        return value

    def schema(self, node, key=""):
        """Project only transport constraints. The original schema still validates the restored result."""
        out = dict(node)
        if "properties" in node:
            out["properties"] = {k: self.schema(v, k) for k, v in node["properties"].items()}
        if "items" in node:
            out["items"] = self.schema(node["items"], key)
        if "anyOf" in node:
            out["anyOf"] = [self.schema(v, key) for v in node["anyOf"]]
        if _identity(key):
            for field in ("enum", "const"):
                if field in node:
                    out[field] = self.encode(node[field], key)
            if node.get("pattern") == "^[0-9a-f]{64}$":
                out["pattern"] = "^" + self.prefix + "[1-9][0-9]*$"
                if key == "sha256" and self.candidate_hash:
                    return {"anyOf": [out, {"type": "null"}]}
        return out

    def restore_assignment(self, assignment, wire):
        """Recover request-local identities after JSON storage reordered object keys."""
        pinned = dict(self.reverse)
        expected = self.encode(assignment)
        tokens = set(self.reverse)
        restored = {}
        def pair(left, right):
            if isinstance(left, dict) and isinstance(right, dict) and left.keys() == right.keys():
                for key, child in left.items():
                    pair(child, right[key])
            elif isinstance(left, list) and isinstance(right, list) and len(left) == len(right):
                for a, b in zip(left, right):
                    pair(a, b)
            elif isinstance(left, str) and left in tokens and isinstance(right, str) and right in tokens:
                value = self.reverse[left]
                if restored.setdefault(right, value) != value:
                    raise ValueError("Inconsistent assignment reference")
            elif left != right:
                raise ValueError("Retained assignment changed")
        pair(expected, wire)
        if (set(restored) != tokens or len(set(restored.values())) != len(tokens)
                or any(restored.get(key) != value for key, value in pinned.items())):
            raise ValueError("Incomplete assignment reference binding")
        self.reverse = restored
        self.forward = {value: token for token, value in restored.items()}
        if self.encode(assignment) != wire:
            raise ValueError("Retained assignment binding differs")

    def decode(self, value, key=""):
        if isinstance(value, dict):
            result = {k: self.decode(v, k) for k, v in value.items()}
            if self.candidate_hash and "sha256" in result and result["sha256"] is None:
                result["sha256"] = self.candidate_hash(result.get("path"))
            return result
        if isinstance(value, list):
            return [self.decode(item, key) for item in value]
        if isinstance(value, str) and _identity(key):
            if value in self.reverse:
                resolved = self.reverse[value]
                if key not in _IDS and not _DIGEST.fullmatch(resolved):
                    raise ValueError("Wrong agent reference type for " + key)
                return resolved
            if (_ID.fullmatch(value) or _HANDLE.fullmatch(value) or
                    (key == "approved_check_id" and value.startswith("protected:")) or
                    (key not in _IDS and not (key == "target_key" and value == "any"))):
                raise ValueError("Unknown or stale agent reference for " + key)
        return value
