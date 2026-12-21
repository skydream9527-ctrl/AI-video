#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""v2 Pilot 修复的小单测：旧片重判（坏 seed 顺延已移到 test_state）、剪映桥接检查、安全裁切框、设定图命名。

不依赖 ComfyUI / 剪映 / 显卡；只有 ffmpeg 相关的不在这里测（交给 4090D 实跑）。
"""
import json
import os
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import bridge  # noqa: E402
from safe_crop import crop_vf, parse_safe_crop  # noqa: E402
from storyboard import find_cell_image  # noqa: E402


class RejudgeCachedTest(unittest.TestCase):
    LINES = ["脖子快断了，哪能按？", "跟我走，七十分钟按透。"]

    def _write(self, root: Path, verdict: str, segments: list[dict]) -> tuple[Path, Path]:
        clip = root / "shot_02.mp4"
        clip.write_bytes(b"mp4")
        qa_file = root / "shot_02.asr.json"
        qa_file.write_text(json.dumps({
            "clip": "C:\\AI-video\\projects\\x\\04_切片视频\\shot_02.mp4",
            "verdict": verdict, "segments": segments,
        }, ensure_ascii=False), encoding="utf-8")
        return clip, qa_file

    def test_old_false_negative_becomes_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            segs = [{"start": 0.4, "end": 2.5, "text": "脖子快断了哪能按"},
                    {"start": 2.9, "end": 7.8, "text": "跟我走七十分钟按透"}]
            clip, qa_file = self._write(root, "fail", segs)
            result = bridge._rejudge_cached(clip, qa_file, self.LINES, root)
            self.assertEqual(result["verdict"], "pass")
            # 重判结果写回同名听写文件（Windows 路径也能取对文件名），续跑据此跳过
            saved = json.loads(qa_file.read_text(encoding="utf-8"))
            self.assertEqual(saved["verdict"], "pass")

    def test_skips_when_cache_is_older_than_clip(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip, qa_file = self._write(root, "fail", [])
            past = time.time() - 60
            os.utime(qa_file, (past, past))
            self.assertIsNone(bridge._rejudge_cached(clip, qa_file, self.LINES, root))

    def test_hash_decides_when_cache_has_clip_sha(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            segs = [{"start": 0.4, "end": 2.5, "text": "脖子快断了哪能按"},
                    {"start": 2.9, "end": 7.8, "text": "跟我走七十分钟按透"}]
            clip, qa_file = self._write(root, "fail", segs)
            cached = json.loads(qa_file.read_text(encoding="utf-8"))
            # 听写比片子旧，但哈希对得上：仍是这条片的听写，照样重判
            qa_file.write_text(json.dumps({**cached, "clip_sha": bridge.ledger.file_sha256(clip)},
                                          ensure_ascii=False), encoding="utf-8")
            past = time.time() - 60
            os.utime(qa_file, (past, past))
            self.assertEqual(bridge._rejudge_cached(clip, qa_file, self.LINES, root)["verdict"], "pass")
            # 片子换了（哈希不同），哪怕听写更新也不重判
            qa_file.write_text(json.dumps({**cached, "clip_sha": "0" * 64}, ensure_ascii=False),
                               encoding="utf-8")
            self.assertIsNone(bridge._rejudge_cached(clip, qa_file, self.LINES, root))

    def test_ignores_pass_and_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            clip, qa_file = self._write(root, "pass", [])
            self.assertIsNone(bridge._rejudge_cached(clip, qa_file, self.LINES, root))
            self.assertIsNone(bridge._rejudge_cached(root / "none.mp4", qa_file, self.LINES, root))


class NativeBridgeStatusTest(unittest.TestCase):
    def test_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with mock.patch.object(bridge, "JY_BRIDGE_FILE", Path(tmp) / "none.json"):
                self.assertFalse(bridge.native_bridge_status()["exists"])

    def test_alive_and_token_not_exposed(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = Path(tmp) / "bridge.json"
            f.write_text(json.dumps({"app": "jy", "pid": os.getpid(), "port": 56813,
                                     "token": "secret-token", "version": "1"}), encoding="utf-8")
            with mock.patch.object(bridge, "JY_BRIDGE_FILE", f):
                info = bridge.native_bridge_status()
            self.assertTrue(info["pid_alive"])
            self.assertEqual(info["port"], 56813)
            self.assertNotIn("secret-token", json.dumps(info))


class SafeCropTest(unittest.TestCase):
    def test_parse(self):
        self.assertEqual(parse_safe_crop(None), (None, None))
        crop, err = parse_safe_crop({"x": 0, "y": 0.2, "w": 0.85, "h": 0.8})
        self.assertIsNone(err)
        self.assertEqual(crop["w"], 0.85)
        for bad in ({"x": 0.5, "y": 0, "w": 0.6, "h": 1}, {"x": 0, "y": 0, "w": 0, "h": 1},
                    {"x": 0, "y": 0, "w": 1}, "0,0,1,1"):
            self.assertIsNotNone(parse_safe_crop(bad)[1], bad)

    def test_crop_vf_prefixes_safe_area(self):
        self.assertTrue(crop_vf(None, 544, 960).startswith("scale=544:960"))
        vf = crop_vf({"x": 0.0, "y": 0.0, "w": 0.85, "h": 1.0}, 544, 960)
        self.assertTrue(vf.startswith("crop=trunc(iw*0.8500/2)*2"))
        self.assertTrue(vf.endswith("crop=544:960"))


class FindCellImageTest(unittest.TestCase):
    def test_exact_name_then_newest_comfy_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            self.assertIsNone(find_cell_image(d, 1))
            old = d / "cell_01_00001_.png"
            new = d / "cell_01_00002_.png"
            old.write_bytes(b"a")
            new.write_bytes(b"b")
            os.utime(old, (time.time() - 60, time.time() - 60))
            (d / "cell_10_00001_.png").write_bytes(b"c")  # 不能被 cell_01 前缀误匹配
            self.assertEqual(find_cell_image(d, 1), new)
            exact = d / "cell_01.png"
            exact.write_bytes(b"x")
            self.assertEqual(find_cell_image(d, 1), exact)


if __name__ == "__main__":
    unittest.main()
