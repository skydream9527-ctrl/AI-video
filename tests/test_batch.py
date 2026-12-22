import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import aiv
from creative import WEIGHTS
from orchestrator import read, save


def execute(*args):
    return aiv.dispatch(aiv.parser().parse_args(list(map(str, args))))


class Campaign(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        store = self.store = Path(tmp.name)
        pic = next(
            Path(__file__).resolve().parents[1].glob("stores/*/raw_photos/photo_02*")
        )
        execute(
            "store", store, "--name", "sample", "--feature", "浴池", "--photos", pic
        )
        info = read(store / "store_profile.json")
        info["style_lock"] = "warm cinema, no text"
        info["photos"][0].update(
            area="池",
            scene_type="pool",
            visible_objects=["池"],
            visual_anchors=["蓝色"],
            generation_risk="low",
            has_screen=False,
            has_text=False,
            camera_options=["pan"],
            usable_as=["i2v_first_frame"],
        )
        info["selling_points"][0].update(status="confirmed", source_note="fixture")
        save(store / "store_profile.json", info)
        execute("approve", store, "store", "--note", "test")
        execute("create", store, "test", "--count", 20, "--points", "sp_01")
        self.root = store / "campaigns/test"
        rows = [
            {
                "id": f"i{i}",
                "title": f"sample {i}",
                "template": "hook_first",
                "hook": f"Question {i}",
                "plot_summary": "plot",
                "structure": "compare",
                "relationship": "friends",
                "ending": "end",
                "audience": "adults",
                "difficulty": "low",
                "duration": 30,
                "photo_refs": ["photo_01"],
                "primary_selling_point": "sp_01",
                "scores": WEIGHTS,
            }
            for i in range(40)
        ]
        save(self.root / "creative_pool.json", {"ideas": rows})
        execute("plan", self.root)

    def test_gates(self):
        root = self.root
        self.assertEqual(execute("batch", root, "--batch", 0)["exit_code"], 6)
        execute("approve", root, "plan", "--note", "test")
        self.assertEqual(execute("batch", root, "--batch", 0)["exit_code"], 0)
        self.assertEqual(len(list(root.glob("episodes/*/episode.json"))), 2)
        self.assertEqual(execute("batch", root, "--batch", 1)["exit_code"], 6)
        with self.assertRaises(ValueError):
            execute("approve", root, "pilot", "--note", "test")
        cfg = read(root / "brief.json")
        save(root / "brief.json", {**cfg, "attempt_limit": 1})
        self.assertEqual(
            execute("batch", root, "--batch", 0)["waiting"], "approve_plan"
        )

    def test_simulated_production(self):
        import os
        import shutil
        import subprocess
        import uuid
        from unittest.mock import patch

        import bridge
        import orchestrator
        from ffmpeg_path import require_ffmpeg

        source = self.store / "fixture.mp4"
        subprocess.run(
            [
                require_ffmpeg(),
                "-loglevel",
                "error",
                "-f",
                "lavfi",
                "-i",
                "color=blue:s=180x320:d=2:r=24",
                "-f",
                "lavfi",
                "-i",
                "sine=d=2",
                "-c:v",
                "libx264",
                "-c:a",
                "aac",
                str(source),
            ],
            check=True,
        )

        def submit(wf, out, timeout, meta):
            meta["prompt_id"] = str(uuid.uuid4())
            dest = Path(out) / "render.mp4"
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, dest)
            return [str(dest)]

        def simulate(folder, full):
            execute("approve", folder, "plan", "--note", "test")

            def run(cmd, *args, expected=0):
                r = execute(cmd, folder, *args)
                self.assertEqual(r["exit_code"], expected, str(r)[:970])
                return r["episodes"]

            cfg = read(folder / "brief.json")
            groups = orchestrator.batches(
                read(folder / "campaign_plan.json")["episodes"], cfg["batch_size"]
            )
            for batch, group in enumerate(groups):
                projects = run("batch", "--batch", batch)
                self.assertEqual(len(group), len(projects))
                for r in projects.values():
                    ep = Path(r["project"]) / "episode.json"
                    save(
                        ep,
                        {
                            **read(ep),
                            "shots": [
                                {
                                    "scene": "A blue pool",
                                    "action": "Light reflects in water",
                                    "mode": "photo_crop",
                                    "photo": "photo_01",
                                    "cast": [],
                                    "point": "sp_01",
                                    "say": [],
                                }
                            ],
                        },
                    )
                if batch and not full:
                    run("run", "--stage", "compile", "--batch", batch)
                    continue
                frames = run(
                    "run", "--stage", "firstframe", "--batch", batch, expected=6
                )
                for key, r in projects.items():
                    self.assertTrue(frames[key].get("sheets"))
                    execute("pick", r["project"], "shot_01", 1)
                plans = run("resume", "--stage", "all", "--batch", batch, expected=6)
                for key, r in projects.items():
                    self.assertEqual(plans[key].get("waiting"), "edit_in_jianying")
                    path = Path(r["project"])
                    export = path / "mock_export.mp4"
                    subprocess.run(
                        [
                            require_ffmpeg(),
                            "-loglevel",
                            "error",
                            "-i",
                            str(path / "04_切片视频/fast/fast_01.mp4"),
                            "-c:v",
                            "copy",
                            "-af",
                            "volume=-3dB",
                            "-c:a",
                            "aac",
                            str(export),
                        ],
                        check=True,
                    )
                    execute("verify", path, "--video", export)
                    execute(
                        "deliver",
                        path,
                        "--video",
                        export,
                        "--visual",
                        "test",
                        "--content",
                        "test",
                        "--promotion",
                        "test",
                    )
                run("resume", "--stage", "edit", "--batch", batch)
                if batch == 0:
                    execute("approve", folder, "pilot", "--note", "test")
            report = execute("status", folder)
            self.assertEqual(report["delivered"], cfg["target_count"] if full else 2)
            self.assertTrue(all(r["compiled"] for r in report["episodes"]))
            self.assertEqual(
                execute("stats", folder)["total"]["attempts"], report["delivered"]
            )

        with (
            patch.object(bridge, "comfy_status", return_value={"ok": True}),
            patch.object(bridge, "stage", return_value={"name": "sample.jpg"}),
            patch.object(bridge, "run_workflow", side_effect=submit),
            patch.object(bridge.qa_shot, "transcribe", return_value=[]),
        ):
            full = bool(os.environ.get("AIVIDEO_STRESS"))
            simulate(self.root, full)
            if full:
                for count in (5, 15):
                    execute(
                        "create",
                        self.store,
                        str(count),
                        "--count",
                        count,
                        "--points",
                        "sp_01",
                    )
                    folder = self.root.parent / str(count)
                    save(
                        folder / "creative_pool.json",
                        {
                            "ideas": read(self.root / "creative_pool.json")["ideas"][
                                : 2 * count
                            ]
                        },
                    )
                    execute("plan", folder)
                    simulate(folder, True)


class Replay(unittest.TestCase):
    def test_history(self):
        import timeline
        from edit_plan import build_plan

        projects = list(
            Path(__file__)
            .resolve()
            .parents[1]
            .glob("stores/*/campaigns/*动物*/episodes/ep_*")
        )
        self.assertEqual(len(projects), 5)
        total = 0
        for ep in projects:
            shots = read(ep / "05_ComfyUI工作流/shots.json")
            qa = {
                s["id"]: read(ep / "03_分镜/qa" / f"fast_{i:02d}.asr.json")
                for i, s in enumerate(shots["shots"], 1)
            }
            plan = build_plan(
                shots,
                {k: v["duration"] for k, v in qa.items()},
                {k: v["segments"] for k, v in qa.items()},
                None,
            )
            self.assertTrue(timeline.srt(plan["subtitles"]))
            total += len(qa)
        self.assertEqual(total, 25)
