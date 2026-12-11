# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from estudio import runtime
from scripts import e8d_provision

class RuntimeProfileTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()
        for relative in runtime.ENTRIES.values():
            p=self.root/relative
            p.parent.mkdir(parents=True,exist_ok=True)
            p.write_bytes(b"synthetic executable; not a native test")
            p.chmod(0o700)

    def test_entrypoint_change_detected(self):
        before=runtime.entry_inventory(self.root)
        (self.root/runtime.ENTRIES["kicad"]).write_bytes(b"changed")
        self.assertNotEqual(before,runtime.entry_inventory(self.root))

    def test_missing_and_nonexecutable_rejected(self):
        p=self.root/runtime.ENTRIES["pio"]
        p.chmod(0o600)
        with self.assertRaises(ValueError):
            runtime.entry_inventory(self.root)
        p.unlink()
        with self.assertRaises((ValueError,OSError)):
            runtime.entry_inventory(self.root)

    def test_symlink_outside_prefix_rejected(self):
        with tempfile.TemporaryDirectory() as outside:
            p=Path(outside)/"fake"
            p.write_bytes(b"x")
            p.chmod(0o700)
            target=self.root/runtime.ENTRIES["pio"]
            target.unlink()
            target.symlink_to(p)
            with self.assertRaisesRegex(ValueError,"outside prefix"):
                runtime.entry_inventory(self.root)

    def test_no_implicit_system_changes(self):
        with patch.object(e8d_provision.subprocess,"run") as command:
            with self.assertRaisesRegex(ValueError,"allow-system-changes"):
                e8d_provision.build_engine(self.root,"kicad",False)
            command.assert_not_called()

    def test_unqualified_profile_rejected(self):
        (self.root/"runtime.json").write_text(json.dumps({"schema":1,"scope":runtime.SCOPE,
            "prefix":str(self.root),"commercial_release_authorized":False,"native_smoke":"pending"}))
        with self.assertRaisesRegex(ValueError,"unqualified"):
            runtime.verify_profile(self.root)
