"""ep_05 修复副本：首帧和 seed 不变，只换 H3 提示词，源副本原样保留。"""

import io
import sys
import tempfile
import unittest
from contextlib import redirect_stderr
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

import bridge
import frames
import repair_ep05_20261223 as fix
import repair_pilots_20261223 as replay
from orchestrator import SHOTS, read, save
from script_v2 import compile_ready

CAST = [
    {"id": "alien_guest", "name_en": "A-Xing, the visitor", "lock": "young man with silver antennae.",
     "voice_en": "clear young male voice"},
    {"id": "regular_guest", "name_en": "Lao Zhou, the regular", "lock": "older man, no antennae.",
     "voice_en": "warm low male voice"},
]
LINES = {
    "shot_01": [["regular_guest", "先躺一会儿", "low"], ["alien_guest", "这灯真暖", "soft"]],
    "shot_02": [["alien_guest", "这里不用说话", "soft"]],
    "shot_03": [["regular_guest", "再待一会儿", "low and content"]],
}


class Ep05Copy(unittest.TestCase):
    def _source(self, root: Path, seed_override: int | None = None) -> tuple[Path, Path]:
        store = root / "recheck/stores/sample"
        cam = store / "campaigns/v3test20"
        ep = cam / "episodes/ep_05"
        save(store / "store_profile.json", {"store_name": "sample", "style_lock": "Soft light, no text.", "photos": []})
        save(store / "cast_bible.json", {"characters": CAST})
        save(cam / "brief.json", {"duration_range": [25, 45]})
        save(cam / "campaign_plan.json", {"episodes": [{"id": "ep_05", "title": "t", "duration": 27}]})
        episode = {
            "schema": "ai-video-episode/v2", "episode_id": "ep_05", "narrative_template": "hook_first",
            "pacing_preset": "comedy_fast", "edit_style": "ambient",
            "shots": [{"id": sid, "scene": "warm room", "action": "two men rest", "say": say,
                       "cast": ["alien_guest", "regular_guest"], "mode": "comfy_t2i"}
                      for sid, say in LINES.items()],
        }
        replay.repair(episode)
        if seed_override is not None:
            episode["shots"][1]["overrides"].append(
                {"field": "seed_start", "op": "set", "value": seed_override, "reason": "旧的起始值"})
        save(ep / "episode.json", episode)
        self.assertEqual(compile_ready(ep / "episode.json")["errors"], [])
        for sid, *_, folder in frames.jobs(ep):
            folder.mkdir(parents=True)
            (folder / "01.jpg").write_bytes(sid.encode())
            frames.pick(ep, sid, 1)
        compiled = read(ep / SHOTS)
        history = {}
        for i, shot in enumerate(compiled["shots"]):
            key = bridge.generation_key(ep, shot, compiled["spec"], True)
            history[shot["id"]] = {"h3": {"attempts": [{"seed": 1}, {"seed": 20 + i, "generation_key": key}]}}
        save(ep / "state.json", {"schema": "ai-video-state/v1", "shots": history})
        (ep / "04_切片视频").mkdir()
        (ep / "04_切片视频/shot_01.mp4").write_bytes(b"bad clip")
        return cam, ep

    def test_copy_changes_only_the_h3_prompt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch("gates.needed", return_value=None):
            cam, ep = self._source(Path(tmp))
            before = (ep / "episode.json").read_bytes()
            with redirect_stderr(io.StringIO()):
                copy = fix.stage(cam, Path(tmp) / "work") / "episodes/ep_05"
            self.assertEqual((ep / "episode.json").read_bytes(), before)
            self.assertTrue((ep / "04_切片视频/shot_01.mp4").is_file())
            self.assertFalse((copy / "04_切片视频").exists() or (copy / "state.json").exists())
            old, new = read(ep / SHOTS)["shots"], read(copy / SHOTS)["shots"]
            self.assertEqual([s["seed"] for s in new], [20, 21, 22])
            for was, now in zip(old, new):
                self.assertEqual(now["h3_prompt"].count("<d>[Chinese] "), len(LINES[now["id"]]))
                rest = {k: v for k, v in now.items() if k != "h3_prompt"}
                self.assertEqual(rest, {**was, "seed": now["seed"]})
            (ep / "05_ComfyUI工作流/wf_h3_i2v_shot_01_api.pending.json").write_text("{}")
            with self.assertRaisesRegex(ValueError, "在途任务"):
                fix.stage(cam, Path(tmp) / "work")

    def test_last_attempt_beats_seed_override_and_preserves_zero(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch("gates.needed", return_value=None):
            cam, ep = self._source(Path(tmp), seed_override=15)
            book = read(ep / "state.json")
            book["shots"]["shot_03"]["h3"]["attempts"][-1]["seed"] = 0
            save(ep / "state.json", book)
            with redirect_stderr(io.StringIO()):
                copy = fix.stage(cam, Path(tmp) / "work") / "episodes/ep_05"
            self.assertEqual(read(ep / SHOTS)["shots"][1]["seed"], 15)
            self.assertEqual(compile_ready(copy / "episode.json")["errors"], [])
            self.assertEqual([s["seed"] for s in read(copy / SHOTS)["shots"]], [20, 21, 0])
            self.assertEqual(fix._selections(copy), fix._selections(ep))

    def test_new_valid_pick_is_not_the_frame_from_last_attempt(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            cam, ep = self._source(Path(tmp))
            folder = next(frames.jobs(ep, ["shot_02"]))[-1]
            (folder / "02.jpg").write_bytes(b"new pick")
            frames.pick(ep, "shot_02", 2)
            self.assertTrue(frames.ready(ep, "shot_02", folder))
            with self.assertRaisesRegex(ValueError, "shot_02 上次生成记录"):
                fix.stage(cam, Path(tmp) / "work")

    def test_uncompiled_step_or_line_changes_are_rejected(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, patch("gates.needed", return_value=None):
            cam, ep = self._source(Path(tmp))
            data = read(ep / "episode.json")
            save(ep / "episode.json", {**data, "spec": {"steps": 8}})
            with self.assertRaisesRegex(ValueError, "生成规格"):
                fix.stage(cam, Path(tmp) / "work")
            data["shots"][2]["say"][0][1] = "我们走吧"
            save(ep / "episode.json", data)
            with self.assertRaisesRegex(ValueError, "其他输入变化"):
                fix.stage(cam, Path(tmp) / "work")


if __name__ == "__main__":
    unittest.main()
