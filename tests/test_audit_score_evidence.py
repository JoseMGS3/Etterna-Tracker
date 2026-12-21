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

    def test_nearby_hold_report_preserves_unassigned_marker(self):
        from types import SimpleNamespace
        from scripts.audit_score_evidence import nearby_holds
        from tracker.replay_events import InputHeader,InputTimeline,InputEvent,InputMarker
        marker=InputMarker("hold_drop",15272,0,note_subtype=0)
        clock=SimpleNamespace(seconds=lambda beat:beat*.5)
        geometry=SimpleNamespace(holds={(0,15200):15270,(0,15300):15330,(1,15260):15272},rolls={},row_clock=clock)
        timeline=InputTimeline(InputHeader("X","S",1.,0.,0.,"",0,3),
                               (InputEvent(0,True,0.,15200,-.01,2,0),),(marker,))
        result=nearby_holds(geometry,timeline,marker,{(0,15200):(-.01,2)})
        self.assertEqual(len(result),2)
        self.assertEqual(result[0]["marker_minus_tail_rows"],2)
        self.assertAlmostEqual(result[0]["marker_minus_tail_real_ms"],20.833333,places=5)
        self.assertFalse(result[0]["marker_inside_span"])
        self.assertFalse(result[0]["v2_head_missed"])
        self.assertEqual(result[0]["input_head_miss_count"],0)
        self.assertEqual(marker.row,15272)

    def test_presentation_keeps_independent_input_order_failure(self):
        from tracker.desktop_presentation import rejection_details
        reasons=rejection_details({"status":"pending","reason":"hold drop marker ownership unresolved",
                                   "input_order_recovery_failure":"same-lane input timestamps go backwards"},{})
        self.assertIn("hold drop marker ownership unresolved",reasons)
        self.assertIn("same-lane input timestamps go backwards",reasons)
