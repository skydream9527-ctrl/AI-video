import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from campaign import _resolve_episode_dir, _slug  # noqa: E402
from machine_profile import default_asr_device, jianying_runtime_server  # noqa: E402
from storyboard import grid_layout, validate_cards  # noqa: E402


class DualMachineCompatTest(unittest.TestCase):
    def test_default_asr_device_is_cpu_unless_overridden(self):
        with patch.dict("os.environ", {}, clear=False):
            import os
            os.environ.pop("AIVIDEO_ASR_DEVICE", None)
            self.assertEqual(default_asr_device(), "cpu")
        with patch.dict("os.environ", {"AIVIDEO_ASR_DEVICE": "cuda"}):
            self.assertEqual(default_asr_device(), "cuda")

    def test_jianying_runtime_discovers_latest_server(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            older = root / "build-a"
            newer = root / "build-b"
            older.mkdir()
            newer.mkdir()
            (older / "server.mjs").write_text("old", encoding="utf-8")
            (newer / "server.mjs").write_text("new", encoding="utf-8")
            older.touch()
            newer.touch()
            import os
            os.utime(older, (1_700_000_000, 1_700_000_000))
            os.utime(newer, (1_800_000_000, 1_800_000_000))
            with patch.dict("os.environ", {"JIANYING_MCP_SERVER": ""}, clear=False):
                with patch("machine_profile.JY_RUNTIME", root):
                    found = jianying_runtime_server()
            self.assertEqual(found, newer / "server.mjs")

    def test_slug_does_not_leave_unclosed_bracket(self):
        name = _slug("外星人降临·专程来泡汤（45s 短剧 Pilot 以及一段足够长会被截断的尾巴）")
        self.assertEqual(name.count("（"), name.count("）"))
        self.assertFalse(name.endswith("（"))
        self.assertTrue(name)

    def test_grid_layout_supports_seven_shots(self):
        self.assertEqual(grid_layout(7), (3, 3))
        cards = {
            "project": "demo",
            "grid": 7,
            "style": "no text",
            "characters": [{"id": "A", "name": "A"}],
            "scenes": [{"id": "s1"}],
            "beats": [
                {"cell": i, "shot": f"shot_{i:02d}", "scene": "s1", "characters": ["A"],
                 "composition": "c", "action": "a"}
                for i in range(1, 8)
            ],
        }
        self.assertEqual(validate_cards(cards)["grid"], 7)

    def test_status_keeps_legacy_truncated_episode_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            camp = Path(tmp)
            legacy = camp / "episodes" / "ep_01_外星人降临·专程来泡汤（45s_短剧_Pilot"
            legacy.mkdir(parents=True)
            (legacy / "episode.json").write_text("{}", encoding="utf-8")
            found = _resolve_episode_dir(camp, {
                "id": "ep_01",
                "title": "外星人降临·专程来泡汤（45s 短剧 Pilot）",
            })
            self.assertEqual(found, legacy)


if __name__ == "__main__":
    unittest.main()
