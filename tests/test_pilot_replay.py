"""Offline replay with synthetic media and the same v2 shape as the archived pilots."""

import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
sys.path.insert(0, str(ROOT / "examples"))

import repair_pilots_20261223 as replay
from orchestrator import SHOTS, read, save
from state import file_sha256


class PilotCopy(unittest.TestCase):
    def test_only_fresh_matching_clips_are_staged_in_a_new_workspace(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = root / "stores/sample"
            cam = store / "campaigns/v3test20"
            save(
                store / "store_profile.json",
                {
                    "store_name": "sample",
                    "style_lock": "Soft light, no text.",
                    "photos": [],
                },
            )
            save(
                store / "cast_bible.json",
                {
                    "characters": [
                        {
                            "id": "alien_guest",
                            "name_en": "A-Xing",
                            "lock": "young man with silver antennae.",
                        },
                        {
                            "id": "regular_guest",
                            "name_en": "Zhou",
                            "lock": "older man, no antennae.",
                        },
                    ]
                },
            )
            save(store / "approved_store.json", {})
            save(cam / "approved_plan.json", {})
            save(cam / "brief.json", {"duration_range": [25, 45]})
            (store / "shared_assets").mkdir()
            (store / "shared_assets/门头尾卡.jpg").touch()
            actors = ["alien_guest", "regular_guest"]
            rows, checks = [], []
            for eid, target, style in (
                ("ep_01", 32, "comedy"),
                ("ep_05", 27, "ambient"),
            ):
                rows.append(
                    {"id": eid, "title": "test", "pilot": True, "duration": target}
                )
                ep = cam / "episodes" / eid
                shots = []
                for sid in replay.POSITIONS:
                    shots.append(
                        {
                            "id": sid,
                            "scene": "warm room",
                            "action": "two people sit down",
                            "cast": actors,
                            "say": [],
                            "mode": "comfy_t2i",
                        }
                    )
                    video = ep / "04_切片视频" / (sid + ".mp4")
                    video.parent.mkdir(parents=True, exist_ok=True)
                    video.write_bytes((eid + sid).encode())
                    checks.append(
                        {
                            "project": "D:\\episodes\\" + eid,
                            "shot": sid,
                            "sha256": file_sha256(video),
                        }
                    )
                save(
                    ep / "episode.json",
                    {
                        "schema": "ai-video-episode/v2",
                        "episode_id": eid,
                        "narrative_template": "hook_first",
                        "pacing_preset": "comedy_fast",
                        "edit_style": style,
                        "shots": shots,
                    },
                )
                save(ep / "06_剪映工程/rounds/session.json", {"old": True})
            save(cam / "campaign_plan.json", {"episodes": rows})
            evidence = root / "review.json"
            save(evidence, {"roles": {"alien_guest": {"shots": checks}}})
            t01 = root / "视频项目/T01"
            save(t01 / "project.json", {"store_ref": "../../stores/sample"})
            save(t01 / "episode.json", {"title": "T01"})
            save(t01 / "06_剪映工程/rounds/session.json", {"old": True})
            with (
                patch.object(replay, "REVIEW", evidence),
                patch("gates.needed", return_value=None),
            ):
                result = replay.stage(cam, root / "workspace", t01)
                clone = result.parents[3] / "视频项目/T01"
                self.assertEqual(replay.require_store_dir(clone), result.parents[1])
                self.assertFalse((clone / "06_剪映工程").exists())
                self.assertTrue((t01 / "06_剪映工程/rounds/session.json").is_file())
                first = result / "episodes/ep_01"
                self.assertFalse((first / "06_剪映工程").exists())
                self.assertNotIn(
                    "fit_duration", read(cam / "episodes/ep_01/episode.json")
                )
                self.assertEqual(read(first / SHOTS)["speedup"]["factor"], 1)
                self.assertEqual(
                    read(first / SHOTS)["shots"][1]["subtitle_mask"]["clip_sha"],
                    checks[1]["sha256"],
                )
                last = read(result / "episodes/ep_05" / SHOTS)
                self.assertEqual(last["speedup"]["factor"], 1.215)
                self.assertTrue(all("cast_positions" in s for s in last["shots"]))
                video.write_bytes(b"replacement")
                with self.assertRaisesRegex(ValueError, "实机证据"):
                    replay.stage(cam, root / "workspace")

    def test_reuse_guard_reads_evidence_without_submitting(self):
        import bridge
        import qa_shot

        with tempfile.TemporaryDirectory() as tmp:
            ep = Path(tmp)
            shot = {"id": "shot_01", "first_frame": "shot_01_firstframe.jpg", "seed": 7}
            save(ep / SHOTS, {"shots": [shot], "spec": {}})
            clip = ep / "04_切片视频/shot_01.mp4"
            frame = ep / "02_素材/first_frames" / shot["first_frame"]
            for path in (clip, frame):
                path.parent.mkdir(parents=True)
                path.write_bytes(b"sample")
            save(ep / "pick.json", {"sha256": file_sha256(frame)})
            save(ep / "03_分镜/qa/shot_01.asr.json", {
                "clip_sha": file_sha256(clip), "verdict": "pass",
                "expected": [], "qa_version": qa_shot.QA_VERSION,
            })
            h3 = {"status": "passed", "generation_key": bridge.generation_key(ep, shot, {}, True),
                  "clip_sha": file_sha256(clip)}
            save(ep / "state.json", {"shots": {"shot_01": {"h3": h3}}})
            with patch("frames.jobs", return_value=[("shot_01", ep)]):
                replay.check_reuse(ep)
                clip.write_bytes(b"new")
                with self.assertRaisesRegex(ValueError, "复用依据"):
                    replay.check_reuse(ep)
