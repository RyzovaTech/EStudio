"""E3A local durable artifact bridge, not an engine adapter or security sandbox."""
from contextlib import contextmanager
from dataclasses import dataclass
from hashlib import sha256
import json
from pathlib import Path
import re
import sqlite3
from uuid import uuid4

from .core import ContractError

MAX_BYTES = 32 * 1024 * 1024
MAX_INPUTS = 64
KINDS = {
    "pcb": "kicad", "schematic": "kicad", "step": "kicad",
    "enclosure": "freecad", "netlist": "kicad",
    "simulation": "ngspice", "firmware": "platformio", "spice-deck": "estudio",
    "firmware-source": "estudio", "firmware-hex": "platformio", "firmware-bundle": "estudio",
    "design-review": "estudio", "workflow-review": "estudio",
    "kicad-project": "kicad", "electrical-report": "estudio",
    "interface-review": "estudio", "interface-result": "estudio",
    "fabrication-bundle": "estudio", "assembly-bundle": "estudio", "mechanical-bundle": "estudio", "manufacturing-bundle": "estudio",
    "readiness-report": "estudio", "manufacturing-evidence": "estudio",
}
ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,95}\Z")


def identity(value):
    if not isinstance(value, str) or not ID.fullmatch(value) or value in {".", ".."}:
        raise ContractError("invalid artifact identity")
    return value


def revision(value, minimum=0):
    if type(value) is not int or not minimum <= value < 2**63-1:
        raise ContractError("invalid revision")
    return value


