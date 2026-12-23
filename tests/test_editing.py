import importlib.util
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import editing
import timeline
from edit_plan import build_plan
from ffmpeg_path import probe_duration, require_ffmpeg
from orchestrator import read


class Edit(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = self.root = Path(tmp.name)

        def ff(*args):
            subprocess.run(
                [require_ffmpeg(), "-loglevel", "error", *map(str, args)], check=True
            )

        source = root / "fast_01.mp4"
        photo = root / "card.jpg"
        music = root / "BGM_test.mp3"
        ff(
            "-f",
            "lavfi",
            "-i",
            "color=blue:s=180x320:d=1:r=24",
            "-f",
            "lavfi",
            "-i",
            "sine=d=1",
            "-c:v",
            "libx264",
            "-c:a",
            "aac",
            source,
        )
        ff("-i", source, "-frames:v", 1, photo)
        ff("-f", "lavfi", "-i", "sine=d=3", music)
        plan = build_plan(
            {"speedup": {"factor": 1}, "shots": [{"id": "a"}], "tail_subtitle": "你好"},
            {"a": 1},
            {},
            photo.name,
            1,
            {"file": photo.name, "mode": "overlay", "duration": 0.2},
        )
        plan["bgm"]["file"] = music.name
        timeline.write(root, plan, [source, photo, music])
        self.data = read(root / "timeline.json")

    def test_preview_and_kit(self):
        (self.root / "rounds").mkdir()
        (self.root / "rounds/总览_整片需求.md").write_text("plan")
        path = editing.preview(self.data, self.root)
        self.assertAlmostEqual(
            probe_duration(require_ffmpeg(), str(path)), 2, delta=0.1
        )
        kit = editing.package(self.data, self.root)
        for file in read(kit / "timeline.json")["assets"].values():
            self.assertTrue((kit / file["path"]).is_file())
            self.assertFalse(Path(file["path"]).is_absolute())

    def test_repair_synthetic_caption_preserves_audio_and_original(self):
        from local_speedup import speed_up
        from state import file_sha256
        from verify_export import grab_rgb, probe

        ff = require_ffmpeg()
        src = self.root / "generated.mp4"
        dest = self.root / "repaired.mp4"
        subprocess.run([
            ff, "-loglevel", "error", "-i", str(self.root / "fast_01.mp4"),
            "-vf", "drawbox=x=42:y=260:w=96:h=12:color=white:t=fill",
            "-c:v", "libx264", "-c:a", "copy", str(src),
        ], check=True)
        digest = file_sha256(src)
        speed_up(src, dest, 1.0, ff, subtitle_mask={"x": 0.1, "y": 0.78, "w": 0.8, "h": 0.14})
        self.assertEqual(file_sha256(src), digest)
        info = probe(ff, dest)
        self.assertTrue(info["has_audio"])
        self.assertAlmostEqual(info["duration"], 1, delta=0.05)
        self.assertGreater(grab_rgb(ff, src, 0.5, 180, 320)[(266 * 180 + 90) * 3], 220)
        frame = grab_rgb(ff, dest, 0.5, 720, 1280)
        center = (1064 * 720 + 360) * 3
        self.assertLess(frame[center], 30)
        self.assertGreater(frame[center + 2], 220)
        # The mask is timed in the native clip, even after changing the pacing.
        masked = self.root / "timed.mp4"
        speed_up(src, masked, 1.5, ff, subtitle_mask={
            "x": 0.1, "y": 0.78, "w": 0.8, "h": 0.14, "spans": [[0.4, 0.65]]})
        self.assertGreater(grab_rgb(ff, masked, 0.12, 720, 1280)[center], 220)
        self.assertLess(grab_rgb(ff, masked, 0.33, 720, 1280)[center], 30)
        self.assertGreater(grab_rgb(ff, masked, 0.54, 720, 1280)[center], 220)
        with self.assertRaisesRegex(ValueError, "原片已更换"):
            speed_up(src, masked, 1.5, ff, subtitle_mask={
                "x": 0.1, "y": 0.78, "w": 0.8, "h": 0.14, "clip_sha": "old"})


    @unittest.skipUnless(
        importlib.util.find_spec("pyJianYingDraft"), "optional pyJianYingDraft"
    )
    def test_draft(self):
        path = editing.draft(self.data, "demo", self.root)
        content = read(path / "draft_content.json")
        self.assertEqual(len(content["tracks"]), 4)
        self.assertEqual(content["duration"], 2000000)
        with self.assertRaises(ValueError):
            editing.draft(self.data, "demo", self.root)


class DraftDependencyTest(unittest.TestCase):
    def test_localappdata_fallback_without_pythonpath(self):
        from unittest.mock import patch

        with tempfile.TemporaryDirectory() as tmp:
            deps = Path(tmp) / "AIVideoTools/pydeps"
            deps.mkdir(parents=True)
            (deps / "pyJianYingDraft.py").write_text("fixture = True", encoding="utf-8")
            with (patch("machine_profile.LOCALAPPDATA", Path(tmp)),
                  patch.object(sys, "path", []), patch.dict(sys.modules)):
                sys.modules.pop("pyJianYingDraft", None)
                self.assertTrue(editing.draft_module().fixture)


class Styles(unittest.TestCase):
    def test_styles_follow_rounds(self):
        import jy_rounds as rounds

        for name in rounds.STYLES:
            style = rounds.preset(name)
            plan = build_plan(
                {
                    "edit_style": name,
                    "speedup": {"factor": 1},
                    "shots": [{"id": "a"}, {"id": "b"}],
                },
                {"a": 1, "b": 1},
                {},
                "card.jpg",
            )
            self.assertAlmostEqual(plan["total"], 2 + style["tail"])
            self.assertIn(f"{style['transition']:.2f}", rounds._r01(plan, "demo"))
            self.assertIn(str(style["font"]), rounds.subtitle_style(plan))
            self.assertIn(style["music"], rounds._r04(plan, "demo", None, False))
            self.assertIn(
                str(style["gain"]) + "dB", rounds._r04(plan, "demo", None, False)
            )
        with self.assertRaises(ValueError):
            rounds.preset("unknown")


class Delivery(unittest.TestCase):
    def test_verify_and_deliver(self):
        from unittest.mock import patch

        import campaign
        import delivery
        from orchestrator import save

        with (
            tempfile.TemporaryDirectory() as tmp,
            patch.object(delivery, "current", return_value={"assets": {}}),
        ):
            root = Path(tmp)
            final = root / "export.mp4"
            subprocess.run(
                [
                    require_ffmpeg(),
                    "-loglevel",
                    "error",
                    "-f",
                    "lavfi",
                    "-i",
                    "color=blue:s=720x1280:d=1:r=24",
                    "-f",
                    "lavfi",
                    "-i",
                    "sine=d=1",
                    "-c:v",
                    "libx264",
                    "-c:a",
                    "aac",
                    str(final),
                ],
                check=True,
            )
            edit = root / editing.EDIT
            save(edit / "inputs.json", {})
            (edit / "subtitles.srt").touch()
            save(
                edit / "rounds/r04_request.json",
                {
                    "round": "r04",
                    "expect": {
                        "width": 720,
                        "height": 1280,
                        "fps": 24,
                        "duration": 1,
                        "transitions": [],
                        "bgm": True,
                    },
                },
            )
            save(root / "episode.json", {"planned_duration": 30})
            record = delivery.verify(root, final)
            self.assertEqual(record["duration"]["delta_sec"], -29)
            self.assertIn("企划时长", [w["item"] for w in record["warnings"]])
            self.assertEqual(campaign.delivery_status(root), "verified")
            session = edit / "rounds/session.json"
            save(session, {"pending_export": {"requestId": "E2", "round": "r04"}})
            self.assertFalse(delivery.verified(root))
            with self.assertRaisesRegex(ValueError, "poll"):
                delivery.deliver(root, final, "test", "test", "test")
            save(session, {"tasks": [{"requestId": "E2", "kind": "export",
                                      "round": "r04", "status": "completed"}],
                           "exports": [{"round": "r04", "path": str(final), "requestId": "E2"}]})
            self.assertFalse(delivery.verified(root))
            with self.assertRaisesRegex(ValueError, "verify"):
                delivery.deliver(root, final, "test", "test", "test")
            delivery.verify(root, final)
            self.assertEqual(read(root / delivery.CHECK)["export_request_id"], "E2")
            with self.assertRaises(ValueError):
                delivery.deliver(root, final, "", "test", "test")
            delivery.deliver(root, final, "test", "test", "test")
            self.assertEqual(campaign.delivery_status(root), "delivered")
            self.assertEqual(read(root / delivery.OUT / "delivery.json")["duration"], record["duration"])
            (root / delivery.OUT / "封面.jpg").unlink()
            self.assertEqual(campaign.delivery_status(root), "stale")
            final.write_bytes(b"other")
            with self.assertRaises(ValueError):
                delivery.deliver(root, final, "test", "test", "test")
