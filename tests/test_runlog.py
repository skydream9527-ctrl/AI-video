#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""runlog 与 qa_shot 抽帧小图导出的单元测试（不依赖 ComfyUI / 剪映 / ffmpeg / 显卡）。"""
import io
import json
import os
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import bridge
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
        # 快速续跑保留第一份日志，第二次用独立目录。
        before = (logger1.run_dir / "run.json").read_bytes()
        logger2 = self.make_logger()
        logger2.finish("success")
        self.assertNotEqual(logger1.run_dir, logger2.run_dir)
        self.assertEqual(before, (logger1.run_dir / "run.json").read_bytes())
        self.assertTrue((logger2.run_dir / "run.json").is_file())


class BridgeRegressionTest(unittest.TestCase):
    def test_stage_writes_content_disposition_header(self):
        with tempfile.TemporaryDirectory() as tmp:
            image = Path(tmp) / "wkf_01.jpg"
            image.write_bytes(b"jpg")
            response = mock.MagicMock()
            response.__enter__.return_value = response
            response.read.return_value = b'{"name": "wkf_01.jpg"}'
            with mock.patch.object(bridge.request, "urlopen", return_value=response) as urlopen:
                result = bridge.stage(str(image))

            req = urlopen.call_args.args[0]
            header = req.data.split(b"\r\n", 2)[1]
            self.assertTrue(header.startswith(b"Content-Disposition: form-data;"))
            self.assertIn(b'filename="wkf_01.jpg"', header)
            self.assertEqual(result, {"name": "wkf_01.jpg"})

    def test_http_error_finishes_failed_runlog(self):
        with tempfile.TemporaryDirectory() as tmp:
            shots = Path(tmp) / "05_ComfyUI工作流" / "shots.json"
            shots.parent.mkdir(parents=True)
            shots.write_text("{}", encoding="utf-8")
            exc = urllib.error.HTTPError(
                "http://127.0.0.1:8188/upload/image", 500, "Internal Server Error", None, None)
            with (mock.patch.dict(os.environ, {"AIVIDEO_MACHINE_ID": "WIN-3080"}),
                  mock.patch.object(bridge.runlog, "gpu_name", return_value="RTX 3080"),
                  mock.patch.object(bridge.runlog, "git_commit", return_value="bbbca9e"),
                  mock.patch.object(bridge, "_run_project_impl", side_effect=exc)):
                with self.assertRaises(urllib.error.HTTPError):
                    bridge.run_project(str(shots), None, 60, True, None, False, 0,
                                       "medium", "cpu", True)

            run_dirs = list((shots.parent / "runs").glob("*_WIN-3080"))
            self.assertEqual(len(run_dirs), 1)
            record = json.loads((run_dirs[0] / "run.json").read_text(encoding="utf-8"))
            self.assertEqual(record["status"], "failed")
            self.assertEqual(record["error"], "HTTPError: HTTP Error 500: Internal Server Error")
            self.assertTrue((run_dirs[0] / "console.log").is_file())

    def test_check_tolerates_missing_jianying_alive(self):
        jianying_error = {"ok": False, "error": "共享后端状态文件不存在"}
        comfy_ok = {
            "ok": True, "version": "test", "device": "RTX 3080",
            "vram_free_gb": 10.0, "vram_total_gb": 12.0,
        }
        with (mock.patch.object(bridge, "comfy_status", return_value=comfy_ok),
              mock.patch.object(bridge, "jianying_status", return_value=jianying_error),
              mock.patch.object(bridge, "mcp_registered", return_value=True),
              mock.patch.object(bridge, "find_ffmpeg", return_value="ffmpeg"),
              mock.patch.object(sys, "stdout", new=io.StringIO())):
            rc = bridge.check()

        self.assertEqual(rc, 1)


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
