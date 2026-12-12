# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from estudio.atomic_json import publish
from scripts import e8e_runtime_select as selector
from scripts import e8d_compliance as compliance

class InstallStateTests(unittest.TestCase):
    def setUp(self):
        t=tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        self.root=Path(t.name).resolve()

    def test_no_overwrite_and_replace(self):
        p=self.root/"state.json"
        publish(p,{"version":1})
        with self.assertRaises(FileExistsError):
            publish(p,{"version":2})
        self.assertEqual(json.loads(p.read_text()),{"version":1})
        publish(p,{"version":3},replace=True)
        self.assertEqual(json.loads(p.read_text()),{"version":3})
        self.assertEqual(list(self.root.iterdir()),[p])

    def test_serialization_failure_leaves_no_file(self):
        p=self.root/"report.json"
        with self.assertRaises(TypeError):
            publish(p,{"invalid":object()})
        self.assertFalse(p.exists())

    def test_compliance_failure_no_empty_report(self):
        p=self.root/"report.json"
        with patch("sys.argv",["compliance","--inventory",str(self.root),"--output",str(p)]),patch.object(compliance,"report",side_effect=ValueError("wrong commit")):
            with self.assertRaisesRegex(ValueError,"wrong commit"):
                compliance.main()
        self.assertFalse(p.exists())

    def test_selection_and_rollback(self):
        registry=self.root/"registry"
        registry.mkdir()
        a=self.root/"a"
        b=self.root/"b"
        def fake(prefix):
            prefix=Path(prefix)
            return {"prefix":str(prefix),"commit":prefix.name,"profile_sha256":prefix.name,"launcher_sha256":prefix.name}
        with patch.object(selector,"identity",side_effect=fake):
            first=selector.select(registry,a,0)
            self.assertEqual(first["active"]["commit"],"a")
            second=selector.select(registry,b,1)
            self.assertEqual(second["previous"],first["active"])
            with self.assertRaisesRegex(ValueError,"generation"):
                selector.select(registry,a,1)
            rolled=selector.select(registry,None,2,rollback=True)
            self.assertEqual(rolled["active"],first["active"])
            self.assertEqual(rolled["previous"],second["active"])

    def test_invalid_candidate_preserves_active(self):
        registry=self.root/"registry"
        registry.mkdir()
        with patch.object(selector,"identity",side_effect=ValueError("unqualified")):
            with self.assertRaisesRegex(ValueError,"unqualified"):
                selector.select(registry,self.root/"bad",0)
        self.assertEqual(selector.read(registry)["generation"],0)

    def test_changed_rollback_candidate_rejected(self):
        registry=self.root/"registry"
        registry.mkdir()
        a=self.root/"a"
        b=self.root/"b"
        def fake(prefix):
            p=Path(prefix)
            return {"prefix":str(p),"commit":p.name,"profile_sha256":p.name,"launcher_sha256":p.name}
        with patch.object(selector,"identity",side_effect=fake):
            selector.select(registry,a,0)
            second=selector.select(registry,b,1)
        with patch.object(selector,"identity",return_value=dict(second["previous"],launcher_sha256="changed")):
            with self.assertRaisesRegex(ValueError,"changed"):
                selector.select(registry,None,2,rollback=True)
        self.assertEqual(selector.read(registry),second)
