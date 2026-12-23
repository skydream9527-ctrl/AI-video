import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from preflight import preflight  # noqa: E402

STYLE = "warm bathhouse, no text"
AUDIO = (
    "Audio: A (natural Mandarin voice) speaks exactly one short line in Mandarin Chinese, "
    "clearly and naturally, only once, at a normal conversational pace with crisp articulation, "
    "beginning around 0.4s and finishing before 2.6s: 别报警，我只泡个汤 "
    "COMPLETE SILENCE between and after spoken lines. No background music, no score, no singing."
)


def _shots(n=3):
    return {
        "project": "测试集",
        "spec": {"width": 544, "height": 960, "fps": 24, "frames": 243, "steps": 6},
        "speedup": {"factor": 1.7, "method": "setpts=PTS/1.7 + atempo=1.7"},
        "style": STYLE,
        "characters": {"A": "Alien visitor with silver antennae."},
        "dialogue_style": "normal conversational pace, crisp articulation",
        "shots": [
            {
                "id": f"shot_{i:02d}", "seed": i, "first_frame": f"shot_{i:02d}_firstframe.jpg",
                "kf_prompt": STYLE + " Alien visitor with silver antennae.",
                "motion_prompt": "handheld approach to the storefront entrance, slow push in",
                "audio_prompt": AUDIO,
                "lines": ["别报警，我只泡个汤"],
            }
            for i in range(1, n + 1)
        ],
    }


class PreflightTest(unittest.TestCase):
    def _project(self, tmp, data, with_tail=True):
        root = Path(tmp)
        (root / "05_ComfyUI工作流").mkdir(parents=True)
        if with_tail:
            (root / "02_素材").mkdir()
            (root / "02_素材" / "门头尾卡_720x1280.jpg").write_bytes(b"fake-jpg")
        path = root / "05_ComfyUI工作流" / "shots.json"
        path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        return path

    def test_clean_episode_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = preflight(self._project(tmp, _shots()))
            self.assertEqual(result["errors"], [])
            plan = result["plan"]
            self.assertAlmostEqual(plan["segments"][0]["duration"], 10.125 / 1.7, places=3)
            self.assertEqual(len(plan["subtitles"]), 3)
            self.assertAlmostEqual(plan["total"], 3 * 10.125 / 1.7 + 2.0, places=2)
            self.assertEqual([r["id"] for r in result["rounds"]], ["r01", "r02", "r03", "r04"])
            self.assertTrue(any("BGM" in w for w in result["warnings"]), result["warnings"])

    def test_missing_tail_card_warns(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = preflight(self._project(tmp, _shots(), with_tail=False))
            self.assertEqual(result["errors"], [])
            self.assertTrue(any("门头尾卡" in w for w in result["warnings"]), result["warnings"])

    def test_overlapping_subtitles_are_reported(self):
        # 1.7x 下两句只隔 0.3s：字幕前后各留 0.2s → 重叠
        data = _shots(1)
        data["shots"][0]["lines"] = ["别报警，我只泡个汤", "不碍事"]
        data["shots"][0]["audio_prompt"] = (
            "Audio: A speaks beginning around 0.4s and finishing before 2.6s: 别报警，我只泡个汤 "
            "Then B speaks beginning around 2.9s and finishing before 4.0s: 不碍事 "
            "No background music."
        )
        with tempfile.TemporaryDirectory() as tmp:
            result = preflight(self._project(tmp, data))
            self.assertTrue(any("重叠" in w for w in result["warnings"]), result["warnings"])

    def test_target_total_mismatch_reports_needed_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = preflight(self._project(tmp, _shots(7)), tail=2.0, target_total=45.0)
            self.assertTrue(any("目标" in e for e in result["errors"]), result["errors"])
            self.assertTrue(any("尾卡需" in e for e in result["errors"]), result["errors"])

    def test_jianying_limits_warn_without_blocking_the_film(self):
        with tempfile.TemporaryDirectory() as tmp:
            result = preflight(self._project(tmp, _shots(10)))
            self.assertEqual(result["errors"], [])
            self.assertTrue(any("附件预算" in w for w in result["warnings"]), result["warnings"])
            self.assertTrue(any("剪映上限" in w for w in result["warnings"]), result["warnings"])


if __name__ == "__main__":
    unittest.main()
