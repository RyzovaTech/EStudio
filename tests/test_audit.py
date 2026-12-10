import tempfile
import unittest
from pathlib import Path
from estudio.bridge import Bridge
from estudio.audit import audit_database

class ProjectAuditTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.path=Path(t.name)/"project.sqlite"
        self.b=Bridge(self.path)
        self.addCleanup(self.b.close)

    def put(self,key,kind,owner,raw,expected=0,inputs=None):
        r=self.b.stage(key,kind,owner,raw,expected=expected,inputs=inputs)
        self.b.approve(r.tx,r.approval)
        return r

    def test_normal_staleness_and_history(self):
        self.put("board","pcb","kicad",b"first")
        self.put("case","enclosure","freecad",b"case",inputs={"board":1})
        self.b.stage("sim","simulation","ngspice",b"sim",expected=0,inputs={"case":1})
        self.put("board","pcb","kicad",b"second",expected=1)
        before=tuple(self.b.pending())
        report=audit_database(self.path)
        self.assertTrue(report["ok"])
        self.assertEqual(report["revisions"],3)
        self.assertEqual(report["stale_current"],["case"])
        self.assertEqual(report["stale_pending"],1)
        self.assertEqual(tuple(self.b.pending()),before)

    def test_corrupted_revision_and_transfer(self):
        r=self.put("board","pcb","kicad",b"first")
        self.b.db.execute("UPDATE revisions SET data=?",(b"bad",))
        self.b.db.execute("UPDATE transfers SET approval='bad' WHERE tx=?",(r.tx,))
        report=audit_database(self.path)
        self.assertFalse(report["ok"])
        self.assertGreaterEqual(report["error_count"],2)

    def test_missing_committed_receipt(self):
        r=self.put("board","pcb","kicad",b"first")
        self.b.db.execute("DELETE FROM transfers WHERE tx=?",(r.tx,))
        report=audit_database(self.path)
        self.assertFalse(report["ok"])
        self.assertIn("missing committed approval receipt",[e["error"] for e in report["errors"]])

    def test_cancelled_and_deduplicated_receipts(self):
        self.put("board","pcb","kicad",b"first")
        self.put("board","pcb","kicad",b"first",expected=1)
        r=self.b.stage("board","pcb","kicad",b"second",expected=1)
        self.b.cancel(r.tx)
        report=audit_database(self.path)
        self.assertTrue(report["ok"])
        self.assertEqual(report["revisions"],1)
        self.assertEqual(report["transfers"],{"committed":2,"staged":0,"cancelled":1})
