import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import functools
import operator

import creative


class CreativeTest(unittest.TestCase):
    def test_brief(self):
        self.assertEqual(creative.brief(20, ["sp"])["pilot_count"], 2)
        with self.assertRaises(ValueError):
            creative.brief(0, [])

    def test_rank_and_select(self):
        rows = [
            {
                "id": f"i{i}",
                "title": str(i),
                "hook": "开始",
                "plot_summary": "剧情",
                "structure": "反转",
                "audience": "朋友",
                "ending": "包袱",
                "relationship": "同事",
                "difficulty": "中",
                "template": "hook_first",
                "duration": 32,
                "photo_refs": ["pic"],
                "primary_selling_point": "A" if i < 29 else "B",
                "scores": {**creative.WEIGHTS, "cost": i % 5},
            }
            for i in range(30)
        ]
        profile = {
            "photos": [{"id": "pic"}],
            "selling_points": [{"id": s, "status": "confirmed"} for s in "AB"],
        }
        cfg = creative.brief(20, ["A", "B"])
        ranked = creative.rank(rows, cfg, profile)
        selected, backup = creative.select(ranked, cfg)
        self.assertEqual((len(selected), len(backup)), (20, 10))
        self.assertIn("B", [s["primary_selling_point"] for s in selected])
        rows[0]["inspiration_id"] = "insp_01"
        self.assertEqual(
            next(r for r in creative.rank(rows, cfg, profile) if r["id"] == "i0")[
                "inspiration_id"
            ],
            "insp_01",
        )
        rows[0]["inspiration_id"] = "missing"
        with self.assertRaisesRegex(ValueError, "inspiration_id"):
            creative.rank(rows, cfg, profile)
        del rows[0]["inspiration_id"]
        rows[1]["scores"]["cost"] = 100
        with self.assertRaises(ValueError):
            creative.rank(rows, cfg, profile)

    def test_similar(self):
        a = {"id": "a", "series": "x", "relationship": "朋友", "hook": "终于下班了"}
        b = {**a, "id": "b", "hook": "终于下班啦！"}
        report = creative.similarities([a, b])
        self.assertIn("hook", report[0])
        self.assertNotIn("relationship", report[0])
        source = {"inspiration_id": "insp_01"}
        self.assertIn(
            "同源 insp_01",
            creative.similarities([dict(source, id="a"), dict(source, id="b")])[0],
        )
        # 换皮同母题（不同行业/不同词，但同样是赶时间→改口留下来）应被识别
        rush_a = {
            "id": "r1",
            "title": "蒸汽先到鼻尖",
            "hook": "泡十分钟就走",
            "plot_summary": "热气上来后改口说那就再待会儿",
        }
        rush_b = {
            "id": "r2",
            "title": "只坐一分钟",
            "hook": "就坐一分钟",
            "plot_summary": "坐下后自己说那就再坐会儿",
        }
        hits = creative.similarities([rush_a, rush_b])
        self.assertTrue(hits)
        self.assertIn("同母题 reluctant_stay", hits[0])

    def test_portfolio_diversity_objective_audit_and_small_campaign(self):
        profile = {
            "photos": [
                {"id": "clean_pic", "has_text": False, "has_screen": False},
                {"id": "text_pic", "has_text": True, "has_screen": False, "safe_crop": None},
            ],
            "selling_points": [
                {"id": "sp_01", "status": "confirmed"},
                {"id": "sp_02", "status": "confirmed"},
            ],
        }
        # 1. 小战役（target_count=1）允许 1 条候选，无需造假凑数
        small_cfg = creative.brief(1, ["sp_01"])
        one_idea = {
            "id": "solo_1",
            "title": "单条宣传",
            "template": "hook_first",
            "hook": "为什么老客偏挑工作日来？",
            "plot_summary": "拆解三步体验。",
            "structure": "反常识",
            "audience": "上班族",
            "ending": "指左下角",
            "relationship": "单人",
            "difficulty": "低",
            "duration": 30,
            "photo_refs": ["text_pic"],
            "primary_selling_point": "sp_01",
            "scores": {**creative.WEIGHTS},
        }
        ranked_small = creative.rank([one_idea], small_cfg, profile)
        self.assertEqual(len(ranked_small), 1)
        # 引用含字未裁切照片却给满分 assets=15，应触发客观评分校核提醒
        self.assertTrue(ranked_small[0]["_audit"]["score_alerts"])

        # 2. 组合多样性选片：4 条正式片从 6 条候选里选，不应全选同母题克隆项
        cfg4 = creative.brief(4, ["sp_01", "sp_02"])
        base = {
            "audience": "上班族",
            "structure": "结构",
            "relationship": "单人",
            "ending": "收尾",
            "difficulty": "低",
            "duration": 30,
            "photo_refs": ["clean_pic"],
            "cast_ids": ["A"],
        }
        pool = [
            {**base, "id": "c1", "title": "留人1", "template": "hook_first", "story_pattern": "reluctant_stay",
             "hook": "钩子1", "plot_summary": "剧情1", "primary_selling_point": "sp_01",
             "scores": {**creative.WEIGHTS}},
            {**base, "id": "c2", "title": "留人2", "template": "hook_first", "story_pattern": "reluctant_stay",
             "hook": "钩子2", "plot_summary": "剧情2", "primary_selling_point": "sp_01",
             "scores": {**creative.WEIGHTS, "cost": 4}},
            {**base, "id": "c3", "title": "留人3", "template": "hook_first", "story_pattern": "reluctant_stay",
             "hook": "钩子3", "plot_summary": "剧情3", "primary_selling_point": "sp_01",
             "scores": {**creative.WEIGHTS, "cost": 4}},
            {**base, "id": "c4", "title": "算账转化", "template": "storefront_progressive",
             "story_pattern": "budget_value_breakdown", "selling_point_kind": "decision_reason",
             "hook": "钩子4", "plot_summary": "剧情4", "primary_selling_point": "sp_02",
             "scores": {**creative.WEIGHTS, "cost": 3}},
            {**base, "id": "c5", "title": "感官猜谜", "template": "ambient_showcase",
             "story_pattern": "sensory_mystery", "hook": "钩子5", "plot_summary": "剧情5",
             "primary_selling_point": "sp_01", "scores": {**creative.WEIGHTS, "cost": 3}},
            {**base, "id": "c6", "title": "习惯反差", "template": "ip_series",
             "story_pattern": "habit_reversal", "hook": "钩子6", "plot_summary": "剧情6",
             "primary_selling_point": "sp_02", "scores": {**creative.WEIGHTS, "cost": 3}},
        ]
        ranked4 = creative.rank(pool, cfg4, profile)
        selected4, _ = creative.select(ranked4, cfg4)
        selected_ids = {s["idea_id"] for s in selected4}
        self.assertEqual(selected_ids, {"c1", "c4", "c5", "c6"})

    def test_batches(self):
        from orchestrator import batches

        for count in range(2, 21):
            rows = [{"id": i, "pilot": i < 2} for i in range(count)]
            groups = batches(rows, 4)
            self.assertEqual(functools.reduce(operator.iadd, groups, []), rows)
        self.assertEqual(list(map(len, groups)), [2, 4, 4, 5, 5])
