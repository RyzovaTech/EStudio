# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

from pathlib import Path
import tempfile
import unittest
from estudio import runtime
from scripts.e8d_inventory import ROOTS,scan,component
from scripts.e8d_compliance import verify_members

class DistributionInventoryTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        for relative in ROOTS.values():
            p=self.root/relative
            p.mkdir(parents=True)
            (p/"fixture").write_bytes(b"\x7fELF synthetic, not an executable")

    def test_file_hash_and_external_link(self):
        (self.root/ROOTS["coordinator"]/"external").symlink_to("/usr/bin/python3")
        rows=list(scan(self.root))
        regular=[r for r in rows if r["type"]=="file"]
        self.assertEqual(len(regular),len(ROOTS))
        for r in regular:
            self.assertEqual(r["sha256"],runtime.sha(self.root/r["path"]))
            self.assertTrue(r["elf"])
        self.assertTrue(next(r for r in rows if r["type"]=="symlink")["external"])

    def test_missing_root_fails(self):
        p=self.root/ROOTS["kicad"]
        (p/"fixture").unlink()
        p.rmdir()
        with self.assertRaisesRegex(ValueError,"inventory root"):
            list(scan(self.root))

    def test_declared_license_not_conclusion(self):
        c=component("test","example","1","local","arbitrary license text")
        self.assertNotIn("licenses",c)
        self.assertIn({"name":"estudio:license-conclusion","value":"unreviewed"},c["properties"])

    def test_evidence_tampering_rejected(self):
        members={}
        for name in ("runtime.cdx.json","files.jsonl","host-packages.tsv"):
            p=self.root/name
            p.write_text("fixture")
            members[name]={"bytes":p.stat().st_size,"sha256":runtime.sha(p)}
        verify_members(self.root,{"members":members})
        (self.root/"files.jsonl").write_text("changed")
        with self.assertRaisesRegex(ValueError,"evidence mismatch"):
            verify_members(self.root,{"members":members})
