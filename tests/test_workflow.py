import tempfile
import unittest
from pathlib import Path
from estudio.bridge import Bridge, KINDS
from estudio.core import ContractError
from estudio.workflow import DesignReview, GRAPH, status, stage_review, read_current_review


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.b=Bridge(Path(t.name)/"p.sqlite")
        self.addCleanup(self.b.close)
        self.mapping={k:k for k in GRAPH}
        self.review=DesignReview(1,40,10,1000,1000)

    def put(self,role,data,expected=0,inputs=None):
        kind,deps=GRAPH[role]
        r=self.b.stage(role,kind,KINDS[kind],data,expected=expected,
                       inputs={k:self.b.latest(k)["rev"] for k in deps} if inputs is None else inputs)
        return self.b.approve(r.tx,r.approval)

    def populate(self,wrong=False):
        # Synthetic graph bytes: these tests do not prove native engine execution.
        canonical={"design":self.review.payload(),"board":self.review.board(),
                   "circuit":self.review.circuit().deck(),"source":self.review.firmware().source()}
        for role in GRAPH:
            self.put(role,canonical.get(role,role.encode()),inputs={} if wrong and role=="wave" else None)

    def test_approval_and_stale(self):
        self.assertEqual(status(self.b,self.mapping,self.review)["state"],"missing")
        self.populate()
        self.assertEqual(status(self.b,self.mapping,self.review)["state"],"current")
        r=stage_review(self.b,self.mapping,"report",0,review=self.review)
        with self.assertRaises(ContractError):
            read_current_review(self.b,self.mapping,"report",1,r.digest,review=self.review)
        self.b.approve(r.tx,r.approval)
        self.assertTrue(read_current_review(self.b,self.mapping,"report",1,r.digest,review=self.review))
        self.put("design",DesignReview(2,50,5,2200,2200).payload(),1)
        with self.assertRaises(ContractError):
            read_current_review(self.b,self.mapping,"report",1,r.digest,review=self.review)

    def test_wrong_lineage(self):
        self.populate(wrong=True)
        self.assertEqual(status(self.b,self.mapping,self.review)["state"],"wrong-lineage")
        with self.assertRaises(ContractError):
            stage_review(self.b,self.mapping,"report",0,review=self.review)

    def test_wrong_canonical_design_and_duplicate_mapping(self):
        self.populate()
        self.assertEqual(status(self.b,self.mapping,DesignReview(2,50,5,2200,2200))["state"],"wrong-design")
        with self.assertRaises(ContractError):
            status(self.b,dict(self.mapping,source="design"),self.review)

    def test_integrity_and_approval_race(self):
        self.populate()
        r=stage_review(self.b,self.mapping,"report",0,review=self.review)
        self.put("design",DesignReview(2,50,5,2200,2200).payload(),1)
        with self.assertRaises(ContractError):
            self.b.approve(r.tx,r.approval)

    def test_invalid_design(self):
        for args in ((1,True,10,1000,1000),(0,40,10,1000,1000),(1,40,0,1000,1000)):
            with self.subTest(args=args),self.assertRaises(ContractError):
                DesignReview(*args)
