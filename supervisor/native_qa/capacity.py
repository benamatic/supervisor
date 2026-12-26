"""Per-user host capacity shared by project, build and installation managers."""
from contextlib import contextmanager
import os
from pathlib import Path
import sqlite3
import time


@contextmanager
def database():
    root = Path(os.environ.get("SUPERVISOR_NATIVE_CAPACITY_DIR",
                               str(Path.home() / ".supervisor" / "native-capacity"))).resolve()
    root.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(root / "capacity.sqlite", timeout=10)
    try:
        db.execute("""CREATE TABLE IF NOT EXISTS reservations
                   (id TEXT PRIMARY KEY, owner TEXT NOT NULL, memory INTEGER NOT NULL,
                    expires REAL NOT NULL)""")
        yield db
        db.commit()
    except BaseException:
        db.rollback()
        raise
    finally:
        db.close()


def reserve(identity, owner, memory, expires):
    # Expired reservations remain charged until the owning manager cleans up.
    # This prevents a timed-out VM from silently overcommitting the host.
    maximum = int(os.environ.get("SUPERVISOR_NATIVE_MAX_ACTIVE", "2"))
    budget = int(os.environ.get("SUPERVISOR_NATIVE_MAX_MEMORY_MB", "8192"))
    if maximum < 1 or budget < 256 or expires <= time.time():
        raise ValueError("Invalid host native capacity")
    with database() as db:
        db.execute("BEGIN IMMEDIATE")
        count, used = db.execute("SELECT count(*), coalesce(sum(memory),0) FROM reservations").fetchone()
        if count >= maximum or used + memory > budget:
            raise ValueError("Shared host native capacity exhausted")
        db.execute("INSERT INTO reservations VALUES (?,?,?,?)", (identity, str(owner), memory, expires))


def release(identity, owner):
    with database() as db:
        db.execute("DELETE FROM reservations WHERE id=? AND owner=?", (identity, str(owner)))


def renew(identity, owner, expires):
    if not time.time() < expires <= time.time() + 3600:
        raise ValueError("Invalid native renewal deadline")
    with database() as db:
        if db.execute("UPDATE reservations SET expires=? WHERE id=? AND owner=?",
                      (expires, identity, str(owner))).rowcount != 1:
            raise ValueError("Native reservation missing")


def owned(owner):
    with database() as db:
        return [row[0] for row in db.execute("SELECT id FROM reservations WHERE owner=?", (str(owner),))]


def exclusive(identity, owner):
    """A recovery stage requires this lease to be the only registered VM."""
    with database() as db:
        return db.execute("SELECT id,owner FROM reservations").fetchall() == [(identity, str(owner))]
