import argparse
import csv
import json
from pathlib import Path
import platform
import sqlite3
from tempfile import NamedTemporaryFile
from time import perf_counter

from .core import Lot, Store
from .demo import SOURCE, build, expected
from .report import render


def dump(data):
    return json.dumps(data, ensure_ascii=False, indent=2)


def export_scope(store, source, sample, path):
    if not path:
        return store.scope(source, sample)
    target = Path(path).resolve()
    if target.exists():
        raise ValueError("CSV destination already exists")
    temp_path = None
    def cell(value):
        # Spreadsheet formula handling is not part of CSV; avoid dangerous prefixes.
        return "'" + value if value.lstrip().startswith(("=", "+", "-", "@")) else value
    try:
        with NamedTemporaryFile("w", dir=target.parent, newline="", encoding="utf-8-sig", delete=False) as tmp:
            temp_path = Path(tmp.name)
            writer = csv.writer(tmp)
            writer.writerow(("bucket", "unit", "inventory", "witness"))
            result = store.scope(source, sample, emit=lambda key, row: writer.writerow((
                key, cell(row["unit"]), row["inventory"], cell(" -> ".join(row["witness"])))))
        temp_path.rename(target)
        return result
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def create(arguments):
    start = perf_counter()
    lots, edges = build(arguments.groups, arguments.units)
    built = perf_counter()
    with Store(arguments.db) as s:
        s.import_graph(lots, edges)
        imported = perf_counter()
        result = export_scope(s, SOURCE, 3 if arguments.command == "bench" else 12,
                              getattr(arguments,"csv",None))
        traced = perf_counter()
        if result["groups"] != expected(arguments.groups, arguments.units):
            raise RuntimeError("trace disagrees with arithmetic oracle")
        unit = result["evidence"]["confirmed"][0]["unit"]
        reverse = s.upstream(unit)
        upstream = perf_counter()
    if arguments.command == "bench":
        result["benchmark"] = {
            "dataset": "synthetic", "groups": arguments.groups,
            "units_per_line": arguments.units,
            "python": platform.python_version(), "sqlite": sqlite3.sqlite_version,
            "db_bytes": Path(arguments.db).stat().st_size if arguments.db != ":memory:" else None,
            "seconds": dict(zip(("generate", "import_validate", "forward_trace", "reverse_trace"),
                                [round(b-a, 6) for a,b in ((start,built),(built,imported),
                                 (imported,traced),(traced,upstream))])),
            "oracle_matches": True,
        }
    elif arguments.html:
        Path(arguments.html).write_text(render(result, reverse), encoding="utf-8")
    print(dump(result))


def main():
    p = argparse.ArgumentParser(prog="python -m lotlens")
    p.add_argument("--db", help="local SQLite path, or :memory: for demo/bench", required=True)
    sub = p.add_subparsers(dest="command", required=True)
    for mode,g,u in (("demo", 11, 10), ("bench", 250, 100)):
        sp = sub.add_parser(mode)
        sp.add_argument("--groups", type=int, default=g)
        sp.add_argument("--units", type=int, default=u)
        if mode=="demo":
            sp.add_argument("--html")
            sp.add_argument("--csv")
    inc = sub.add_parser("import")
    inc.add_argument("file", type=Path, help="JSON object with lots and edges")
    f = sub.add_parser("scope")
    f.add_argument("source")
    f.add_argument("--html")
    f.add_argument("--csv")
    f.add_argument("--sample", type=int, default=8)
    rev = sub.add_parser("upstream")
    rev.add_argument("lot")
    a = p.parse_args()
    try:
        db_path = Path(a.db).resolve()
        outputs = [Path(v).resolve() for v in (getattr(a,"html",None),getattr(a,"csv",None)) if v]
        if db_path in outputs or len(set(outputs)) != len(outputs):
            raise ValueError("database and report destinations must differ")
        if a.command in {"demo", "bench"}:
            create(a)
            return 0
        if a.command != "import" and not Path(a.db).is_file():
            raise ValueError("database not found; run demo or import first")
        with Store(a.db) as s:
            if a.command == "import":
                raw = json.loads(a.file.read_text(encoding="utf-8"))
                s.import_graph((Lot(**r) for r in raw["lots"]), raw["edges"])
                print(dump({"imported": len(raw["lots"]), "edges": len(raw["edges"])}))
            elif a.command == "scope":
                data = export_scope(s, a.source, a.sample, a.csv)
                if a.html:
                    Path(a.html).write_text(render(data), encoding="utf-8")
                print(dump(data))
            else:
                print(dump(s.upstream(a.lot)))
    except (ValueError, TypeError, KeyError, sqlite3.Error, OSError) as e:
        p.exit(2, f"lotlens: {e}\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
