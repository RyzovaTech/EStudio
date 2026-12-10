# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import unittest
from scripts.e7b_license_inventory import is_notice

class NoticeInventoryTests(unittest.TestCase):
    def test_candidates(self):
        for path in ("apps/kicad/LICENSE","apps/freecad/COPYING.LIB",
                     "apps/ngspice/src/osdi/LICENSE.md","apps/platformio/NOTICE.txt",
                     "apps/kicad/thirdparty/licenses/lib.txt","apps/freecad/foo.py.license"):
            self.assertTrue(is_notice(path),path)
        self.assertFalse(is_notice("apps/kicad/src/ordinary.cpp"))