def encode(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"))


def digest(data):
    return sha256(data).hexdigest()


@dataclass(frozen=True)
class Receipt:
    tx: str
    approval: str
    artifact: str
    kind: str
    expected: int
    digest: str


class Bridge:
    """One trusted local project per database. Explicit stage and approval.

    SQLite is the atomic boundary: immutable bytes, revision and transaction
    acknowledgement commit together. No writes to native working documents.
    Each thread/process must open its own Bridge connection.
    """
    def __init__(self, database):
        self.db = sqlite3.connect(Path(database), timeout=10, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        try:
            self.db.execute("PRAGMA foreign_keys=ON")
            self.db.execute("PRAGMA busy_timeout=10000")
            if self.db.execute("PRAGMA journal_mode=WAL").fetchone()[0] != "wal":
                raise ContractError("WAL unavailable; use a supported local filesystem")
            self.db.execute("PRAGMA synchronous=FULL")
            with self.atomic():
                version = self.db.execute("PRAGMA user_version").fetchone()[0]
                if version not in (0, 1):
                    raise ContractError("unsupported bridge schema")
                self.db.execute("""CREATE TABLE IF NOT EXISTS revisions(
                    artifact TEXT NOT NULL, rev INTEGER NOT NULL, kind TEXT NOT NULL,
                    digest TEXT NOT NULL, inputs TEXT NOT NULL, data BLOB NOT NULL,
                    PRIMARY KEY(artifact,rev))""")
                self.db.execute("""CREATE TABLE IF NOT EXISTS transfers(
                    tx TEXT PRIMARY KEY, approval TEXT NOT NULL, artifact TEXT NOT NULL,
                    kind TEXT NOT NULL, expected INTEGER NOT NULL, digest TEXT NOT NULL,
                    inputs TEXT NOT NULL, data BLOB NOT NULL,
                    state TEXT NOT NULL CHECK(state IN ('staged','committed','cancelled')),
                    result_rev INTEGER,
                    FOREIGN KEY(artifact,result_rev) REFERENCES revisions(artifact,rev))""")
                self.db.execute("PRAGMA user_version=1")
        except BaseException:
            self.db.close()
            raise

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    @contextmanager
    def atomic(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.execute("COMMIT")
        except BaseException:
            if self.db.in_transaction:
                self.db.execute("ROLLBACK")
            raise

    def latest(self, key):
        return self.db.execute(
            "SELECT artifact,rev,kind,digest,inputs FROM revisions WHERE artifact=? ORDER BY rev DESC LIMIT 1",
            (key,)).fetchone()

    def dependencies(self, artifact, kind, expected, inputs):
        current = self.latest(artifact)
        if (current["rev"] if current else 0) != expected:
            raise ContractError("revision conflict")
        if current and current["kind"] != kind:
            raise ContractError("artifact type/owner conflict")
        if current:
            self.read(artifact, current["rev"])
        pending = list(inputs.items())
        seen = set()
        while pending:
            key, rev = pending.pop()
            if key == artifact:
                raise ContractError("dependency cycle")
            row = self.latest(key)
            if row is None or row["rev"] != rev:
                raise ContractError("missing or stale input: " + key)
            if (key, rev) not in seen:
                self.read(key, rev)
                seen.add((key, rev))
                pending.extend(json.loads(row["inputs"]).items())
        return current

    def stage(self, artifact, kind, engine, content, *, expected, inputs=None, on_stage=None):
        identity(artifact)
        revision(expected)
        if not isinstance(kind, str) or kind not in KINDS or KINDS[kind] != engine:
            raise ContractError("unknown type or wrong engine")
        if not isinstance(content, bytes) or not 0 < len(content) <= MAX_BYTES:
            raise ContractError("invalid or oversized payload")
        if inputs is None:
            inputs = {}
        if not isinstance(inputs, dict) or len(inputs) > MAX_INPUTS:
            raise ContractError("invalid dependency map")
        inputs = dict(inputs)
        for key, rev in inputs.items():
            identity(key)
            revision(rev, 1)
        tx = uuid4().hex
        checksum = digest(content)
        approval = digest(encode([1,tx,artifact,kind,expected,checksum,inputs]).encode())
        with self.atomic():
            self.dependencies(artifact, kind, expected, inputs)
            self.db.execute("INSERT INTO transfers VALUES(?,?,?,?,?,?,?,?, 'staged',NULL)",
                            (tx,approval,artifact,kind,expected,checksum,encode(inputs),content))
            if on_stage is not None:
                on_stage(self,tx)
            hook=getattr(self,'workspace_stage_hook',None)
            if hook is not None:
                hook(self,tx)
        return Receipt(tx,approval,artifact,kind,expected,checksum)

    def lookup(self, tx):
        row = self.db.execute("SELECT * FROM transfers WHERE tx=?", (identity(tx),)).fetchone()
        if row is None:
            raise ContractError("unknown transfer")
        return row

    def approve(self, tx, approval, *, on_approve=None):
        """Caller must obtain user approval for the exact receipt first."""
        with self.atomic():
            row = self.lookup(tx)
            inputs = json.loads(row["inputs"])
            calculated = digest(encode([1,tx,row["artifact"],row["kind"],row["expected"],
                                        row["digest"],inputs]).encode())
            if approval != row["approval"] or approval != calculated:
                raise ContractError("invalid approval receipt")
            if digest(row["data"]) != row["digest"]:
                raise ContractError("payload integrity failure")
            if row["state"] == "committed":
                # Replay is a historical acknowledgement, not a freshness claim.
                # Verify the original published revision instead of trusting its number.
                result = row["result_rev"]
                revision(result, 1)
                published = self.db.execute(
                    "SELECT kind,digest,inputs FROM revisions WHERE artifact=? AND rev=?",
                    (row["artifact"],result)).fetchone()
                if (result not in (row["expected"],row["expected"]+1)
                        or published is None or published["kind"]!=row["kind"]
                        or published["digest"]!=row["digest"] or published["inputs"]!=row["inputs"]
                        or self.read(row["artifact"],result)!=row["data"]):
                    raise ContractError("committed acknowledgement integrity failure")
                return result
            if row["state"] != "staged":
                raise ContractError("transfer not staged")
            current = self.dependencies(row["artifact"],row["kind"],row["expected"],inputs)
            if current and current["digest"] == row["digest"] and current["inputs"] == row["inputs"]:
                result = current["rev"]
            else:
                result = row["expected"] + 1
                self.db.execute("INSERT INTO revisions VALUES(?,?,?,?,?,?)",
                                (row["artifact"],result,row["kind"],row["digest"],row["inputs"],row["data"]))
            if on_approve is not None:
                on_approve(self,row,result)
            self.db.execute("UPDATE transfers SET state='committed',result_rev=? WHERE tx=?", (result,tx))
            return result

    def cancel(self, tx):
        with self.atomic():
            row = self.lookup(tx)
            if row["state"] == "committed":
                raise ContractError("already committed")
            self.db.execute("UPDATE transfers SET state='cancelled' WHERE tx=?", (tx,))

    def pending(self):
        return tuple(Receipt(r["tx"],r["approval"],r["artifact"],r["kind"],r["expected"],r["digest"])
                     for r in self.db.execute("SELECT tx,approval,artifact,kind,expected,digest FROM transfers WHERE state='staged' ORDER BY tx"))

    def read(self, artifact, rev):
        identity(artifact)
        revision(rev, 1)
        row = self.db.execute("SELECT data,digest FROM revisions WHERE artifact=? AND rev=?",
                              (artifact,rev)).fetchone()
        if row is None or digest(row["data"]) != row["digest"]:
            raise ContractError("missing or corrupt revision")
        return row["data"]
