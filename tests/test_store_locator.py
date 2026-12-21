#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""单条测试通道（P0 ⑤）：门店三种来源、flow.py init --store、store_ref 下的编译与素材查找。"""
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "pipeline"))

import rules  # noqa: E402
from edit_plan import _shared_asset_dirs  # noqa: E402
from episode_compiler import compile_episode  # noqa: E402
from flow import init_project  # noqa: E402
from store_locator import find_store_dir, require_store_dir  # noqa: E402
from storyboard import ref_search_dirs  # noqa: E402


def make_store(root: Path) -> Path:
    store = root / "stores" / "demo"
    (store / "raw_photos").mkdir(parents=True)
    (store / "shared_assets").mkdir()
    (store / "store_profile.json").write_text(json.dumps({
        "store_name": "演示店", "style_lock": "warm spa interior, vertical 9:16, no text, no signage",
        "photos": [{"id": "photo_01", "file": "p1.jpg", "has_text": False}],
        "fact_guardrails": {"forbidden_claims": []},
    }, ensure_ascii=False), encoding="utf-8")
    (store / "cast_bible.json").write_text(json.dumps({"characters": [
        {"id": "guest", "name": "老客", "name_en": "the regular guest", "lock": "a relaxed man in a grey robe."},
    ]}, ensure_ascii=False), encoding="utf-8")
    return store


class FindStoreTest(unittest.TestCase):
    def test_three_sources_in_order(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            ep = store / "campaigns" / "c" / "episodes" / "ep_01"
            ep.mkdir(parents=True)
            self.assertEqual(find_store_dir(ep / "episode.json"), store.resolve())  # ① 批量：向上找

            local = root / "视频项目" / "独立单条"
            local.mkdir(parents=True)
            (local / "store_profile.json").write_text("{}", encoding="utf-8")
            self.assertEqual(find_store_dir(local), local.resolve())  # ② 项目自带门店档案

            ref = root / "视频项目" / "T01"
            ref.mkdir()
            self.assertIsNone(find_store_dir(ref))
            (ref / "project.json").write_text(json.dumps({"store_ref": "../../stores/demo"}), encoding="utf-8")
            self.assertEqual(find_store_dir(ref / "episode.json"), store.resolve())  # ③ store_ref

    def test_bad_ref_and_missing_store_fail_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            proj = Path(tmp) / "p"
            proj.mkdir()
            with self.assertRaises(SystemExit):
                require_store_dir(proj)
            (proj / "project.json").write_text(json.dumps({"store_ref": "../nowhere"}), encoding="utf-8")
            with self.assertRaises(SystemExit) as cm:
                find_store_dir(proj)
            self.assertIn("store_ref", str(cm.exception))


class SingleModeTest(unittest.TestCase):
    def test_init_with_store_then_compile(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            proj = root / "视频项目" / "T01_回归样片"
            res = init_project(proj, "回归样片", store=store)
            self.assertTrue(res["episode_created"])
            project = json.loads((proj / "project.json").read_text(encoding="utf-8"))
            self.assertEqual(project["store_ref"], "../../stores/demo")
            ep = json.loads((proj / "episode.json").read_text(encoding="utf-8"))
            self.assertEqual((ep["narrative_template"], ep["pacing_preset"]), ("hook_first", "vlog_standard"))
            self.assertEqual(rules.run("episode", ep), ([], []))  # 骨架默认时间不触发 R-H3-02

            # 再次 init 不覆盖已写好的创意源
            ep["title"] = "已改"
            (proj / "episode.json").write_text(json.dumps(ep, ensure_ascii=False), encoding="utf-8")
            self.assertFalse(init_project(proj, "回归样片", store=store)["episode_created"])
            self.assertEqual(json.loads((proj / "episode.json").read_text(encoding="utf-8"))["title"], "已改")

            ep["cast_ids"] = ["guest"]
            ep["shots"] = [{
                "id": "shot_01", "scene_name": "大堂", "scene_lock": "warm lobby", "first_frame_mode": "comfy_t2i",
                "cast_ids": ["guest"], "visual_action": "the guest smiles",
                "dialogues": [{"speaker_id": "guest", "text": "下班就来泡", "start_s": 0.5, "end_s": 2.6}],
            }]
            (proj / "episode.json").write_text(json.dumps(ep, ensure_ascii=False), encoding="utf-8")
            with redirect_stdout(io.StringIO()):
                result = compile_episode(proj / "episode.json")
            self.assertEqual(result["errors"], [])
            shots = json.loads((proj / "05_ComfyUI工作流" / "shots.json").read_text(encoding="utf-8"))
            self.assertIn("Exactly one figure in the entire frame: the regular guest", shots["shots"][0]["motion_prompt"])

    def test_assets_found_through_store_ref(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            store = make_store(root)
            proj = root / "视频项目" / "T01"
            init_project(proj, "T01", store=store)
            cards = proj / "02_剧情卡" / "story_cards.json"
            self.assertIn((store / "raw_photos").resolve(), [d.resolve() for d in ref_search_dirs(cards, proj)])
            self.assertIn((store / "shared_assets").resolve(), [d.resolve() for d in _shared_asset_dirs(proj)])


if __name__ == "__main__":
    unittest.main()
