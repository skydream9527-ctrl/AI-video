#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""runlog 与 qa_shot 抽帧小图导出的单元测试（不依赖 ComfyUI / 剪映 / ffmpeg / 显卡）。"""
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import qa_shot
import runlog


class MachineIdTest(unittest.TestCase):
    def test_env_var_wins(self):
        with mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": "WIN-4090D"}):
            self.assertEqual(runlog.machine_id(), "WIN-4090D")

    def test_hostname_fallback(self):
        with mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": ""}):
            self.assertEqual(runlog.machine_id(), runlog.platform.node())

    def test_unsafe_chars_replaced(self):
        with mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": "WIN 4090/D:测试"}):
            self.assertNotIn(" ", runlog.machine_id())
            self.assertNotIn("/", runlog.machine_id())
            self.assertNotIn(":", runlog.machine_id())


class TeeTest(unittest.TestCase):
    def test_writes_both(self):
        a, b = io.StringIO(), io.StringIO()
        tee = runlog.Tee(a, b)
        tee.write("你好 runlog\n")
        tee.flush()
        self.assertEqual(a.getvalue(), "你好 runlog\n")
        self.assertEqual(b.getvalue(), "你好 runlog\n")


class RunLoggerTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.shots = Path(self.tmp.name) / "05_ComfyUI工作流" / "shots.json"
        self.shots.parent.mkdir(parents=True)
        self.shots.write_text("{}", encoding="utf-8")
        # 测试不碰真实 git / nvidia-smi，保证任何机器上结果确定
        patcher_gpu = mock.patch.object(runlog, "gpu_name", return_value="RTX 4090 D")
        patcher_git = mock.patch.object(runlog, "git_commit", return_value="abc1234")
        patcher_gpu.start(), patcher_git.start()
        self.addCleanup(patcher_gpu.stop), self.addCleanup(patcher_git.stop)

    def make_logger(self, **kwargs):
        with mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": "WIN-4090D"}):
            return runlog.RunLogger(self.shots, args={"i2v": True}, **kwargs)

    def test_run_dir_naming_and_finish_fields(self):
        logger = self.make_logger()
        self.assertEqual(logger.run_dir.parent.name, "runs")
        self.assertTrue(logger.run_dir.name.endswith("_WIN-4090D"))
        logger.record_shot("shot_01", 0, 20261401,
                           {"verdict": "pass", "reasons": [], "duration": 10.125},
                           prompt_id="p-1")
        logger.record_shot("shot_02", 0, 20261402,
                           {"verdict": "fail", "reasons": ["缺句"], "duration": 10.0})
        logger.record_skip("shot_03", "已通过质检，跳过")
        logger.record_speedup("shot_01", "fast_01.mp4", 1.7, {"verdict": "pass", "duration": 5.9})
        logger.record_speedup("shot_02", "fast_02.mp4", 1.7, skipped=True)
        out = logger.finish("success")

        d = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(d["status"], "success")
        self.assertEqual(d["machine"], "WIN-4090D")
        self.assertEqual(d["gpu"], "RTX 4090 D")
        self.assertEqual(d["commit"], "abc1234")
        self.assertEqual(d["args"], {"i2v": True})
        self.assertIn("started_at", d)
        self.assertIn("finished_at", d)
        self.assertGreaterEqual(d["elapsed_sec"], 0)
        self.assertEqual(len(d["shots"]), 3)
        self.assertEqual(d["shots"][0]["prompt_id"], "p-1")
        self.assertEqual(d["shots"][0]["seed"], 20261401)
        self.assertEqual(d["shots"][1]["reasons"], ["缺句"])
        self.assertTrue(d["shots"][2]["skipped"])
        self.assertEqual(len(d["speedup"]), 2)
        self.assertTrue(d["speedup"][1]["skipped"])
        self.assertEqual(d["speedup"][0]["factor"], 1.7)

    def test_failed_status_records_error(self):
        logger = self.make_logger()
        out = logger.finish("failed", "ComfyUI 服务未启动")
        d = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(d["status"], "failed")
        self.assertEqual(d["error"], "ComfyUI 服务未启动")

    def test_capture_tees_stdout(self):
        logger = self.make_logger()
        old = sys.stdout
        buf = io.StringIO()
        sys.stdout = buf
        try:
            with logger.capture():
                print("[run-project] shot_01 第 1 次生成", flush=True)
        finally:
            sys.stdout = old
        logger.finish("success")
        self.assertIn("shot_01", buf.getvalue())
        log_text = (logger.run_dir / "console.log").read_text(encoding="utf-8")
        self.assertIn("[run-project] shot_01 第 1 次生成", log_text)

    def test_second_run_gets_distinct_dir(self):
        logger1 = self.make_logger()
        logger1.finish("success")
        # 同一秒内第二次执行：目录已存在时应报错而不是覆盖（exist_ok=False）
        with self.assertRaises(FileExistsError):
            self.make_logger()


class ExportSheetJpgTest(unittest.TestCase):
    def _fake_ffmpeg(self, sizes):
        """模拟 ffmpeg：按调用次序写出指定大小的 jpg。"""
        calls = []

        def run(cmd, check=None):
            calls.append(cmd)
            out = Path(cmd[-1])
            out.write_bytes(b"x" * sizes[min(len(calls) - 1, len(sizes) - 1)])

        return run, calls

    def test_first_attempt_small_enough(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "shot_01_sheet.png"
            png.write_bytes(b"png")
            run, calls = self._fake_ffmpeg([100 * 1024])
            with mock.patch.object(qa_shot.subprocess, "run", side_effect=run):
                out = qa_shot.export_sheet_jpg("ffmpeg", png)
            self.assertEqual(out.suffix, ".jpg")
            self.assertEqual(len(calls), 1)  # 一次就达标，不再重试

    def test_retries_until_under_limit(self):
        with tempfile.TemporaryDirectory() as tmp:
            png = Path(tmp) / "shot_01_sheet.png"
            png.write_bytes(b"png")
            run, calls = self._fake_ffmpeg([900 * 1024, 500 * 1024, 200 * 1024])
            with mock.patch.object(qa_shot.subprocess, "run", side_effect=run):
                out = qa_shot.export_sheet_jpg("ffmpeg", png)
            self.assertEqual(len(calls), 3)  # 前两次超限，第三次达标
            self.assertIn("scale=iw*0.5:-2", calls[-1])
            self.assertLessEqual(out.stat().st_size, qa_shot.SHEET_JPG_MAX_BYTES)


if __name__ == "__main__":
    unittest.main()
