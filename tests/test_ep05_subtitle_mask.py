"""用 12-24 归档的三张带字缩略图验证修补框和时间窗。完整原片仍需在 Windows 复看。"""

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

from ffmpeg_path import require_ffmpeg
from local_speedup import subtitle_mask_filter
from repair_ep05_20261224 import MASK


class Ep05SubtitleMask(unittest.TestCase):
    def test_only_caption_times_are_repaired(self):
        sheet = ROOT / "docs/执行日志原文_20261224_ep05修复验证/frames/ep05/new_shot_01_sheet.jpg"
        ffmpeg = require_ffmpeg()
        factor = 1.215
        mask = subtitle_mask_filter(MASK, factor)

        def caption(index, seconds):
            # qa_shot.sheet 每格 270×476。重放固定内容，只改变变速时间戳。
            graph = (
                f"crop=270:476:{index % 3 * 270}:{index // 3 * 476},"
                "scale=720:1280:force_original_aspect_ratio=increase,crop=720:1280,setsar=1,"
                f"format=yuv420p,settb=1/24,setpts={round(24 * seconds / factor)},"
                f"{mask},crop=246:80:238:878,format=gray"
            )
            return subprocess.check_output([
                ffmpeg, "-v", "error", "-i", str(sheet), "-vf", graph,
                "-frames:v", "1", "-f", "rawvideo", "pipe:1",
            ])

        for index in (1, 4, 5):
            with self.subTest(index=index):
                # 10.125 秒取 11 格。床面比白色字芯暗，检查同一块画面在两窗口内外的差异。
                repaired = caption(index, (index + 0.5) * 10.125 / 11)
                between = caption(index, 3.0)
                self.assertGreater(sum(p >= 220 for p in between), 1000)
                self.assertLess(max(repaired), 220)
                self.assertEqual(caption(index, 6.7), between)
