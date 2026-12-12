# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import io
from pathlib import Path
import tarfile
import tempfile
import unittest
from scripts.e8e_source_payload import member,verify_archive,sha,selected

class SourcePayloadTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name)
        self.file=self.root/"source.tar"

    def archive(self,rows):
        expected={}
        with tarfile.open(self.file,"x",format=tarfile.PAX_FORMAT) as tar:
            for name,mode,data in rows:
                info,body=member(name,mode,data)
                tar.addfile(info,body)
                expected[name]={"mode":mode,"bytes":len(data),"sha256":sha(data)}
        return expected

    def test_exact_source_and_link_bytes(self):
        rows=self.archive([("scripts/build.sh","100755",b"echo test"),
                           ("apps/kicad/qa/link","120000",b"/work/qa/resources")])
        self.assertEqual(verify_archive(self.file,rows),2)

    def test_digest_mismatch(self):
        rows=self.archive([("LICENSE","100644",b"notice")])
        rows["LICENSE"]["sha256"]=sha(b"altered")
        with self.assertRaisesRegex(ValueError,"digest"):
            verify_archive(self.file,rows)

    def test_duplicate_members_rejected(self):
        rows=self.archive([("LICENSE","100644",b"one"),("LICENSE","100644",b"two")])
        with self.assertRaises(ValueError):
            verify_archive(self.file,rows)

    def test_missing_member_rejected(self):
        rows=self.archive([("LICENSE","100644",b"notice")])
        rows["README.md"]=rows["LICENSE"]
        with self.assertRaisesRegex(ValueError,"missing"):
            verify_archive(self.file,rows)

    def test_scope_excludes_repository_metadata_and_runtime(self):
        for path in (".git/config",".env","runtime.json","evidence/build/install/bin/kicad-cli"):
            self.assertFalse(selected(path))
        for path in ("LICENSE","apps/kicad/LICENSE","scripts/e1_build.sh","estudio/runtime.py"):
            self.assertTrue(selected(path))
