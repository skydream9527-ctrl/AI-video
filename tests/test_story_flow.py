"""Authoring, proof of place and beat continuity. No GPU or store mutations."""
import os
import sys
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pipeline"))
import aiv
import build_workflows
import creative
import edit_plan
import flow
import frames
import library
import orchestrator
import story_flow as story
import timeline
from orchestrator import read, save
from store_locator import write_project_file

STORE = ROOT / "视频项目/顺风顺水休闲洗浴"
SAMPLES = ROOT / "idea/顺风顺水_奇想季"


def run(*args):
    return aiv.dispatch(aiv.parser().parse_args(list(map(str, args))))


class StoryFlow(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        patcher = patch.dict(os.environ, {"AIVIDEO_MEDIA": ""})
        patcher.start()
        self.addCleanup(patcher.stop)
        self.root = Path(tmp.name) / "ep_01"
        self.ep = read(SAMPLES / "ep_01/episode.json")

    def test_library_text_only_search_duplicate_and_escaping(self):
        items = run("library", "stories", "恐龙")["items"]
        first = items[0]
        self.assertEqual(first["id"], "story_02")
        self.assertFalse(any(k in first for k in ("shots", "cast_ids")))
        self.assertIn("&lt;script&gt;", library.story_page([{**first, "hook": "<script>"}]))
        first.pop("cover")
        save(self.root / "stories.json", [first, first])
        with self.assertRaisesRegex(ValueError, "重复"):
            library.load_stories(self.root)
        save(self.root / "stories.json", [{**first, "ending": ""}])
        with self.assertRaisesRegex(ValueError, "ending"):
            library.load_stories(self.root)

    def test_stages_materialize_before_compiling(self):
        args = ("story", self.root, "--from-story", "story_01", "--store", STORE, "--point", "sp_04")
        self.assertEqual(run(*args)["stage"], 1)
        path = self.root / "episode.json"
        ep = read(path)
        self.assertTrue((self.root / story.PLOT).exists())
        self.assertFalse((self.root / story.BEATS).exists())
        with self.assertRaisesRegex(ValueError, "非空"):
            run(*args)
        self.assertEqual(read(path), ep)
        ep.update(cast_ids=self.ep["cast_ids"], story=self.ep["story"])
        save(path, ep)
        self.assertEqual(run("story", self.root)["stage"], 2)
        self.assertTrue((self.root / story.ROLES).is_file())
        self.assertFalse((self.root / orchestrator.SHOTS).exists())
        save(path, self.ep)
        self.assertEqual(run("story", self.root)["stage"], 3)
        self.assertEqual([r["status"] for r in flow.status_project(self.root)], ["done"] * 3 + ["missing"])
        save(path, {**self.ep, "ending": "改了结尾"})
        self.assertEqual(flow.status_project(self.root)[2]["status"], "missing")
        save(self.root / "07_交付/delivery.json", {})
        with self.assertRaisesRegex(ValueError, "交付记录"):
            run("story", self.root)

    def test_campaign_keeps_source_and_cannot_skip_cards(self):
        folder = self.root.parent / "campaign"
        folder.mkdir()
        write_project_file(folder, STORE, "试验")
        cfg = creative.setup(folder, 1, ["sp_04"], story_first=True)
        idea = {**{k: self.ep[k] for k in story.TEXT}, "id": "idea01", "story_id": "story_01",
                "duration": 34, "primary_selling_point": "sp_04", "template": "hook_first",
                "audience": "下班族", "relationship": "星际独客", "structure": "反转", "difficulty": "high",
                "photo_refs": ["photo_02"], "scores": creative.WEIGHTS}
        profile = read(STORE / "store_profile.json")
        ranked = creative.rank([idea], cfg, profile)
        item = creative.select(ranked, cfg)[0][0]
        self.assertTrue(item["story_first"])
        project = orchestrator.scaffold(folder, item)
        ep = read(project / "episode.json")
        self.assertEqual(ep["ending"], self.ep["ending"])
        self.assertEqual(ep["story"]["beats"], [])
        self.assertEqual(len(read(project / "video_flow.json")["stages"]), 4)
        ep.pop("story")
        with self.assertRaisesRegex(ValueError, "审批"):
            orchestrator.check_story(item, ep)
        with self.assertRaisesRegex(ValueError, "story_id"):
            creative.rank([{**idea, "story_id": "story_99999"}], cfg, profile)

    def test_missing_or_out_of_order_cards_fake_store_and_all_dialogue_rejected(self):
        self.root.mkdir()
        write_project_file(self.root, STORE, "样例")
        cases = [
            (lambda e: e.pop("story"), "剧情卡"),
            (lambda e: e["story"].update(roles={}), "角色卡"),
            (lambda e: e["shots"].pop(-4), "顺序"),
            (lambda e: e["shots"][0].update(beat_id="b2"), "顺序"),
            (lambda e: e["shots"][0].update(point="sp_04"), "幻想"),
            (lambda e: e["shots"][2].update(mode="comfy_t2i"), "实拍"),
            (lambda e: e.update(primary_selling_point="sp_08"), "主卖点"),
            (lambda e: [s.update(say=[["alien_guest", "只有对白"]]) for s in e["shots"]], "无台词"),
            (lambda e: e["shots"][0].pop("visual_check"), "visual_check"),
        ]
        for corrupt, message in cases:
            with self.subTest(message):
                ep = deepcopy(self.ep)
                corrupt(ep)
                save(self.root / "episode.json", ep)
                with self.assertRaisesRegex(ValueError, message):
                    run("story", self.root)
                self.assertFalse((self.root / orchestrator.SHOTS).exists())

    def test_examples_compile_to_real_workflows_and_timed_review(self):
        for n in ("ep_01", "ep_02"):
            with self.subTest(n):
                root = self.root.parent / n
                root.mkdir()
                ep = read(SAMPLES / n / "episode.json")
                write_project_file(root, STORE, ep["title"])
                save(root / "episode.json", ep)
                report = run("story", root)
                self.assertFalse(report["errors"])
                self.assertEqual(report["duration"]["actual_sec"], 34)
                data = read(root / orchestrator.SHOTS)
                self.assertLessEqual(data["planned_exposure_s"]["门店"], 5)
                jobs = list(frames.jobs(root))
                self.assertEqual(len(jobs), 11)
                self.assertEqual(sum(s["no_dialogue"] for s in data["shots"] if "no_dialogue" in s), 7)
                durations, asr = {}, {}
                for shot, (sid, beat, raw, _, wf, _) in zip(data["shots"], jobs):
                    self.assertEqual(beat["beat_id"], shot["beat_id"])
                    self.assertEqual(shot["story_kind"] == "fantasy", raw is None)
                    self.assertTrue(wf)
                    video = build_workflows.build(shot, data["spec"], True)
                    self.assertIn(shot["h3_prompt"], video["6"]["inputs"]["prompt"])
                    durations[sid] = shot["seconds"] / data["speedup"]["factor"]
                    asr[sid] = [dict(start=.1, end=1.8, text=line) for line in shot["lines"]]
                plan = edit_plan.build_plan(data, durations, asr, "tail.jpg")
                self.assertEqual(len(plan["transitions"]), 1)
                timeline.write(root / "06_剪映工程", plan, [])
                tracks = read(root / "06_剪映工程/timeline.json")["video_tracks"]
                self.assertEqual([t.get("beat_id") for t in tracks[:-1]], [s["beat_id"] for s in ep["shots"]])
                self.assertIn(ep["story"]["beats"][-1]["change"],
                              (root / "06_剪映工程/剧情核对.md").read_text(encoding="utf-8"))
