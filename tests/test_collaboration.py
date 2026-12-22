import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import ownership
from orchestrator import save


class Handoff(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.nas = Path(tmp.name) / "nas"
        self.nas.mkdir()
        for key in ("one", "two"):
            store = self.nas.parent / key / "stores" / "demo"
            save(store / "store_profile.json", {})
            ep = store / "campaigns" / "test" / "episodes" / "ep_01_test"
            save(ep / "episode.json", {})
            setattr(self, key, ep)
        env = patch.dict(
            os.environ, AIVIDEO_MEDIA=str(self.nas), AIVIDEO_MACHINE_ID="one"
        )
        env.start()
        self.addCleanup(env.stop)

    def test_owner(self):
        self.assertEqual(ownership.claim(self.one), ownership.claim(self.one))
        with patch.dict(os.environ, AIVIDEO_MACHINE_ID="two"):
            for op in (ownership.check, ownership.claim, ownership.release):
                with self.assertRaises(ValueError):
                    op(self.two)
        ownership.release(self.one)
        with patch.dict(os.environ, AIVIDEO_MACHINE_ID="two"):
            self.assertEqual(ownership.claim(self.two)["machine"], "two")
        with (
            patch.dict(os.environ, AIVIDEO_MEDIA=str(self.nas / "absent")),
            self.assertRaises(ValueError),
        ):
            ownership.check(self.one)

    def test_sync(self):
        import shutil

        import media

        ownership.claim(self.one)
        for folder in (self.one, self.two):
            (folder / "clips").mkdir()
        clip = self.one / "clips/fast.mp4"
        clip.write_bytes(b"one")
        photo = self.one.parents[3] / "raw_photos/image.jpg"
        photo.parent.mkdir()
        photo.write_bytes(b"image")
        self.assertEqual(media.sync(self.one, "push")["copied"], 2)
        self.assertEqual(media.sync(self.one, "push")["copied"], 0)
        shutil.copy2(self.one / media.MANIFEST, self.two / media.MANIFEST)
        ownership.release(self.one)
        with patch.dict(os.environ, AIVIDEO_MACHINE_ID="two"):
            ownership.claim(self.two)
            self.assertEqual(media.sync(self.two, "pull")["copied"], 2)
            self.assertEqual(media.sync(self.two, "verify")["exit_code"], 0)
            dest = self.two / "clips/fast.mp4"
            dest.write_bytes(b"new")
            self.assertEqual(media.sync(self.two, "push")["exit_code"], 5)
            self.assertEqual(media.sync(self.two, "pull")["exit_code"], 5)
            self.assertEqual(dest.read_bytes(), b"new")
            self.assertEqual(
                next((self.two / "clips").glob("*.conflict")).read_bytes(), b"one"
            )
            save(self.two / media.MANIFEST, {"files": {"raw_photos/../x.jpg": {}}})
            with self.assertRaises(ValueError):
                media.sync(self.two, "pull")

    def test_stats(self):
        from production_stats import summarize

        folder = self.one.parent.parent
        save(
            folder / "campaign_plan.json",
            {"episodes": [{"id": "ep_01", "template": "hook_first", "title": "test"}]},
        )
        job = {"id": "s1", "prompt_id": "id1", "generation_sec": 1.5, "verdict": "fail"}
        save(
            self.one / "05_ComfyUI工作流/runs/1/run.json",
            {
                "elapsed_sec": 4,
                "shots": [
                    job,
                    job,
                    {"skipped": True},
                    {
                        **job,
                        "prompt_id": "id2",
                        "generation_sec": 2.5,
                        "verdict": "pass",
                    },
                ],
            },
        )
        result = summarize(folder)["total"]
        self.assertEqual(result["retries"], 1)
        self.assertEqual(result["first_pass_rate"], 0)
        self.assertEqual(result["mean_generation_sec"], 2)
