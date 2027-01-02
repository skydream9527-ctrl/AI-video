import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import aiv
import orchestrator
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

    def test_status_shows_blocked_jianying_round(self):
        execute("approve", self.root, "plan", "--note", "test")
        rows = execute("batch", self.root, "--batch", 0)["episodes"]
        key, project = next(iter(rows.items()))
        session = Path(project["project"]) / "06_剪映工程/rounds/session.json"
        save(session, {"pending_switch": {"round": "r01", "receipt": {
            "projectId": "target", "switchFromProjectId": "source"
        }}})
        row = next(row for row in execute("status", self.root)["episodes"] if row["id"] == key)
        self.assertEqual(row["next_actions"], ["confirm_switch"])
        self.assertEqual(row["pending_switch"]["target_project"], "target")
        save(session, {"pending_export": {"round": "r02"}})
        row = next(row for row in execute("status", self.root)["episodes"] if row["id"] == key)
        self.assertEqual(row["next_actions"], ["poll"])
        self.assertEqual(row["pending_export"], "r02")

    def test_status_sends_new_edits_to_the_renderer(self):
        import delivery

        execute("approve", self.root, "plan", "--note", "test")
        rows = execute("batch", self.root, "--batch", 0)["episodes"]
        key, project = next(iter(rows.items()))
        root = Path(project["project"])
        save(root / "05_ComfyUI工作流/shots.json", {"shots": []})
        save(root / delivery.EDIT / "edit_plan.json", {"rounds": [{"id": "r01"}]})

        def step(delivered="pending", **receipt):
            save(root / "production.json", receipt)
            with (patch("campaign.delivery_status", return_value=delivered),
                  patch.object(delivery, "report", return_value={"video": "final.mp4"})):
                items = execute("status", self.root)["episodes"]
            return next(r for r in items if r["id"] == key)["next_actions"]

        # 没有剪映会话时不提示 submit；旧收据里的等待状态也不再指向剪映
        self.assertEqual(step(), ["edit"])
        self.assertEqual(step(waiting="edit_in_jianying"), ["edit"])
        self.assertEqual(step(waiting="review_delivery"), ["edit"])
        self.assertEqual(step("verified"), ["review_delivery"])
        # 成片已通过验收时，卡住的剪映任务和旧错误都不挡交付
        save(root / delivery.EDIT / "rounds/session.json", {"pending_edit": {"requestId": "E", "round": "r01"}})
        self.assertEqual(step("verified", error="旧错误"), ["review_delivery"])
        self.assertEqual(step(), ["poll"])
        # 成片可交付时仍要看得到剪映精修走到哪一步
        save(root / delivery.EVIDENCE, {"renderer": "ffmpeg"})
        save(root / delivery.EDIT / "rounds/session.json", {"tasks": [{"round": "r01", "status": "completed"}]})
        self.assertEqual(step("verified"), ["review_delivery"])
        with patch("campaign.delivery_status", return_value="verified"):
            report = execute("status", self.root)
        self.assertEqual(next(r for r in report["episodes"] if r["id"] == key)["jianying"]["next"], "export")
        self.assertIn("剪映精修　r01　export", orchestrator.status_text(report))

    def test_cpu_workers_isolate_failure_and_preserve_order(self):
        from threading import Barrier
        from production_guard import episode

        execute("approve", self.root, "plan", "--note", "test")
        projects = execute("batch", self.root, "--batch", 0)["episodes"]
        first, second = projects
        sync = Barrier(2, timeout=5)

        def advance(folder, item, args):
            sync.wait()
            if item["id"] == first:
                raise ValueError("bad script")
            return {"ready": "ok"}

        args = [self.root, "--stage", "compile", "--batch", 0, "--jobs", 2]
        with patch("orchestrator.advance", side_effect=advance), patch("production_guard.gpu") as gpu:
            result = execute("run", *args)
            gpu.assert_not_called()
        self.assertEqual(list(result["episodes"]), [first, second])
        self.assertEqual(result["exit_code"], 5)
        self.assertEqual(result["episodes"][second], {"ready": "ok"})
        root = Path(projects[first]["project"])
        receipt = root / "production.json"
        with episode(root):
            blocked = execute("resume", *args, "--failed")
            with self.assertRaisesRegex(ValueError, "已有任务"):
                execute("render", root)
        self.assertEqual(list(blocked["episodes"]), [first])
        self.assertIn("已有任务", blocked["episodes"][first]["error"])
        self.assertEqual(read(receipt)["error"], "bad script")
        for stage in ("firstframe", "video", "all"):
            with self.assertRaisesRegex(ValueError, "串行"):
                execute("run", self.root, "--stage", stage, "--batch", 0, "--jobs", 2)

    def test_missing_pilots_do_not_hide_firstframe_failure(self):
        execute("approve", self.root, "plan", "--note", "test")
        rows = read(self.root / "campaign_plan.json")["episodes"]
        item = next(row for row in rows if not row["pilot"])
        project = orchestrator.scaffold(self.root, item)
        save(project / "production.json", {"stage": "firstframe", "error": "interrupted"})
        with patch("gates.waiting", return_value="verify_media"):
            report = execute("status", self.root)
        self.assertEqual(report["errors"], 1)
        row = next(r for r in report["episodes"] if r["id"] == item["id"])
        self.assertEqual(row["next_actions"], ["verify_media"])
        self.assertIn("firstframe 异常　interrupted", orchestrator.status_text(report))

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

        from hybrid_fixture import simulate_seedvr2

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
                run("run", "--stage", "compile", "--batch", batch, "--jobs", 4)
                frames = run(
                    "run", "--stage", "firstframe", "--batch", batch, expected=6
                )
                for key, r in projects.items():
                    self.assertTrue(frames[key].get("sheets"))
                    execute("pick", r["project"], "shot_01", 1)
                if full:
                    run("resume", "--stage", "video", "--batch", batch)
                    plans = run("resume", "--stage", "edit", "--batch", batch, "--jobs", 2, expected=6)
                else:
                    plans = run("resume", "--stage", "all", "--batch", batch, expected=6)
                for key, r in projects.items():
                    self.assertEqual(plans[key].get("waiting"), "review_delivery", plans[key])
                    path = Path(r["project"])
                    self.assertFalse((path / "06_剪映工程/rounds").exists())
                    self.assertIn("expect", read(path / "06_剪映工程/edit_plan.json"))
                    if batch or key != next(iter(projects)):
                        execute("deliver", path, "--video", plans[key]["video"], "--visual", "test",
                                "--content", "test", "--promotion", "test")
                        continue
                    # 首集改交剪映人工导出，确认精修版仍可替换 ffmpeg 成片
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
            patch("production_guard.GPU_LOCK", self.store / "test.lock"),
            patch.object(bridge, "comfy_status", return_value={"ok": True}),
            patch.object(bridge, "stage", return_value={"name": "sample.jpg"}),
            patch("hybrid_1080.submit", side_effect=simulate_seedvr2),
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
