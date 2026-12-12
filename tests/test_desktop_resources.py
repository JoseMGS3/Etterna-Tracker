import json
import os
import subprocess
import sys
import unittest
from tracker.desktop_resources import validate

class ResourceTests(unittest.TestCase):
    def test_validation(self):
        for cap in (0,5,20,100):validate(cap,"below_normal")
        for cap in (-1,1,101,True):
            with self.assertRaises(ValueError):validate(cap,"normal")
        with self.assertRaises(ValueError):validate(20,"realtime")

    @unittest.skipUnless(os.name=="nt","Windows job object")
    def test_accounting_in_dedicated_process(self):
        # Never attach the test runner itself to a job.
        code="""import json,sys,subprocess
from tracker.desktop_resources import UpdateResources
r=UpdateResources(0,'below_normal')
try:
    subprocess.check_call([sys.executable,'-c','sum(range(100000))'])
    print(json.dumps({'metrics':r.metrics(),'warning':r.warning}))
finally:r.close()
"""
        result=json.loads(subprocess.check_output([sys.executable,"-c",code],text=True))
        if result["warning"]:self.skipTest(result["warning"])
        self.assertGreaterEqual(result["metrics"]["resource_processes_total"],2)
        self.assertGreater(result["metrics"]["resource_peak_commit_mib"],0)
        self.assertGreaterEqual(result["metrics"]["resource_cpu_seconds"],0)
