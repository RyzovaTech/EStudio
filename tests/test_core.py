import unittest
from estudio.core import Project, ContractError


class RevisionTests(unittest.TestCase):
    def setUp(self):
        self.p = Project()
        self.p.publish('board','kicad',b'v1',expected_revision=0)
        self.p.publish('case','freecad',b'case1',expected_revision=0,inputs={'board':1})
        self.p.publish('release','estudio',b'release1',expected_revision=0,inputs={'case':1})

    def test_current(self):
        self.assertEqual(self.p.release_blockers(('board','case','release')), ())

    def test_transitive_staleness(self):
        self.p.publish('board','kicad',b'v2',expected_revision=1)
        self.assertEqual(self.p.release_blockers(('board','case','release')), ('stale: case','stale: release'))

    def test_stale_input_rejected(self):
        self.p.publish('board','kicad',b'v2',expected_revision=1)
        with self.assertRaises(ContractError):
            self.p.publish('release','estudio',b'new',expected_revision=1,inputs={'case':1})
        self.assertEqual(self.p.artifacts['release'].revision,1)

    def test_recover(self):
        self.p.publish('board','kicad',b'v2',expected_revision=1)
        self.p.publish('case','freecad',b'case2',expected_revision=1,inputs={'board':2})
        self.assertTrue(self.p.stale('release'))
        self.p.publish('release','estudio',b'release2',expected_revision=1,inputs={'case':2})
        self.assertEqual(self.p.release_blockers(('board','case','release')),())

    def test_cycle(self):
        with self.assertRaises(ContractError):
            self.p.publish('board','kicad',b'v2',expected_revision=1,inputs={'release':1})
        self.assertFalse(self.p.stale('release'))

    def test_revision_conflict(self):
        with self.assertRaises(ContractError):
            self.p.publish('board','kicad',b'v2',expected_revision=0)

    def test_owner_conflict(self):
        with self.assertRaises(ContractError):
            self.p.publish('board','freecad',b'v2',expected_revision=1)

    def test_idempotent(self):
        self.assertEqual(self.p.publish('board','kicad',b'v1',expected_revision=1).revision,1)
        self.assertFalse(self.p.stale('release'))

    def test_missing_inputs(self):
        with self.assertRaises(ContractError):
            self.p.publish('new','other',b'x',expected_revision=0,inputs={'unknown':1})
        self.assertNotIn('new',self.p.artifacts)

    def test_invalid_revisions(self):
        with self.assertRaises(ContractError):
            self.p.publish('board','kicad',b'v2',expected_revision=True)

    def test_missing_and_empty_release(self):
        self.assertEqual(self.p.release_blockers(('missing',)),('missing: missing',))
        self.assertTrue(self.p.release_blockers(()))

    def test_self_cycle(self):
        with self.assertRaises(ContractError):
            self.p.publish('board','kicad',b'v2',expected_revision=1,inputs={'board':1})
