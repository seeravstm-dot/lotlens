import csv
import json
from pathlib import Path
import sqlite3
import subprocess
import sys
import tempfile
import unittest

from lotlens.core import Lot, Store
from lotlens.demo import SOURCE, build, expected
from lotlens.report import render


class TraceTests(unittest.TestCase):
    def setUp(self):
        self.s = Store(":memory:")
        self.addCleanup(self.s.close)

    def test_diamond_counts_once_and_witness_is_valid(self):
        a = Lot("source", "component", "purchase")
        b = Lot("b", "batch", "split")
        c = Lot("c", "batch", "split")
        d = Lot("d", "batch", "merge")
        e = Lot("unit", "unit", "assembly", "stock")
        links = [("source","b"),("source","c"),("b","d"),("c","d"),("d","unit")]
        self.s.import_graph([a,b,c,d,e],links)
        report = self.s.scope("source")
        self.assertEqual(report["groups"]["confirmed"], {"shipped":0,"stock":1})
        w = report["evidence"]["confirmed"][0]["witness"]
        self.assertEqual(w, ["source","b","d","unit"])
        self.assertTrue(set(zip(w,w[1:])).issubset(links))
        self.assertEqual(self.s.upstream("unit")["purchases"][0]["witness"],w)

    def test_cycle_rejected_and_rolled_back(self):
        a = Lot("a", "batch", "rework")
        b = Lot("b", "batch", "rework")
        with self.assertRaisesRegex(ValueError, "acyclic"):
            self.s.import_graph([a,b],[("a","b"),("b","a")])
        self.assertEqual(0,self.s.db.execute("SELECT COUNT(*) FROM lots").fetchone()[0])

    def test_dangling_parent_rolls_back(self):
        a = Lot("a", "unit", "assembly", "stock")
        with self.assertRaises(sqlite3.IntegrityError):
            self.s.import_graph([a],[("not-imported","a")])
        self.assertEqual(0,self.s.db.execute("SELECT COUNT(*) FROM lots").fetchone()[0])

    def test_unknown_overlap_counts_as_confirmed(self):
        a = Lot("a", "component", "purchase")
        x = Lot("x", "component", "external", incomplete=True)
        b = Lot("b", "unit", "assembly", "shipped")
        c = Lot("c", "unit", "assembly", "stock")
        self.s.import_graph([a,x,b,c],[("a","b"),("x","b"),("x","c")])
        report = self.s.scope("a")
        self.assertEqual(report["groups"]["confirmed"]["shipped"],1)
        self.assertEqual(report["groups"]["unknown"]["stock"],1)
        self.assertEqual(report["groups"]["unknown"]["shipped"],0)
        self.assertEqual(report["evidence"]["unknown"][0]["witness"],["x","c"])
        self.assertEqual(self.s.upstream("b")["incomplete_lots"],["x"])

    def test_unmarked_missing_input_rejected(self):
        a = Lot("a", "unit", "assembly", "stock")
        with self.assertRaisesRegex(ValueError, "no known parents"):
            self.s.import_graph([a],[])

    def test_unreconciled_external_source_requires_marker(self):
        with self.assertRaisesRegex(ValueError, "incomplete ancestry"):
            self.s.import_graph([Lot("x","component","external")],[])

    def test_preserves_first_import_if_reimport_attempted(self):
        a = Lot("a","component","purchase")
        self.s.import_graph([a],[])
        with self.assertRaisesRegex(ValueError,"not empty"):
            self.s.import_graph([Lot("b","component","purchase")],[])
        self.assertEqual([("a",)],self.s.db.execute("SELECT id FROM lots").fetchall())

    def test_report_escapes_unsafe_identifiers(self):
        a = Lot("<script>boom</script>","component","purchase")
        b = Lot("b","unit","assembly","stock")
        self.s.import_graph([a,b],[(a.id,b.id)])
        result = render(self.s.scope(a.id))
        self.assertIn("&lt;script&gt;boom&lt;/script&gt;", result)
        self.assertNotIn("<script>boom</script>", result)

    def test_synthetic_boundary_conditions_against_oracle(self):
        lots, edges = build(23, 6)
        self.s.import_graph(lots,edges)
        self.assertEqual(expected(23,6),self.s.scope(SOURCE)["groups"])
        reverse = self.s.upstream("LINE-0000/UNIT-B-0000")
        self.assertEqual(3,reverse["purchase_count"])
        self.assertIn(SOURCE,{p["lot"] for p in reverse["purchases"]})

    def test_unknown_source_does_not_return_empty_scope(self):
        with self.assertRaises(KeyError):
            self.s.scope("does-not-exist")


class EntryPointTests(unittest.TestCase):
    def test_demo_scope_upstream_and_dashboard(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/"case.sqlite3"
            out = Path(folder)/"report.html"
            base = [sys.executable,"-m","lotlens","--db",str(db)]
            demo = subprocess.run(base+["demo","--html",str(out)], check=True,
                                  text=True,capture_output=True,encoding="utf-8")
            payload = json.loads(demo.stdout)
            self.assertEqual(expected(11,10),payload["groups"])
            self.assertIn('Из чего собран экземпляр', out.read_text(encoding="utf-8"))
            self.assertIn('<details>', out.read_text(encoding="utf-8"))
            witness = payload["evidence"]["confirmed"][0]
            call = subprocess.run(base+["upstream",witness["unit"]], check=True,
                                  text=True,capture_output=True,encoding="utf-8")
            self.assertIn(SOURCE,call.stdout)
            meta = subprocess.run(base+["scope","not-an-id"],text=True,capture_output=True)
            self.assertEqual(2,meta.returncode)

    def test_csv_full_export_ignores_sample_limit(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/"case.sqlite3"
            path = Path(folder)/"scope.csv"
            base = [sys.executable,"-m","lotlens","--db",str(db)]
            subprocess.run(base+["demo"], check=True, capture_output=True)
            subprocess.run(base+["scope",SOURCE,"--sample","0","--csv",str(path)],
                           check=True,capture_output=True)
            with path.open(encoding="utf-8-sig") as file:
                out = list(csv.DictReader(file))
            self.assertEqual(440,len(out))
            self.assertEqual(20,sum(r["bucket"]=="confirmed" for r in out))
            self.assertTrue(all(r["witness"] for r in out if r["bucket"]=="confirmed"))

    def test_documented_import(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder)/"input.sqlite3"
            base = [sys.executable,"-m","lotlens","--db",str(db)]
            r = subprocess.run(base+["import","examples/mini-case.json"],check=True,capture_output=True)
            self.assertEqual({"imported":5,"edges":3},json.loads(r.stdout))
            r = subprocess.run(base+["scope","CAP-bad"],check=True,capture_output=True)
            self.assertEqual({"shipped":1,"stock":0},json.loads(r.stdout)["groups"]["confirmed"])

if __name__ == "__main__":
    unittest.main()
