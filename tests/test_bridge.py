import sqlite3
import tempfile
import unittest
from pathlib import Path
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from estudio.bridge import Bridge, MAX_BYTES
from estudio.core import ContractError


class DurableBridgeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.path = Path(self.tmp.name) / "project.sqlite"
        self.b = Bridge(self.path)
        self.addCleanup(self.b.close)

    def stage(self, content=b"board", expected=0):
        return self.b.stage("board","pcb","kicad",content,expected=expected)

    def publish(self, receipt):
        return self.b.approve(receipt.tx,receipt.approval)

    def test_persist_and_exact_replay(self):
        r = self.stage()
        with Bridge(self.path) as restarted:
            self.assertEqual(restarted.pending(),(r,))
            self.assertEqual(restarted.approve(r.tx,r.approval),1)
        self.assertEqual(self.publish(r),1)
        self.assertEqual(self.b.read("board",1),b"board")
        self.assertEqual(self.b.pending(),())

    def test_explicit_approval_and_cancel(self):
        r = self.stage()
        with self.assertRaises(ContractError):
            self.b.approve(r.tx,"wrong")
        with self.assertRaises(ContractError):
            self.b.read("board",1)
        self.b.cancel(r.tx)
        with self.assertRaises(ContractError):
            self.publish(r)
        self.assertEqual(self.b.pending(),())

    def test_immutable_revisions(self):
        self.publish(self.stage())
        self.assertEqual(self.publish(self.stage(b"updated",1)),2)
        self.assertEqual(self.b.read("board",1),b"board")
        self.assertEqual(self.b.read("board",2),b"updated")
        self.assertEqual(self.publish(self.stage(b"updated",2)),2)

    def test_stale_approval_after_source_change(self):
        self.publish(self.stage())
        r = self.b.stage("case","enclosure","freecad",b"case",expected=0,inputs={"board":1})
        self.publish(self.stage(b"updated",1))
        with self.assertRaises(ContractError):
            self.publish(r)
        self.assertIn(r,self.b.pending())

    def test_transitive_stale_and_cycle(self):
        self.publish(self.stage())
        case = self.b.stage("case","enclosure","freecad",b"case",expected=0,inputs={"board":1})
        self.publish(case)
        with self.assertRaises(ContractError):
            self.b.stage("board","pcb","kicad",b"cycle",expected=1,inputs={"case":1})
        self.publish(self.stage(b"updated",1))
        with self.assertRaises(ContractError):
            self.b.stage("sim","simulation","ngspice",b"sim",expected=0,inputs={"case":1})

    def test_atomic_rollback_and_retry(self):
        r = self.stage()
        self.b.db.execute("""CREATE TRIGGER interrupt_commit BEFORE UPDATE ON transfers
                           BEGIN SELECT RAISE(ABORT,'injected'); END""")
        with self.assertRaises(sqlite3.IntegrityError):
            self.publish(r)
        with Bridge(self.path) as restarted:
            self.assertEqual(restarted.pending(),(r,))
            with self.assertRaises(ContractError):
                restarted.read("board",1)
        self.b.db.execute("DROP TRIGGER interrupt_commit")
        self.assertEqual(self.publish(r),1)

    def test_two_writers_one_wins(self):
        a,b = self.stage(b"A"),self.stage(b"B")
        barrier = Barrier(2)
        def approve(r):
            with Bridge(self.path) as other:
                barrier.wait(timeout=10)
                try:
                    return other.approve(r.tx,r.approval)
                except ContractError:
                    return "conflict"
        with ThreadPoolExecutor(max_workers=2) as pool:
            self.assertCountEqual(list(pool.map(approve,[a,b])),[1,"conflict"])
        self.assertIn(self.b.read("board",1),(b"A",b"B"))

    def test_tamper_rejected(self):
        r = self.stage()
        self.b.db.execute("UPDATE transfers SET data=? WHERE tx=?",(b"bad",r.tx))
        with self.assertRaises(ContractError):
            self.publish(r)

    def test_invalid_boundaries(self):
        for key,kind,engine,content,expected in [
            ("../board","pcb","kicad",b"x",0),("board","pcb","freecad",b"x",0),
            ("board","unknown","kicad",b"x",0),("board","pcb","kicad",b"",0),
            ("board","pcb","kicad",b"x"*(MAX_BYTES+1),0),("board","pcb","kicad",b"x",True)]:
            with self.subTest(key=key,kind=kind,expected=expected):
                with self.assertRaises(ContractError):
                    self.b.stage(key,kind,engine,content,expected=expected)
        self.assertEqual(self.b.pending(),())

    def test_project_isolation(self):
        self.publish(self.stage())
        with Bridge(Path(self.tmp.name)/"other.sqlite") as other:
            with self.assertRaises(ContractError):
                other.read("board",1)

    def test_actual_vendored_pcb_bytes(self):
        fixture = Path(__file__).resolve().parents[1]/"apps/kicad/demos/ecc83/ecc83-pp.kicad_pcb"
        data = fixture.read_bytes()
        self.assertIn(b"kicad_pcb",data)
        self.publish(self.stage(data))
        self.assertEqual(self.b.read("board",1),data)


    def test_corrupt_transitive_input_blocks_publication(self):
        self.publish(self.stage())
        r=self.b.stage("case","enclosure","freecad",b"case",expected=0,inputs={"board":1})
        self.publish(r)
        later=self.b.stage("sim","simulation","ngspice",b"sim",expected=0,inputs={"case":1})
        self.b.db.execute("UPDATE revisions SET data=? WHERE artifact='board'",(b"corrupt",))
        with self.assertRaises(ContractError):
            self.publish(later)
        with self.assertRaises(ContractError):
            self.b.stage("another","simulation","ngspice",b"x",expected=0,inputs={"case":1})

    def test_committed_replay_verifies_published_bytes(self):
        r=self.stage()
        self.publish(r)
        self.publish(self.stage(b"updated",1))
        self.assertEqual(self.publish(r),1)
        self.b.db.execute("UPDATE revisions SET data=? WHERE artifact='board' AND rev=1",(b"bad",))
        with self.assertRaises(ContractError):
            self.publish(r)

    def test_corrupt_current_blocks_deduplication(self):
        self.publish(self.stage())
        self.b.db.execute("UPDATE revisions SET data=? WHERE artifact='board'",(b"bad",))
        with self.assertRaises(ContractError):
            self.stage(b"board",1)
