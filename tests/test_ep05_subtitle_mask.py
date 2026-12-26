"""用 12-24 归档的三张带字缩略图验证修补框和时间窗。完整原片仍需在 Windows 复看。"""

import subprocess
import sys
import tempfile
import importlib.util
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

from ffmpeg_path import require_ffmpeg
from local_speedup import speed_up, subtitle_mask_filter
from state import file_sha256
from repair_ep05_20261224 import MASK


class Ep05SubtitleMask(unittest.TestCase):
    def test_reference_patch_requires_binding_and_paired_motion(self):
        mask = dict(MASK, travel_px=[[0, 0], [-2, 3]])
        for bad in ({"clip_sha": ""}, {"travel_px": [[0, 0]]}, {"travel_px": [[0, 0], [0, 400]]},
                    {"travel_px": [[[0, 0], [1]], [0, 0]]}, {"spans": [[1, 2], [.1, .5]]}):
            with self.assertRaises(ValueError):
                subtitle_mask_filter({**mask, **bad})

    @unittest.skipUnless(importlib.util.find_spec("numpy"), "邻帧修补需 numpy")
    def test_patch_preserves_background_and_frames_between_two_windows(self):
        ff = require_ffmpeg()
        with tempfile.TemporaryDirectory() as tmp:
            src, dst = Path(tmp) / "src.mp4", Path(tmp) / "out.mp4"
            subprocess.run([ff, "-v", "error", "-f", "lavfi", "-i",
                            "color=gray:s=720x1280:r=24:d=1", "-f", "lavfi", "-i", "anullsrc=d=1",
                            "-vf", "drawbox=x=320:y=600:w=80:h=64:color=white:t=fill:"
                            "enable='between(n,3,7)+between(n,14,18)'", "-c:v", "libx264", str(src)], check=True)
            mask = dict(x=.4, y=.43, w=.2, h=.15, spans=[[3/24, 7/24], [14/24, 18/24]],
                        travel_px=[[0, 0], [[-3, 2], [1, 0], [0, 0]]], clip_sha=file_sha256(src))
            # 1.215 倍时原片第 3–7 帧落在成片第 2–6 帧，直接换算时间会误取两侧的白字。
            for factor in (1, 1.215, 1.5):
                with self.subTest(factor=factor):
                    speed_up(src, dst, factor, ff, mask)
                    self.assert_gray(ff, dst, round(24 / factor))

            # 两段间只有第 7 帧可取样，2 倍速会丢掉它。失败时保留上一版成片。
            previous = file_sha256(dst)
            with self.assertRaisesRegex(ValueError, "无字帧"):
                speed_up(src, dst, 2, ff, dict(mask, spans=[[3/24, 6/24], [8/24, 12/24]]))
            self.assertEqual(file_sha256(dst), previous)

            # 视频流晚于音频 6 帧。时段按原片播放时间填写，保留开头的时间差。
            delayed = Path(tmp) / "delayed.mp4"
            subprocess.run([ff, "-v", "error", "-itsoffset", "0.25", "-i", str(src),
                            "-f", "lavfi", "-i", "anullsrc=d=1.25", "-map", "0:v", "-map", "1:a",
                            "-c:v", "copy", str(delayed)], check=True)
            mask.update(clip_sha=file_sha256(delayed), spans=[[9/24, 13/24], [20/24, 24/24]])
            speed_up(delayed, dst, 1.215, ff, mask)
            self.assert_gray(ff, dst, round(30 / 1.215))

    def assert_gray(self, ff, dst, frames):
        pixels = subprocess.check_output([ff, "-v", "error", "-i", str(dst), "-vf",
                                          "crop=16:16:350:620,format=gray", "-f", "rawvideo", "-"])
        self.assertEqual(len(pixels), frames * 256)
        self.assertLess(max(pixels) - min(pixels), 8)
        self.assertAlmostEqual(pixels[0], 128, delta=4)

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
