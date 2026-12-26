import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))
import aiv
import library
import library_intake

ROOT = Path(__file__).resolve().parents[1]


def sample_item(**overrides):
    item = {
        "schema": "ai-video-inspiration/v2",
        "id": "insp_01",
        "title": "只坐一分钟",
        "industry": "餐饮咖啡",
        "template": "hook_first",
        "core_idea": "用一句只坐一分钟的约定，拍出窗边座位如何把赶路的人留下来。卖点落在可短暂停留的座位与环境。",
        "hook": "进门前说好只坐一分钟",
        "plot_summary": "原本催着走的人，坐到窗边后主动把离开时间往后推。",
        "selling_point_kind": "product_feature",
        "selling_point": "店里有能让人短暂坐下、把节奏放慢的座位与窗边环境，适合路过停留而不是只能外带。",
        "selling_point_hint": "适合短暂停留的座位与环境",
        "scene_desc": "从店门口内侧走到靠窗座位。门口光线偏亮，窗边有可坐下的位置，两人从站着催促转到坐下停留。",
        "dialogue_desc": "小林先用短句限定停留时间，阿宁不争辩只让他坐下。坐下后小林自己改口，对话从催促转到愿意多留一会儿。",
        "lines_desc": "就坐一分钟：抛出时间限制。你先坐：把催促换成邀请。那就再坐会儿：主角自己推翻开场约定。",
        "audience": "附近上班族",
        "structure": "前后反差",
        "relationship": "同事",
        "emotion": "急躁到放松",
        "ending": "同伴笑着把杯子推回去",
        "difficulty": "中",
        "duration": 30,
        "estimated_shots": 3,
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
                "description": "三十岁上下的上班族，外套还没脱，说话快，进门就看时间。表面催促，坐下后才会承认自己也累。",
            },
            {
                "id": "B",
                "name": "阿宁",
                "role": "先坐下的同事",
                "personality": "慢热",
                "speech": "轻声回应",
                "description": "同龄同事，动作慢半拍，不跟小林抢话。她先坐下，用轻声把对方从赶路状态里带出来。",
            },
        ],
        "shots": [
            {
                "id": "shot_01",
                "purpose": "抛出钩子",
                "scene": "店门口内侧",
                "scene_desc": "店门口内侧偏亮，两人刚进门还站着，身后能看见通向座位的过道。",
                "shot_type": "中景",
                "camera": "轻推",
                "action": "小林抬手看时间，示意只停一下",
                "cast": ["A", "B"],
                "say": [["A", "就坐一分钟", "playful"]],
                "line_desc": "小林用玩笑口吻抛出只坐一分钟，先把停留时间说死。",
            },
            {
                "id": "shot_02",
                "purpose": "进入座位",
                "scene": "靠窗座位",
                "scene_desc": "靠窗座位有自然光，桌面干净，阿宁坐下后肩线放松，窗外街景虚化。",
                "shot_type": "近景",
                "camera": "固定",
                "action": "阿宁坐下，肩膀松下来",
                "cast": ["A", "B"],
                "say": [["B", "你先坐", "calm"]],
                "line_desc": "阿宁不接催促，只轻声让对方先坐，把对话从赶路拉回座位。",
            },
            {
                "id": "shot_03",
                "purpose": "态度反转",
                "scene": "靠窗座位",
                "scene_desc": "同一靠窗座位，小林把外套搭上椅背，窗边光线落在两人中间，赶路感已经散掉。",
                "shot_type": "中近景",
                "camera": "缓移",
                "action": "小林把外套搭上椅背，不再看时间",
                "cast": ["A", "B"],
                "say": [["A", "那就再坐会儿", "relaxed"]],
                "line_desc": "小林自己改口，承认可以再坐一会儿，完成从催促到停留的反转。",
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
        seeds = [
            item
            for item in items
            if item["id"] in {f"insp_{i:02d}" for i in range(1, 46)}
        ]
        self.assertEqual(len(seeds), 45)
        industries = {}
        for item in seeds:
            industries[item["industry"]] = industries.get(item["industry"], 0) + 1
        self.assertEqual(
            industries,
            {
                "洗浴SPA": 8,
                "餐饮咖啡": 8,
                "美业美发": 6,
                "零售便利": 5,
                "健身运动": 4,
                "亲子教育": 4,
                "酒店民宿": 4,
                "汽车服务": 3,
                "诊所口腔": 3,
            },
        )
        self.assertEqual(library.check()["count"], len(items))
        for item in items:
            self.assertEqual(item["schema"], "ai-video-inspiration/v2")
            self.assertGreaterEqual(len(item["shots"]), 3)
            self.assertTrue(item["cast"])
            self.assertTrue(any(shot["say"] for shot in item["shots"]))
            for key in (
                "core_idea",
                "selling_point",
                "scene_desc",
                "dialogue_desc",
                "lines_desc",
            ):
                self.assertTrue(item[key].strip(), item["id"])
            idea = item["core_idea"].strip()
            self.assertIn(idea[-1], "。！？")
            self.assertIn(
                idea.count("。") + idea.count("！") + idea.count("？"),
                (1, 2),
            )
            for person in item["cast"]:
                self.assertTrue(person["description"].strip(), item["id"])
            for shot in item["shots"]:
                self.assertTrue(shot["scene_desc"].strip(), item["id"])
                self.assertTrue(shot["line_desc"].strip(), item["id"])

    def test_audit_uses_actual_shot_cast_and_flags_duration(self):
        item = sample_item(duration=40)
        for shot in item["shots"]:
            shot.update(cast=["A"], say=[["A", "我坐会儿"]])
        item["shots"][1].update(cast=[], say=[])
        with patch.object(library, "load_items", return_value=[item]):
            report = library.run("audit", industry="餐饮咖啡")
            self.assertEqual(library.run("audit", industry="洗浴SPA")["count"], 0)
        self.assertEqual(report["solo_ids"], ["insp_01"])
        self.assertEqual(report["multi_cast_shots"], 0)
        self.assertEqual(report["no_dialogue_shots"], 1)
        self.assertEqual(report["empty_cast_shots"], 1)
        self.assertEqual(report["timing_review"][0]["suggested_shots"], 4)
        self.assertEqual(report["sources"], {"未标注": 1})

    def test_solo_pitch_pack(self):
        report = library.run("preview", str(ROOT / "examples/spa_solo_batch.json"))
        self.assertEqual(report["written"], 0)
        audit = report["audit"]
        self.assertEqual(audit["multi_cast_shots"], 0)
        self.assertEqual(audit["timing_review"], [])
        self.assertEqual(len(audit["solo_ids"]), audit["count"])
        self.assertGreaterEqual(audit["no_dialogue_shots"], audit["count"])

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
        self.assertIn("core_idea", shown)
        self.assertIn("selling_point", shown)
        self.assertIn("scene_desc", shown)
        self.assertIn("dialogue_desc", shown)
        self.assertIn("lines_desc", shown)

    def test_render_writes_catalog_and_page(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            items = library.load_items()
            write_library(folder, items)
            result = library.render(folder)
            catalog = json.loads((folder / "catalog.json").read_text(encoding="utf-8"))
            page = (folder / "index.html").read_text(encoding="utf-8")
            self.assertEqual(result["count"], len(items))
            self.assertEqual(len(catalog["items"]), len(items))
            for row, item in zip(catalog["items"], items):
                self.assertEqual(row["core_idea"], item["core_idea"])
                self.assertEqual(row["selling_point"], item["selling_point"])
            for item in items:
                self.assertIn(item["title"].replace("<", r"\u003c"), page)
            self.assertIn("核心思路", page)
            self.assertIn("核心卖点", page)
            self.assertIn("场景描述", page)
            self.assertIn("对话描述", page)
            self.assertIn("台词描述", page)
            self.assertIn("人物描述", page)

    def test_rejects_missing_field_duplicate_speaker_and_claim(self):
        bad_missing = sample_item()
        del bad_missing["hook"]
        with self.assertRaises(ValueError):
            library.validate_item(bad_missing, "insp_01.json")

        bad_card = sample_item()
        del bad_card["core_idea"]
        with self.assertRaises(ValueError):
            library.validate_item(bad_card, "insp_01.json")

        bad_idea = sample_item(core_idea="只有半句没有收束")
        with self.assertRaises(ValueError):
            library.validate_item(bad_idea, "insp_01.json")

        long_idea = sample_item(core_idea="第一句。第二句。第三句。")
        with self.assertRaises(ValueError):
            library.validate_item(long_idea, "insp_01.json")

        unfinished = sample_item(core_idea="第一句。第二句还没收住")
        with self.assertRaises(ValueError):
            library.validate_item(unfinished, "insp_01.json")

        for key in ("selling_point", "scene_desc", "dialogue_desc", "lines_desc"):
            missing = sample_item()
            del missing[key]
            with self.assertRaises(ValueError):
                library.validate_item(missing, "insp_01.json")

        missing_line = sample_item()
        del missing_line["shots"][0]["line_desc"]
        with self.assertRaises(ValueError):
            library.validate_item(missing_line, "insp_01.json")

        bad_cast = sample_item()
        del bad_cast["cast"][0]["description"]
        with self.assertRaises(ValueError):
            library.validate_item(bad_cast, "insp_01.json")

        bad_shot = sample_item()
        del bad_shot["shots"][0]["scene_desc"]
        with self.assertRaises(ValueError):
            library.validate_item(bad_shot, "insp_01.json")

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
        listed = aiv.dispatch(
            aiv.parser().parse_args(["library", "list", "--industry", "洗浴SPA"])
        )
        self.assertGreaterEqual(listed["count"], 8)
        shown = aiv.dispatch(aiv.parser().parse_args(["library", "show", "insp_01"]))
        self.assertEqual(shown["id"], "insp_01")
        found = aiv.dispatch(aiv.parser().parse_args(["library", "search", "下班"]))
        self.assertGreaterEqual(found["count"], 1)


class IntakeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.folder = Path(tmp.name)
        write_library(self.folder, [sample_item(id="insp_99")])
        library.render(self.folder)
        self.batch = self.folder / "batch.json"
        self.row = sample_item(
            title="把旧书铺留给下雨天",
            industry="独立书店",
            plot_summary="推门避雨，听见邻居在读一本诗集。",
        )
        self.row.pop("id")
        self.write(self.row)

    def write(self, *items):
        self.batch.write_text(
            json.dumps(
                {
                    "schema": library_intake.BATCH_SCHEMA,
                    "source": "Grok",
                    "batch_id": "rain_01",
                    "items": items,
                }
            ),
            encoding="utf-8",
        )

    def run_cli(self, action):
        with patch.object(library, "LIBRARY_DIR", self.folder):
            return aiv.dispatch(
                aiv.parser().parse_args(["library", action, str(self.batch)])
            )

    def snapshot(self):
        return {
            f.name: f.read_bytes()
            for f in self.folder.rglob("*")
            if f.is_file() and f != self.batch
        }

    def test_preview_add_retry_and_trace(self):
        original = self.snapshot()
        preview = self.run_cli("preview")
        self.assertEqual(self.snapshot(), original)
        self.assertTrue(preview["similar"])
        self.assertEqual(preview["audit"]["count"], len(preview["proposed"]))
        proposed = preview["proposed"][0]
        self.assertEqual(proposed["inspiration_id"], "insp_100")
        self.assertEqual(len(proposed["multi_cast_shots"]), 3)
        self.assertEqual(proposed["same_shots"]["seconds"], 30)
        self.assertEqual(self.run_cli("import")["written"], 1)
        self.assertEqual(self.snapshot()["insp_99.json"], original["insp_99.json"])
        self.assertEqual(library.check(self.folder)["industries"]["独立书店"], 1)
        self.assertEqual(
            library.search_items("rain_01", self.folder)[0]["id"], "insp_100"
        )
        self.assertEqual(library.search_items("rain_01", self.folder, "餐饮咖啡"), [])
        self.assertEqual(
            [i["id"] for i in library.list_items(folder=self.folder)],
            ["insp_99", "insp_100"],
        )
        after = self.snapshot()
        self.assertEqual(self.run_cli("import")["written"], 0)
        self.assertEqual(self.snapshot(), after)
        self.write(dict(self.row, title="另一个故事", hook="想买一把旧伞"))
        with self.assertRaisesRegex(ValueError, "批号"):
            self.run_cli("import")
        self.assertEqual(self.snapshot(), after)

    def test_example_can_enter_an_isolated_copy_of_the_initial_library(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            write_library(folder, library.load_items()[:45])
            sample = ROOT / "examples/grok_batch.json"
            preview = library_intake.intake(sample, folder=folder)
            self.assertEqual(preview["proposed"][0]["inspiration_id"], "insp_46")
            self.assertEqual(preview["written"], 0)
            self.assertEqual(library_intake.intake(sample, True, folder)["written"], 1)
            self.assertEqual(library.check(folder)["count"], 46)
            self.assertEqual(library_intake.intake(sample, True, folder)["written"], 0)
            self.assertEqual(
                library.show_item("insp_46", folder)["origin"]["source"], "Grok"
            )

    def test_invalid_second_row_and_conflicts_leave_library_intact(self):
        before = self.snapshot()
        for bad in (
            {"id": "insp_99"},
            {"title": "只坐一分钟"},
            {"cast": [None]},
            {"template": []},
            {"tags": [None]},
            {"estimated_shots": 5},
            {"plot_summary": "店里有免费停车"},
            {"shots": [None] * 3},
            {"origin": {}},
            {"title": "   "},
            {"duration": False},
        ):
            self.write(self.row, {**self.row, **bad})
            with self.assertRaisesRegex(ValueError, "第 2 条"):
                self.run_cli("import")
            self.assertEqual(self.snapshot(), before)

    def test_publish_failure_rolls_back_new_files(self):
        before = self.snapshot()
        replace = Path.replace

        def fail_page(src, dest):
            if dest.name == "index.html":
                raise OSError("写入失败")
            return replace(src, dest)

        with patch.object(Path, "replace", fail_page), self.assertRaises(OSError):
            self.run_cli("import")
        self.assertEqual(self.snapshot(), before)
        with library.writer(self.folder), self.assertRaisesRegex(ValueError, "写入"):
            self.run_cli("import")

    def test_duplicates_and_page_safety(self):
        item = dict(self.row, title="雨天</script><b>读诗", duration=40)
        self.write(item, item)
        result = self.run_cli("import")
        self.assertEqual(result["written"], 1)
        self.assertEqual(result["skipped"][0]["existing"], "insp_100")
        self.assertTrue(result["proposed"][0]["review_shot_count"])
        page = self.folder / "index.html"
        self.assertNotIn("</script><b>", page.read_text(encoding="utf-8"))
        page.write_text("changed", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "index.html"):
            library.check(self.folder)


if __name__ == "__main__":
    unittest.main()
