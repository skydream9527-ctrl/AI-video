"""归档拼图回放 + 固定机位原片采样，均不接入生产审核。"""

import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "examples"))
from check_ep05_lamp import check, require_ffmpeg


class Ep05Lamp(unittest.TestCase):
    def test_archived_sheet(self):
        sheet = ROOT / "docs/执行日志原文_20261224_ep05修复验证/frames/ep05/new_shot_02_sheet.jpg"
        result = check(sheet)
        self.assertEqual(result["unit"], "tile_index")
        self.assertEqual(result["review"], list(range(2, 11)))
        self.assertEqual(len(result["samples"]), 11)
        self.assertGreater(result["samples"][1]["relative_brightness"], 0.9)
        self.assertLess(result["samples"][2]["relative_brightness"], 0.65)

    def test_exact_seconds_and_short_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            clip = Path(tmp) / "shot_02.mp4"
            for duration in (10.125, 8.333):
                # 仅第 48 帧变黑。若错选 2.5 秒或仅取到变速片，无法得到有效结果。
                subprocess.run([
                    require_ffmpeg(), "-v", "error", "-y", "-f", "lavfi", "-i",
                    (f"color=white:s=270x476:r=24:d={duration},"
                     "drawbox=x=46:y=128:w=80:h=44:color=black:t=fill:enable='eq(n,48)'"),
                    "-c:v", "libx264", "-preset", "ultrafast", str(clip),
                ], check=True)
                before = clip.read_bytes()
                if duration == 10.125:
                    result = check(clip)
                    self.assertEqual(result["unit"], "second")
                    self.assertEqual(result["review"], [2])
                else:
                    with self.assertRaisesRegex(ValueError, "11 个样本"):
                        check(clip)
                self.assertEqual(clip.read_bytes(), before)
