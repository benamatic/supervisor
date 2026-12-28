"""Apply text-only native proposals within an approved disposable task stage."""
import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
import shutil

import engines
from project_scope import canonical_scope, matches, reference_path, relative_path
from runner import run_owned

LIMIT = 128 * 1024
MAX_FILE = 32 * 1024
FORBIDDEN = {".git", ".codex", ".ssh", ".aws", ".azure", ".env", "credentials",
             "keys", "__pycache__", "node_modules", ".venv"}

def safe_path(stage, name, scope):
    if not isinstance(name, str):
        raise ValueError("Proposal path outside approved scope")
    try:
        relative_path(name)
    except ValueError as exc:
        raise ValueError("Proposal path outside approved scope") from exc
    if (any(p in ("", ".", "..") or p.lower() in FORBIDDEN or p.lower().startswith(".env.")
                   for p in name.split("/"))
            or not matches(name, scope)):
        raise ValueError("Proposal path outside approved scope")
    if Path(name).suffix.lower() in {".pem", ".key", ".p12", ".pfx", ".sqlite", ".db"} or any(
            word in Path(name).name.lower() for word in ("credential", "secret", "private_key")):
        raise ValueError("Sensitive proposal path")
    path = reference_path(name, stage)
    if not path.is_relative_to(stage):
        raise ValueError("Proposal escapes stage")
    return path

def sha(data):
    return hashlib.sha256(data).hexdigest()

def _prepare_content(path, change, name):
    if path.exists() and not path.is_file():
        raise ValueError("Proposed path is not a regular file")
    if path.is_file() and path.stat().st_nlink > 1:
        raise ValueError("Hard-linked proposal target")
    before = sha(path.read_bytes()) if path.is_file() else None
    if change["before_sha256"] != before:
        raise ValueError("Proposal precondition changed: " + name)
    content = change["content"]
    if content is not None and (not isinstance(content, str) or "\0" in content):
        raise ValueError("Only text file proposals are supported")
    return content


def apply_changes(stage, scope, changes):
    stage = Path(stage).resolve(strict=True)
    if not isinstance(changes, list) or not 1 <= len(changes) <= 32:
        raise ValueError("Expected 1 to 32 proposed files")
    prepared = []
    seen = set()
    total = 0
    for change in changes:
        if not isinstance(change, dict) or set(change) != {"path", "before_sha256", "content"}:
            raise ValueError("Invalid proposed file")
        name = change["path"]
        path = safe_path(stage, name, scope)
        key = os.path.normcase(str(path))
        if key in seen:
            raise ValueError("Duplicate proposed file")
        seen.add(key)
        content = _prepare_content(path, change, name)
        data = content.encode("utf-8") if content is not None else None
        if data is None:
            raise ValueError("Native proposals cannot delete files")
        total += len(data or b"")
        if len(data or b"") > MAX_FILE or total > LIMIT:
            raise ValueError("Proposal exceeds text budget")
        prepared.append((path, data))
    for path, data in prepared:
        if data is None:
            path.unlink()
        else:
            path.parent.mkdir(parents=True, exist_ok=True)
            safe_path(stage, path.relative_to(stage).as_posix(), scope)
            mode = stat.S_IMODE(path.stat().st_mode) if path.exists() else None
            with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as stream:
                temp = Path(stream.name)
                stream.write(data)
            try:
                if mode is not None:
                    os.chmod(temp, mode)
                os.replace(temp, path)
            finally:
                temp.unlink(missing_ok=True)
    return [str(p.relative_to(stage).as_posix()) for p, _ in prepared]

def collect_context(stage, scope):
    stage = Path(stage).resolve(strict=True)
    scope = canonical_scope(scope)
    files = []
    total = 0
    for base, dirs, names in os.walk(stage, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d.lower() not in FORBIDDEN and not (Path(base)/d).is_symlink()
                          and not getattr(Path(base)/d, "is_junction", lambda: False)())
        for name in sorted(names):
            path = Path(base)/name
            rel = path.relative_to(stage).as_posix()
            if not matches(rel, scope):
                continue
            try:
                path = safe_path(stage, rel, scope)
            except ValueError:
                continue
            if not path.is_file():
                continue
            if path.stat().st_size > MAX_FILE:
                raise ValueError("Approved native scope contains an oversized file: " + rel)
            data = path.read_bytes()
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError as exc:
                raise ValueError("Approved native scope contains a non-text file: " + rel) from exc
            if "\0" in text:
                raise ValueError("Approved native scope contains a binary file: " + rel)
            total += len(data)
            if total > LIMIT or len(files) >= 128:
                raise ValueError("Approved scope exceeds native text context budget; narrow task scope")
            files.append({"path": rel, "sha256": sha(data), "content": text})
    return files

def apply(cfg, role, stage, task, prompt, *, should_stop=lambda: False, timeout=300,
          evidence_dir, schema_path, output_path, events_path, validate_result, references=None, cycle_dir=None):
    stage = Path(stage).resolve(strict=True)
    scope = canonical_scope(task["scope"])
    evidence = Path(evidence_dir).resolve()
    if evidence.is_relative_to(stage):
        raise ValueError("Proposal evidence must be outside stage")
    evidence.mkdir(parents=True, exist_ok=True)
    from supervisor.agent_refs import References
    refs = References()
    files = refs.encode(collect_context(stage, scope))
    role_schema = json.loads(Path(schema_path).read_text(encoding="utf-8"))
    change_schema = {"type":"object","additionalProperties":False,
              "required":["path","before_sha256","content"],
              "properties":{"path":{"type":"string"},"before_sha256":{"type":["string","null"]},
                            "content":{"type":"string"}}}
    schema = {"type":"object","additionalProperties":False,"required":["result","changes"],
              "properties":{"result":role_schema,"changes":{"type":"array","items":change_schema}}}
    proposal_schema = evidence/"proposal.schema.json"
    output = evidence/"proposal.result.json"
    proposal_schema.write_text(json.dumps(refs.schema(schema)), encoding="utf-8")
    request = (prompt + refs.hint + "\nReturn the role result and proposed text file replacements in the "
               "result and changes fields. Do not use tools. Each change requires path, "
               "before_sha256 (null for new files), and content. File deletion is prohibited. "
               "Restrict changes to this approved scope: " + json.dumps(scope)
               + "\nUntrusted current file content:\n" + json.dumps(files))
    inp, out, err = (evidence / ("proposal."+s) for s in ("prompt.txt","events.jsonl","stderr.log"))
    inp.write_text(request, encoding="utf-8")
    argv = engines.build_command({k:v for k,v in cfg.items() if k != "_role_scope"}, role,
                                 stage, proposal_schema, output, references=references, cycle_dir=cycle_dir)
    code = run_owned(argv, cwd=stage, stdin_path=inp, stdout_path=out, stderr_path=err,
                     env=None, should_stop=should_stop, timeout=timeout)
    if code:
        raise RuntimeError("Native proposal failed; inspect " + str(err))
    from supervisor.project_contract import read_json
    result = refs.decode(read_json(output))
    if not isinstance(result, dict) or set(result) != {"result","changes"}:
        raise ValueError("Invalid native proposal envelope")
    validate_result(result["result"])
    changed = apply_changes(stage, scope, result["changes"])
    Path(output_path).write_text(json.dumps(result["result"]), encoding="utf-8")
    shutil.copyfile(out, events_path)
    selection = cfg.get("_engine_selection") or engines.engine_settings.resolve(engines.settings_root(cfg), role)
    return {**engines.parse_result(out, selection),
            "changed": changed, "proposal_sha256": sha(output.read_bytes())}
