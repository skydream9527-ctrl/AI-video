"""The campaign dashboard must not credit stale ASR from a previous generation."""

import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

import bridge
import campaign
import flow
import orchestrator
import qa_shot
import state
from orchestrator import SHOTS, read, save


class CampaignQA(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.folder = Path(temp.name)
        self.plan = self.folder / "campaign_plan.json"
        self.ep = self.folder / "episodes/ep_05"
        self.qa = self.ep / "03_分镜/qa"
        self.clips = self.ep / "04_切片视频"
        save(self.plan, {"episodes": [{"id": "ep_05", "pilot": True}]})
        save(self.ep / "episode.json", {"episode_id": "ep_05"})
        (self.clips / "fast").mkdir(parents=True)
        frames = self.ep / "02_素材/first_frames"
        frames.mkdir(parents=True)
        self.data = {"spec": {"steps": 6}, "speedup": {"factor": 1.215}, "shots": [], "compiled_from": {}}
        book = state.empty_state("ep_05")
        for n in range(1, 4):
            sid = f"shot_{n:02d}"
            shot = {"id": sid, "seed": n, "first_frame": sid + ".jpg", "lines": ["再待一会儿"]}
            self.data["shots"].append(shot)
            (frames / shot["first_frame"]).write_bytes(sid.encode())
            clip = self.clips / (sid + ".mp4")
            fast = self.clips / "fast" / f"fast_{n:02d}.mp4"
            for path in (clip, fast):
                path.write_bytes(path.name.encode())
                save(self.qa / f"{path.stem}.asr.json", {
                    "verdict": "pass", "expected": shot["lines"], "qa_version": qa_shot.QA_VERSION,
                    "clip_sha": state.file_sha256(path),
                })
            book = state.record_attempt(book, sid, seed=n, input_sha="abc", verdict="pass",
                                        reasons=[], run="test", boost=False)
            book = state.bind_generation(book, sid, bridge.generation_key(self.ep, shot, self.data["spec"], True))
            book = state.mark_passed(book, sid, n, state.file_sha256(clip))
            book = state.record_speed(book, sid, factor=1.215, src_sha=state.file_sha256(clip),
                                      dst=fast.name, dst_sha=state.file_sha256(fast), asr="pass")
        self.book = book
        self.ledger = self.ep / "state.json"
        state.save(self.ledger, book)
        save(self.ep / SHOTS, self.data)

    def counts(self):
        row = campaign.campaign_status(self.plan)[0]
        return row["h3_pass"], row["fast_pass"]

    def test_failed_source_invalidates_prior_fast_pass_even_if_old_asr_still_passes(self):
        self.assertEqual(self.counts(), ("3/3", "3/3"))
        state.save(self.ledger, state.mark_failed(self.book, "shot_03", "多出人声"))
        row = orchestrator.status(self.folder)["episodes"][0]
        self.assertEqual((row["h3_pass"], row["fast_pass"]), ("2/3", "2/3"))
        self.assertEqual(row["next_actions"], ["video"])
        self.assertEqual(row["failed_shots"], {"shot_03": "多出人声"})

    def test_changed_prompt_or_frame_invalidates_both_counts(self):
        self.data["shots"][1]["h3_prompt"] = "new prompt"
        save(self.ep / SHOTS, self.data)
        self.assertEqual(self.counts(), ("2/3", "2/3"))
        (self.ep / "02_素材/first_frames/shot_01.jpg").write_bytes(b"new")
        self.assertEqual(self.counts(), ("1/3", "1/3"))

    def test_speed_inputs_and_output_must_match(self):
        self.data["shots"][0]["subtitle_mask"] = {"x": 0.2}
        save(self.ep / SHOTS, self.data)
        self.assertEqual(self.counts(), ("3/3", "2/3"))
        (self.clips / "fast/fast_02.mp4").write_bytes(b"other")
        self.assertEqual(self.counts(), ("3/3", "1/3"))
        self.data["speedup"]["factor"] = 1.0
        save(self.ep / SHOTS, self.data)
        self.assertEqual(self.counts(), ("3/3", "0/3"))

    def test_missing_or_changed_media_in_local_project_is_not_credited(self):
        (self.clips / "fast/fast_02.mp4").unlink()
        (self.clips / "shot_03.mp4").write_bytes(b"replacement")
        self.assertEqual(self.counts(), ("2/3", "1/3"))

    def test_reports_without_videos_require_current_asr_and_ledger(self):
        self.clips.rename(self.ep / "offline")
        self.assertEqual(self.counts(), ("3/3", "3/3"))
        self.assertEqual(flow._generate_status(self.ep)[0], "missing")
        for name, change in (("shot_01", {"qa_version": -1}), ("fast_02", {"expected": ["旧台词"]}),
                             ("fast_03", {"clip_sha": "old"})):
            path = self.qa / (name + ".asr.json")
            save(path, {**read(path), **change})
        self.assertEqual(self.counts(), ("2/3", "0/3"))
        self.ledger.unlink()
        self.assertEqual(self.counts(), ("0/3", "0/3"))

    def test_single_episode_requires_current_source_and_speed(self):
        def generate():
            return next(row for row in flow.status_project(self.ep) if row["id"] == "generate")

        self.assertEqual(generate()["status"], "done")
        state.save(self.ledger, state.mark_failed(self.book, "shot_03", "多出人声"))
        self.assertEqual(generate()["status"], "partial")
        self.assertEqual(generate()["summary"], "源片质检通过 2/3；变速片质检通过 2/3")
        (self.clips / "fast/fast_02.mp4").write_bytes(b"changed")
        self.assertEqual(generate()["summary"], "源片质检通过 2/3；变速片质检通过 1/3")

    def test_legacy_single_episode_needs_both_mp4_and_passed_source(self):
        self.ledger.unlink()
        save(self.ep / SHOTS, {"shots": self.data["shots"]})
        self.assertEqual(flow._generate_status(self.ep)[0], "done")
        (self.clips / "shot_01.mp4").unlink()
        save(self.qa / "shot_02.asr.json", {"verdict": "fail"})
        self.assertEqual(flow._generate_status(self.ep)[:2], ("partial", "源片质检通过 1/3；变速片质检通过 1/3"))

    def test_legacy_archive_uses_asr_sheet_or_run_but_respects_source_failure(self):
        self.clips.rename(self.ep / "offline")
        self.ledger.unlink()
        save(self.ep / SHOTS, {"shots": self.data["shots"]})
        for i in range(1, 4):
            save(self.qa / f"fast_{i:02d}.asr.json", {"verdict": "pass"})
        (self.qa / "shot_01.asr.json").unlink()
        (self.qa / "shot_01_sheet.jpg").touch()
        (self.qa / "shot_02.asr.json").unlink()
        save((self.ep / SHOTS).parent / "runs/001/run.json", {"shots": [{"id": "shot_02", "verdict": "pass"}]})
        save(self.qa / "shot_03.asr.json", {"verdict": "fail"})
        self.assertEqual(self.counts(), ("2/3", "2/3"))
