import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
from scripts.audit_score_evidence import audit

class EvidenceTests(TestCase):
    def test_latest_unresolved_markers_and_snapshot_binding(self):
        with TemporaryDirectory() as t:
            root=Path(t);db=root/"desktop.db";db.touch()
            r=root/"report.json"
            r.write_text(json.dumps({"incremental":{"profile_sha256":"pin"},"scores":{"S":{"reason":"hold drop marker ownership unresolved","hold_marker_associations":[{"row":1,"policy":"unresolved"},{"row":2,"policy":"unresolved"}]}}}))
            (root/"desktop-settings.json").write_text(json.dumps({"last_report":str(r)}))
            with patch("scripts.audit_score_evidence.published",return_value={"profile_sha256":"pin"}):
                result=audit(db,"S",1)
            self.assertEqual(result["hold_marker_counts"]["unresolved"],2)
            self.assertEqual(result["hold_marker_examples"][0]["row"],2)
            with patch("scripts.audit_score_evidence.published",return_value={"profile_sha256":"other"}):
                with self.assertRaisesRegex(ValueError,"does not match"):audit(db,"S")
