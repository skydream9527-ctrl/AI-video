import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import aiv
import library

ROOT = Path(__file__).resolve().parents[1]


def sample_item(**overrides):
    item = {
        "schema": "ai-video-inspiration/v1",
        "id": "insp_01",
        "title": "只坐一分钟",
        "industry": "餐饮咖啡",
        "template": "hook_first",
        "hook": "进门前说好只坐一分钟",
        "plot_summary": "原本催着走的人，坐到窗边后主动把离开时间往后推。",
        "selling_point_kind": "product_feature",
        "selling_point_hint": "适合短暂停留的座位与环境",
        "audience": "附近上班族",
        "structure": "前后反差",
        "relationship": "同事",
        "emotion": "急躁到放松",
        "ending": "同伴笑着把杯子推回去",
        "difficulty": "中",
        "duration": 30,
        "estimated_shots": 4,
        "pacing_preset": "vlog_standard",
        "edit_style": "vlog",
        "tags": ["窗边", "下班", "反差"],
        "cast": [
            {
                "id": "A",
                "name": "小林",
                "role": "催着离开的同事",
                "personality": "急性子",
                "speech": "短句催促",
            },
            {
                "id": "B",
                "name": "阿宁",
                "role": "先坐下的同事",
                "personality": "慢热",
                "speech": "轻声回应",
            },
        ],
        "shots": [
            {
                "id": "shot_01",
                "purpose": "抛出钩子",
                "scene": "店门口内侧",
                "shot_type": "中景",
                "camera": "轻推",
                "action": "小林抬手看时间，示意只停一下",
                "cast": ["A", "B"],
                "say": [["A", "就坐一分钟", "playful"]],
            },
            {
                "id": "shot_02",
                "purpose": "进入座位",
                "scene": "靠窗座位",
                "shot_type": "近景",
                "camera": "固定",
                "action": "阿宁坐下，肩膀松下来",
                "cast": ["A", "B"],
                "say": [["B", "你先坐", "calm"]],
            },
            {
                "id": "shot_03",
                "purpose": "态度反转",
                "scene": "靠窗座位",
                "shot_type": "中近景",
                "camera": "缓移",
                "action": "小林把外套搭上椅背，不再看时间",
                "cast": ["A", "B"],
                "say": [["A", "那就再坐会儿", "relaxed"]],
            },
        ],
        "scene_needs": ["门口或入口", "可坐下的靠窗座位"],
        "adapt_notes": "改写时绑定该店已确认的座位或环境卖点，以及对应实拍。不要补写价格和营业时间。",
        "dialogue_preview": "就坐一分钟 / 那就再坐会儿",
    }
    item.update(overrides)
    return item


def write_library(folder: Path, items):
    items_dir = folder / "items"
    items_dir.mkdir(parents=True)
    for item in items:
        (items_dir / f"{item['id']}.json").write_text(
            json.dumps(item, ensure_ascii=False, indent=2), encoding="utf-8"
        )


class LibraryTests(unittest.TestCase):
    def test_repo_library_has_45_valid_items(self):
        items = library.load_items(ROOT / "library")
        library.validate_library(items)
        self.assertEqual(len(items), 45)
        self.assertEqual({item["id"] for item in items}, {f"insp_{i:02d}" for i in range(1, 46)})
        industries = {}
        for item in items:
            industries[item["industry"]] = industries.get(item["industry"], 0) + 1
        self.assertEqual(industries, library.INDUSTRY_COUNTS)
        for item in items:
            self.assertGreaterEqual(len(item["shots"]), 3)
            self.assertTrue(item["cast"])
            self.assertTrue(any(shot["say"] for shot in item["shots"]))

    def test_list_search_show(self):
        listed = library.list_items(industry="餐饮咖啡")
        self.assertTrue(listed)
        self.assertTrue(all(row["industry"] == "餐饮咖啡" for row in listed))
        found = library.search_items("下班")
        self.assertTrue(found)
        shown = library.show_item("insp_01")
        self.assertEqual(shown["id"], "insp_01")
        self.assertIn("shots", shown)
        self.assertIn("cast", shown)

    def test_render_writes_catalog_and_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            items = []
            n = 1
            for industry, count in library.INDUSTRY_COUNTS.items():
                for _ in range(count):
                    items.append(
                        sample_item(
                            id=f"insp_{n:02d}",
                            title=f"{industry}灵感{n}",
                            industry=industry,
                        )
                    )
                    n += 1
            write_library(folder, items)
            result = library.render(folder)
            catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
            page = (folder / "index.html").read_text(encoding="utf-8")
            self.assertEqual(result["count"], 45)
            self.assertEqual(len(catalog["items"]), 45)
            for item in items:
                self.assertIn(item["title"], page)

    def test_rejects_missing_field_duplicate_speaker_and_claim(self):
        bad_missing = sample_item()
        del bad_missing["hook"]
        with self.assertRaises(ValueError):
            library.validate_item(bad_missing, "insp_01.json")

        bad_speaker = sample_item()
        bad_speaker["shots"][0]["say"] = [["C", "我来说一句"]]
        with self.assertRaises(ValueError):
            library.validate_item(bad_speaker, "insp_01.json")

        bad_claim = sample_item(hook="这里全场五折还免费停车")
        with self.assertRaises(ValueError):
            library.validate_item(bad_claim, "insp_01.json")

        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_library(folder, [sample_item(id="insp_01")])
            duplicate = sample_item(id="insp_01", title="另一条")
            (folder / "items" / "insp_99.json").write_text(
                json.dumps(duplicate, ensure_ascii=False, indent=2), encoding="utf-8"
            )
            with self.assertRaises(ValueError):
                library.load_items(folder)

    def test_aiv_library_commands(self):
        listed = aiv.dispatch(aiv.parser().parse_args(["library", "list", "--industry", "洗浴SPA"]))
        self.assertEqual(listed["count"], 8)
        shown = aiv.dispatch(aiv.parser().parse_args(["library", "show", "insp_01"]))
        self.assertEqual(shown["id"], "insp_01")
        found = aiv.dispatch(aiv.parser().parse_args(["library", "search", "下班"]))
        self.assertGreaterEqual(found["count"], 1)


if __name__ == "__main__":
    unittest.main()
