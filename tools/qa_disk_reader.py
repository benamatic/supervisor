"""Private read-only disk inspection worker.

Optional third-party readers run out of process and are never installed into the
live Supervisor runtime. Only explicit files under the assigned guest data
scope are observable. No guest code is run.
"""
from contextlib import ExitStack, closing
import hashlib
import json
from pathlib import Path, PurePosixPath
import re
import sqlite3
import sys
import tempfile

MAX_FILE = 8 * 1024 * 1024


def safe_parts(path):
    parts = PurePosixPath(path).parts
    if not parts or any(not re.fullmatch(r"[A-Za-z0-9_. -]{1,100}", part)
                        or part in (".", "..") for part in parts):
        raise ValueError("Expected a bounded relative guest data path")
    return parts


def child(record, parts):
    for part in parts:
        entry = record.listdir(dereference=False, ignore_dos=True)
        names = [name for name in entry if name.casefold() == part.casefold()]
        if len(names) != 1:
            raise FileNotFoundError(part)
        record = entry[names[0]].dereference()
        if record.is_reparse_point():
            raise ValueError("Guest reparse point is outside file observation")
    return record


def get_data(root, parts):
    record = child(root, parts)
    if record.is_dir() or record.size() > MAX_FILE:
        raise ValueError("Guest file exceeds observation scope")
    with record.open() as stream:
        data = stream.read(MAX_FILE+1)
    if len(data) > MAX_FILE or len(data) != record.size():
        raise ValueError("Incomplete guest file")
    return data


def sqlite_rows(data, wal, table, columns):
    identifiers = [table, *columns]
    if not columns or len(columns)>16 or any(not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]{0,63}", v)
                                             for v in identifiers):
        raise ValueError("Expected explicit bounded SQLite identifiers")
    with tempfile.TemporaryDirectory(prefix="sqa-db-") as temp:
        path=Path(temp)/"snapshot.sqlite"
        path.write_bytes(data)
        if wal is not None:
            path.with_name(path.name+"-wal").write_bytes(wal)
        with closing(sqlite3.connect(path.as_uri()+"?mode=ro", uri=True)) as db:
            db.enable_load_extension(False)
            db.execute("PRAGMA query_only=ON")
            db.execute("PRAGMA trusted_schema=OFF")
            # The guest database may contain views or schema expressions. Only
            # ordinary reads of the selected table are allowed.
            def authorize(action, name, column, database, source):
                if action==sqlite3.SQLITE_SELECT and not source:
                    return sqlite3.SQLITE_OK
                if action==sqlite3.SQLITE_READ and database=="main" and name==table and not source:
                    return sqlite3.SQLITE_OK
                return sqlite3.SQLITE_DENY
            db.set_authorizer(authorize)
            quoted = ",".join('"'+v+'"' for v in columns)
            rows = db.execute('SELECT '+quoted+' FROM "'+table+'" LIMIT 1025').fetchall()
            if len(rows)>1024:
                raise ValueError("SQLite result exceeds row budget")
            if any(isinstance(value, bytes) or isinstance(value,str) and len(value)>4096
                   for row in rows for value in row):
                raise ValueError("SQLite value exceeds observation scope")
            return rows


def inspect(request):
    from dissect.hypervisor.disk.qcow2 import QCow2
    from dissect.volume.disk.disk import Disk
    from dissect.ntfs import NTFS
    with ExitStack() as resources:
        backing = None
        # Explicit, host-validated chain. Never follow a guest-chosen host path.
        for name in reversed(request["chain"]):
            raw=resources.enter_context(Path(name).open("rb"))
            disk=QCow2(raw, backing_file=backing)
            if disk.needs_data_file:
                raise ValueError("External guest data file unsupported")
            backing=disk.open()
        roots=[]
        for partition in Disk(backing).partitions:
            try:
                fs=NTFS(partition.open())
            except (ValueError, OSError, EOFError):
                continue
            except Exception as exc:
                if type(exc).__name__=="Error" and "NTFS magic" in str(exc):
                    continue
                raise
            try:
                root=child(fs.mft.get(5), safe_parts(request["scope"]))
            except FileNotFoundError:
                continue
            roots.append(root)
        if len(roots)!=1:
            raise ValueError("Assigned guest data scope missing or ambiguous")
        root=roots[0]
        parts=safe_parts(request["path"])
        try:
            data=get_data(root,parts)
        except FileNotFoundError:
            return {"exists":False}
        result={"exists":True,"bytes":len(data),"sha256":hashlib.sha256(data).hexdigest()}
        if request.get("table"):
            try:
                wal=get_data(root,(*parts[:-1],parts[-1]+"-wal"))
            except FileNotFoundError:
                wal=None
            result.update(rows=sqlite_rows(data,wal,request["table"],request["columns"]),
                          wal_sha256=hashlib.sha256(wal).hexdigest() if wal is not None else None)
        return result


if __name__=="__main__":
    sys.path.insert(0, sys.argv[1])
    try:
        print(json.dumps(inspect(json.load(sys.stdin)), ensure_ascii=False, allow_nan=False))
    except Exception as exc:
        print(json.dumps({"error":type(exc).__name__+": "+str(exc)[:300]}))
        sys.exit(1)
