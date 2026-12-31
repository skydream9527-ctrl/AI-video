import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import verify_export


class LineBandsTest(unittest.TestCase):
    def test_tiny_stroke_gap_does_not_split_cjk_line(self):
        # 两行 66px 字幕：第一行在 14px 处出现 3 行低于阈值（汉字内部笔画缝），随后回到阈值以上
        counts = [40] * 66
        counts[14:17] = [0, 0, 0]
        counts += [0] * 28 + [40] * 58
        bands = verify_export._line_bands(counts, y0=1000)
        self.assertEqual(bands, [(1000, 1066, 66), (1094, 1152, 58)])

    def test_real_gap_between_lines_stays_separate_and_tiny_band_filtered(self):
        counts = [40] * 12 + [0] * 16 + [40] * 60 + [40] + [0] * 20
        bands = verify_export._line_bands(counts, y0=0)
        self.assertEqual(bands, [(0, 12, 12), (28, 89, 61)])


if __name__ == "__main__":
    unittest.main()
