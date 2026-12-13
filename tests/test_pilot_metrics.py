# This Source Code Form is subject to the terms of the Mozilla Public
# License, v. 2.0. If a copy of the MPL was not distributed with this
# file, You can obtain one at https://mozilla.org/MPL/2.0/.
# SPDX-License-Identifier: MPL-2.0

import unittest
from scripts.e8e_pilot_metrics import summarize

class PilotMetricsTests(unittest.TestCase):
    commit="a"*64
    def data(self):
        return {"schema":1,"exact_revision":self.commit,"status":"not run","consent":None,"tasks":[],"willingness_to_pay":None}

    def test_unrun_not_success(self):
        r=summarize(self.data(),self.commit)
        self.assertEqual(r["status"],"not run")
        self.assertFalse(r["commercial_release_authorized"])

    def test_unrun_cannot_include_fake_price(self):
        d=self.data()
        d["willingness_to_pay"]={"would_pay":True,"usd_one_time":10}
        with self.assertRaises(ValueError):
            summarize(d,self.commit)

    def test_paired_synthetic_contract(self):
        d=self.data()
        d.update(status="human completed",scope="human engineer pilot",consent=True,host="synthetic fixture",
                 install={"elapsed_seconds":20,"assistance":False,"failures":[]})
        manual=dict(seconds=100,manual_steps=10,missed_stale_outputs=1,false_warnings=0,recovery_seconds=5,artifact_correctness=True)
        estudio=dict(manual,seconds=80,manual_steps=8,missed_stale_outputs=0)
        d["tasks"]=[dict(id=str(i),order=order,matched_scope=True,manual=manual,estudio=estudio)
                    for i,order in enumerate((["manual","estudio"],["estudio","manual"]))]
        result=summarize(d,self.commit)
        self.assertEqual(result["median_manual_minus_estudio"]["seconds"],20)
        self.assertFalse(result["commercial_release_authorized"])
        d["tasks"][1]["order"]=d["tasks"][0]["order"]
        with self.assertRaisesRegex(ValueError,"alternate"):
            summarize(d,self.commit)

    def test_automated_rehearsal_not_human(self):
        d=self.data()
        d.update(status="human completed",consent=True,scope="scripted installed native UI rehearsal")
        with self.assertRaisesRegex(ValueError,"not human"):
            summarize(d,self.commit)
