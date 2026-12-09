import tempfile
from pathlib import Path
import unittest

from estudio.bridge import Bridge
from estudio.core import ContractError
from estudio.native_link import GeometryReview, NativeLink, link_status


class LiveLinkContractTests(unittest.TestCase):
    def setUp(self):
        tmp=tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.b=Bridge(Path(tmp.name)/"test.sqlite")
        self.addCleanup(self.b.close)

    def put(self,key,kind,engine,data,expected=0,inputs=None):
        r=self.b.stage(key,kind,engine,data,expected=expected,inputs=inputs)
        return self.b.approve(r.tx,r.approval),r.digest

    def test_status_lifecycle(self):
        self.assertEqual(link_status(self.b,"board","step","model")["state"],"missing")
        self.put("board","pcb","kicad",b"v1")
        self.put("step","step","kicad",b"s1",inputs={"board":1})
        self.put("model","enclosure","freecad",b"m1",inputs={"step":1})
        self.assertEqual(link_status(self.b,"board","step","model")["state"],"current")
        self.put("board","pcb","kicad",b"v2",1)
        self.assertEqual(link_status(self.b,"board","step","model")["state"],"stale")
        self.put("step","step","kicad",b"s2",1,{"board":2})
        self.assertEqual(link_status(self.b,"board","step","model")["state"],"stale")
        self.put("model","enclosure","freecad",b"m2",1,{"step":2})
        self.assertEqual(link_status(self.b,"board","step","model"),{"state":"current","revisions":{"board":2,"step":2,"model":2}})

    def test_wrong_lineage(self):
        self.put("board","pcb","kicad",b"b")
        self.put("other","pcb","kicad",b"o")
        self.put("step","step","kicad",b"s",inputs={"other":1})
        self.put("model","enclosure","freecad",b"m",inputs={"step":1})
        self.assertEqual(link_status(self.b,"board","step","model")["state"],"wrong-lineage")

    def test_preflight_exact_source(self):
        rev,sha=self.put("board","pcb","kicad",b"b")
        NativeLink.preflight(self.b,"board",rev,sha,"pcb","step","step",0)
        with self.assertRaises(ContractError):
            NativeLink.preflight(self.b,"board",rev,"wrong","pcb","step","step",0)
        self.put("board","pcb","kicad",b"v2",1)
        with self.assertRaises(ContractError):
            NativeLink.preflight(self.b,"board",rev,sha,"pcb","step","step",0)

    def test_geometry_review(self):
        self.assertEqual(GeometryReview((0,40,-25,0),1.6,2).clearance,2)
        for args in [((0,0,-25,0),1.6,2),((0,40,-25,0),float("nan"),2),
                     ((0,40,-25,0),1.6,0),((0,True,-25,0),1.6,2)]:
            with self.subTest(args=args),self.assertRaises(ContractError):
                GeometryReview(*args)
