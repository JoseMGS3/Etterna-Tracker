import unittest
from unittest.mock import patch
from scripts.desktop_reproduce import independent_command

class ReproductionTests(unittest.TestCase):
    def test_independent_flags(self):
        with patch("scripts.desktop_reproduce.command_for",return_value=["python","--root","native","--fast-metadata","--reuse-groups","--reuse-scores","--reuse-diagnostics","--verified-practice"]):
            cmd=independent_command({},"report","snapshot")
        self.assertEqual(cmd,["python","--root","native","--verified-practice","--force","--no-replay-cache"])
