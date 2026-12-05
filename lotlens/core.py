from collections import Counter, deque
from dataclasses import dataclass
from pathlib import Path
import sqlite3


@dataclass(frozen=True, slots=True)
class Lot:
    id: str
    kind: str
    op: str
    inventory: str = ""
    incomplete: bool = False


KINDS = {"component", "batch", "unit"}
OPERATIONS = {"purchase", "split", "merge", "assembly", "rework", "external"}
STATES = {"stock", "shipped"}
SCHEMA = """
CREATE TABLE IF NOT EXISTS lots(
  id TEXT PRIMARY KEY,
  kind TEXT NOT NULL,
  op TEXT NOT NULL,
  inventory TEXT NOT NULL,
  incomplete INTEGER NOT NULL CHECK(incomplete IN (0, 1))
) WITHOUT ROWID;
CREATE TABLE IF NOT EXISTS edges(
  parent TEXT REFERENCES lots(id),
  child TEXT REFERENCES lots(id),
  PRIMARY KEY(parent,child)
) WITHOUT ROWID;
CREATE INDEX IF NOT EXISTS edges_reverse ON edges(child,parent);
"""


class Store:
    def __init__(self, filename: Path | str):
        self.db = sqlite3.connect(filename, timeout=30)
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.close()

    def import_graph(self, lots, edges):
        """Validate and atomically replace an empty graph. No partial imports."""
        with self.db:
            self.db.execute("BEGIN IMMEDIATE")
            if self.db.execute("SELECT 1 FROM lots LIMIT 1").fetchone():
                raise ValueError("database is not empty; import into a new file")
            self.db.executemany(
                "INSERT INTO lots VALUES (?,?,?,?,?)", (self._validate(l) for l in lots)
            )
            self.db.executemany("INSERT INTO edges VALUES (?,?)", edges)
            self._validate_dag()

    @staticmethod
    def _validate(lot):
        if not isinstance(lot.id, str) or not lot.id.strip() or len(lot.id) > 120:
            raise ValueError("invalid lot ID")
        if lot.kind not in KINDS or lot.op not in OPERATIONS:
            raise ValueError(f"invalid kind or operation: {lot.id}")
        if type(lot.incomplete) is not bool:
            raise ValueError(f"invalid incomplete flag: {lot.id}")
        if (lot.inventory not in STATES if lot.kind == "unit" else lot.inventory != ""):
            raise ValueError(f"inventory state invalid: {lot.id}")
        if lot.op == "purchase" and lot.kind != "component":
            raise ValueError(f"purchase must be a component lot: {lot.id}")
        if lot.op == "external" and not lot.incomplete:
            raise ValueError(f"external lots must declare incomplete ancestry: {lot.id}")
        return (lot.id, lot.kind, lot.op, lot.inventory, lot.incomplete)

    def _validate_dag(self):
        missing = self.db.execute("""
            SELECT l.id FROM lots l LEFT JOIN edges e ON l.id=e.child
            WHERE e.child IS NULL AND l.op!='purchase' AND l.incomplete=0 LIMIT 1
        """).fetchone()
        if missing:
            raise ValueError(f"manufactured lot has no known parents or incomplete marker: {missing[0]}")
        wrong_purchase = self.db.execute("""
            SELECT l.id FROM lots l JOIN edges e ON l.id=e.child
            WHERE l.op='purchase' LIMIT 1
        """).fetchone()
        if wrong_purchase:
            raise ValueError(f"purchase cannot have parents: {wrong_purchase[0]}")
        degrees = dict(self.db.execute("""
            SELECT l.id,COUNT(e.parent) FROM lots l LEFT JOIN edges e ON l.id=e.child GROUP BY l.id
        """))
        forward = self._adjacency()
        queue = deque(k for k,n in degrees.items() if n == 0)
        visited = 0
        while queue:
            cur = queue.popleft()
            visited += 1
            for child in forward.get(cur, ()):
                degrees[child] -= 1
                if degrees[child] == 0:
                    queue.append(child)
        if visited != len(degrees):
            raise ValueError("genealogy must be acyclic; represent rework as a new lot ID")

    def _adjacency(self, reverse=False):
        result = {}
        query = ("SELECT child,parent FROM edges ORDER BY child,parent" if reverse
                 else "SELECT parent,child FROM edges ORDER BY parent,child")
        for key, value in self.db.execute(query):
            result.setdefault(key, []).append(value)
        return result

    @staticmethod
    def _witnesses(adj, roots):
        # BFS gives one deterministic shortest witness; does not enumerate paths.
        previous = {r: None for r in roots}
        queue = deque(roots)
        while queue:
            cur = queue.popleft()
            for child in adj.get(cur, ()):
                if child not in previous:
                    previous[child] = cur
                    queue.append(child)
        return previous

    @staticmethod
    def _path(previous, key):
        result = [key]
        while (key := previous[key]) is not None:
            result.append(key)
        return list(reversed(result))

    def scope(self, source, sample=20, emit=None):
        if sample < 0:
            raise ValueError("sample must be nonnegative")
        if not self.db.execute("SELECT 1 FROM lots WHERE id=?", (source,)).fetchone():
            raise KeyError(f"unknown source: {source}")
        adj = self._adjacency()
        impacted = self._witnesses(adj, [source])
        roots = [r[0] for r in self.db.execute("SELECT id FROM lots WHERE incomplete=1 ORDER BY id")]
        unknown = self._witnesses(adj, roots)
        counts = Counter()
        evidence = {"confirmed": [], "unknown": [], "not_linked": []}
        for unit, inventory in self.db.execute("SELECT id,inventory FROM lots WHERE kind='unit' ORDER BY id"):
            bucket = "confirmed" if unit in impacted else "unknown" if unit in unknown else "not_linked"
            counts[bucket, inventory] += 1
            include = len(evidence[bucket]) < sample
            if include or emit is not None:
                witness = (self._path(impacted, unit) if bucket == "confirmed"
                           else self._path(unknown, unit) if bucket == "unknown" else [])
                row = {"unit": unit, "inventory": inventory, "witness": witness}
                if include:
                    evidence[bucket].append(row)
                if emit is not None:
                    emit(bucket, row)
        groups = {k: {i: counts[k,i] for i in sorted(STATES)} for k in evidence}
        return {"source": source, "groups": groups, "evidence": evidence,
                "impacted_nodes": len(impacted),
                "graph": dict(zip(("lots", "edges"), self.db.execute(
                    "SELECT (SELECT COUNT(*) FROM lots),(SELECT COUNT(*) FROM edges)"
                ).fetchone()))}

    def upstream(self, unit, sample=20):
        row = self.db.execute("SELECT kind FROM lots WHERE id=?", (unit,)).fetchone()
        if not row:
            raise KeyError(f"unknown lot: {unit}")
        prev = self._witnesses(self._adjacency(reverse=True), [unit])
        nodes = {i: (op, incomplete) for i, op, incomplete in self.db.execute(
            "SELECT id,op,incomplete FROM lots") if i in prev}
        roots = sorted(k for k,(op,_) in nodes.items() if op == "purchase")
        unknown = sorted(k for k,(_,flag) in nodes.items() if flag)
        return {"lot": unit, "ancestors": len(prev)-1, "purchase_count": len(roots),
                "purchases": [{"lot": k, "witness": list(reversed(self._path(prev,k)))}
                              for k in roots[:sample]],
                "incomplete_lots": unknown[:sample], "incomplete_count": len(unknown)}
