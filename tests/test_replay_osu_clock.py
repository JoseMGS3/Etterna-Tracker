import unittest

from tracker.replay_osu_clock import osu_row_anchors, osu_bpms, ms_to_row, native_stoi

HEADER = ("osu file format v14\n[General]\nMode:3\n"
          "[Difficulty]\nCircleSize:4\n[TimingPoints]\n")


class OsuClockTests(unittest.TestCase):
    def test_first_tap_origin_and_row_rounding(self):
        text = HEADER + ("0,500,4,2,0,100,1,0\n[HitObjects]\n"
                         "64,192,1000,1,0,0:0:0:0:\n"
                         "192,192,1250,128,0,1500:0:0:0:0:\n"
                         "320,192,1751,1,0,0:0:0:0:\n")
        a = osu_row_anchors(text)
        self.assertEqual(set(a), {(0, 0), (1, 24), (2, 72)})
        self.assertAlmostEqual(a[(0, 0)], 1.0)
        self.assertAlmostEqual(a[(1, 24)], 1.25)
        self.assertAlmostEqual(a[(2, 72)], 1.75)

    def test_inherited_point_is_bpm_segment_in_etterna(self):
        lines = ["0,500,4,2,0,100,1,0", "1000,-50,4,2,0,100,0,0"]
        bpms = osu_bpms(lines)
        self.assertEqual(bpms, {0: 120, 96: 60})
        self.assertEqual(ms_to_row(1250, bpms), 108)
        a = osu_row_anchors(HEADER + "\n".join(lines) + "\n[HitObjects]\n"
                            "64,192,500,1,0,0:0:0:0:\n"
                            "192,192,1750,1,0,0:0:0:0:\n")
        self.assertAlmostEqual(a[(1, 108)], 1.75)

    def test_native_integer_prefix(self):
        self.assertEqual(native_stoi("-25.0579836908005"), -25)
        self.assertEqual(native_stoi("11376.3"), 11376)
        self.assertEqual(native_stoi(" +9.7887"), 9)
        with self.assertRaises(ValueError):
            native_stoi("2147483648")
        with self.assertRaises(ValueError):
            native_stoi("nan")
        self.assertEqual(osu_bpms(["-25.057,500", "1000.9,-50"]),
                         {0: 120, 96: 60})

    def test_zero_bpm_overwritten_at_clamped_origin(self):
        self.assertEqual(osu_bpms(["-25,-100", "0,500"]), {0: 120})
        with self.assertRaisesRegex(ValueError, "after coalescing"):
            osu_bpms(["-25,-100", "1000,500"])

    def test_colliding_rows_are_unresolved(self):
        with self.assertRaisesRegex(ValueError, "collapse"):
            osu_row_anchors(HEADER + "0,500\n[HitObjects]\n"
                            "64,192,1000,1,0\n64,192,1001,1,0\n")


if __name__ == "__main__":
    unittest.main()
