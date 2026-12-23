import io
import json
import sys
import tempfile
import unittest
from contextlib import nullcontext, redirect_stdout
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import bridge  # noqa: E402


class _Response:
    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def read(self):
        return json.dumps({"name": "x.jpg", "subfolder": ""}).encode()


class BridgeTests(unittest.TestCase):
    def test_stage_sends_content_disposition_header(self):
        captured = {}

        def fake_urlopen(req, timeout):
            captured["request"] = req
            return _Response()

        with tempfile.TemporaryDirectory() as td:
            image = Path(td) / "x.jpg"
            image.write_bytes(b"jpg-data")
            with patch.object(bridge.request, "urlopen", fake_urlopen):
                result = bridge.stage(str(image))

        body = captured["request"].data
        self.assertIn(
            b'Content-Disposition: form-data; name="image"; filename="x.jpg"',
            body,
        )
        self.assertEqual(result["name"], "x.jpg")

    def test_run_project_records_unexpected_exception(self):
        logger = SimpleNamespace(
            machine="TEST",
            run_dir=Path("runs/test"),
            capture=lambda: nullcontext(),
            finish=Mock(),
        )
        with tempfile.TemporaryDirectory() as td:
            shots = Path(td) / "shots.json"
            shots.write_text("{}", encoding="utf-8")
            with (
                patch.object(bridge.runlog, "RunLogger", return_value=logger),
                patch.object(bridge, "_run_project_impl", side_effect=ValueError("boom")),
                redirect_stdout(io.StringIO()),
            ):
                with self.assertRaisesRegex(ValueError, "boom"):
                    bridge.run_project(str(shots), None, 1, False, None, False, 0, "medium")

        logger.finish.assert_called_once_with("failed", "ValueError: boom")

    def test_check_handles_jianying_offline_without_alive_key(self):
        with (
            patch.object(bridge, "comfy_status", return_value={"ok": False, "error": "offline"}),
            patch.object(bridge, "jianying_status", return_value={"ok": False, "error": "offline"}),
            patch.object(bridge, "mcp_registered", return_value=False),
            patch.object(bridge, "find_ffmpeg", return_value=None),
            redirect_stdout(io.StringIO()),
        ):
            self.assertEqual(bridge.check(), 1)

    def test_check_rejects_incomplete_ffmpeg_even_when_both_services_ready(self):
        comfy = dict(ok=True, version="1", device="gpu", vram_free_gb=4, vram_total_gb=24)
        with (patch.object(bridge, "comfy_status", return_value=comfy),
              patch.object(bridge, "http_get", return_value={"node": True}),
              patch.object(bridge, "jianying_status", return_value={"ok": True, "server": "ready"}),
              patch.object(bridge, "find_ffmpeg", return_value="old"),
              patch.object(bridge, "missing_features", return_value=("xfade", "amix normalize")),
              redirect_stdout(io.StringIO()) as stream):
            self.assertEqual(bridge.check(), 1)
            self.assertIn("amix normalize", stream.getvalue())

    def _ready(self, jianying, font):
        comfy = dict(ok=True, version="1", device="gpu", vram_free_gb=4, vram_total_gb=24)
        with (patch.object(bridge, "comfy_status", return_value=comfy),
              patch.object(bridge, "http_get", return_value={"node": True}),
              patch.object(bridge, "jianying_status", return_value=jianying),
              patch.object(bridge, "find_ffmpeg", return_value="full"),
              patch.object(bridge, "missing_features", return_value=()),
              patch.object(bridge, "subtitle_font", return_value=font),
              redirect_stdout(io.StringIO()) as stream):
            return bridge.check(), stream.getvalue()

    def test_check_passes_without_jianying(self):
        code, text = self._ready({"ok": False, "error": "offline"}, Path("msyh.ttc"))
        self.assertEqual(code, 0, text)
        self.assertIn("精修", text)

    def test_check_requires_a_subtitle_font(self):
        code, text = self._ready({"ok": True, "server": "ready"}, None)
        self.assertEqual(code, 1)
        self.assertIn("FONT", text)


if __name__ == "__main__":
    unittest.main()
