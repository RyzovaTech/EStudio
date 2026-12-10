# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import tempfile
import unittest
from pathlib import Path
from estudio.preflight import inspect

class PreflightTests(unittest.TestCase):
    def test_missing_engines_not_qualified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            report=inspect(root)
            self.assertTrue(report["checks"]["project"]["present"])
            self.assertFalse(report["checks"]["kicad_cli"]["present"])
            self.assertFalse(report["all_prerequisites_present"])
            self.assertFalse(report["commercial_release_authorized"])
            self.assertEqual(list(root.iterdir()),[])

    def test_executable_presence_not_execution(self):
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            exe=root/"ngspice"
            exe.write_text("#!/bin/sh\nexit 99\n")
            exe.chmod(0o700)
            report=inspect(root,ngspice=exe)
            self.assertTrue(report["checks"]["ngspice"]["present"])
            self.assertFalse(report["commercial_release_authorized"])
            exe.chmod(0o600)
            self.assertFalse(inspect(root,ngspice=exe)["checks"]["ngspice"]["present"])
