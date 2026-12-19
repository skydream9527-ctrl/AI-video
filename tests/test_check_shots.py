import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from check_shots import check  # noqa: E402

STYLE = "warm bathhouse, no text"
# 与 campaign.py 编译出的 audio_prompt 同构：带计划时间锚点、句间静默、无 BGM
AUDIO = (
    "Audio: A (natural Mandarin voice) speaks exactly one short line in Mandarin Chinese, "
    "clearly and naturally, only once, at a normal conversational pace with crisp articulation, "
    "beginning around 0.4s and finishing before 2.6s: 牛哥，角都累歪了！ "
    "COMPLETE SILENCE between and after spoken lines. No background music, no score, no singing."
)


def shots_data(**overrides):
    data = {
        "spec": {"width": 544, "height": 960, "fps": 24, "frames": 243, "steps": 6},
        "speedup": {"factor": 1.7, "method": "setpts=PTS/1.7 + atempo=1.7"},
        "style": STYLE,
        "characters": {"A": "Monkey King with a golden circlet.", "shared": "Both wear grey bathrobes."},
        "dialogue_style": "normal conversational pace, crisp articulation",
        "shots": [{
            "id": "shot_01", "seed": 1, "first_frame": "a.jpg",
            "kf_prompt": STYLE + " Monkey King with a golden circlet. Both wear grey bathrobes.",
            "motion_prompt": "handheld approach to the storefront entrance, slow push in",
            "audio_prompt": AUDIO,
            "lines": ["牛哥，角都累歪了！"],
        }],
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return data


def _two_line_audio(first="牛哥，角都累歪了！", second="不碍事", first_end=2.6, second_start=2.9):
    return (
        f"Audio: A speaks beginning around 0.4s and finishing before {first_end}s: {first} "
        f"Then B speaks beginning around {second_start}s and finishing before 4.0s: {second} "
        "No background music."
    )


class CheckShotsTest(unittest.TestCase):
    def test_valid_data_passes(self):
        self.assertEqual(check(shots_data(), i2v=True), ([], []))

    def test_frames_off_grid(self):
        errors, _ = check(shots_data(spec={"frames": 240}))
        self.assertTrue(any("17k+5" in e for e in errors), errors)

    def test_speedup_factor_range(self):
        errors, _ = check(shots_data(speedup={"factor": 2.5}))
        self.assertTrue(any("speedup.factor" in e for e in errors), errors)
        self.assertFalse(any("speedup" in e for e in check(shots_data(speedup={}), need_speedup=False)[0]))

    def test_method_must_mention_factor(self):
        _, warnings = check(shots_data(speedup={"method": "setpts=PTS/1.5"}))
        self.assertTrue(any("speedup.method" in w for w in warnings), warnings)

    def test_kf_prompt_must_start_with_style(self):
        data = shots_data()
        data["shots"][0]["kf_prompt"] = "cold clinic. Monkey King with a golden circlet. Both wear grey bathrobes."
        errors, _ = check(data)
        self.assertTrue(any("style" in e for e in errors), errors)

    def test_character_copy_must_be_verbatim(self):
        data = shots_data()
        s = data["shots"][0]
        s["kf_prompt"] = STYLE + " Monkey King with a golden headband. Both wear grey bathrobes."
        errors, _ = check(data)
        self.assertTrue(any("characters.A" in e for e in errors), errors)

    def test_some_character_must_appear(self):
        data = shots_data()
        s = data["shots"][0]
        s["kf_prompt"] = STYLE
        errors, _ = check(data)
        self.assertTrue(any("characters" in e for e in errors), errors)

    def test_i2v_needs_first_frame(self):
        data = shots_data()
        data["shots"][0]["first_frame"] = ""
        self.assertTrue(check(data, i2v=True)[0])
        self.assertFalse(check(data, i2v=False)[0])

    def test_warnings(self):
        data = shots_data()
        line = "这一句台词确实是太长了点啊"  # 13 字：偏长但仍能断成两行
        data["shots"][0]["lines"] = [line]
        data["shots"][0]["audio_prompt"] = (
            "Audio: A speaks at a pace about 15-20% faster than normal conversation, "
            f"beginning around 0.4s and finishing before 2.6s: {line}"
        )
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertTrue(any("台词" in w for w in warnings), warnings)
        self.assertTrue(any("二次提速" in w for w in warnings), warnings)

    def test_empty_shots(self):
        errors, _ = check(shots_data(shots=[]))
        self.assertTrue(any("shots" in e for e in errors), errors)

    def test_chinese_speed_words_warn(self):
        data = shots_data()
        data["shots"][0]["audio_prompt"] = "Audio: 角色A语速加快，说得快一点：牛哥，角都累歪了！"
        _, warnings = check(data)
        self.assertTrue(any("二次提速" in w for w in warnings), warnings)

    def test_opening_storefront_warning(self):
        data = shots_data()
        data["shots"][0]["motion_prompt"] = "interior massage room, slow push in"
        _, warnings = check(data)
        self.assertTrue(any("门头递进" in w for w in warnings), warnings)

    def test_missing_lines_warns(self):
        data = shots_data()
        del data["shots"][0]["lines"]
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertTrue(any("lines" in w for w in warnings), warnings)

    def test_hook_first_template_skips_storefront_warning(self):
        data = shots_data(narrative_template="hook_first")
        data["shots"][0]["motion_prompt"] = "interior massage room, slow push in"
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertFalse(any("门头递进" in w for w in warnings), warnings)

    def test_factor_one_is_allowed_for_ambient(self):
        data = shots_data(speedup={"factor": 1.0, "method": "original 1.0x speed + scale to 720x1280"})
        errors, warnings = check(data, i2v=True)
        self.assertEqual((errors, warnings), ([], []))

    def test_fact_guardrails_blocks_forbidden_claim(self):
        data = shots_data(fact_guardrails={"forbidden_claims": ["免费体验"]})
        data["shots"][0]["lines"] = ["今天免费体验！"]
        errors, _ = check(data)
        self.assertTrue(any("事实边界禁词" in e for e in errors), errors)


class EditabilityTest(unittest.TestCase):
    """剪映可剪辑性预检：字幕文本、断行、语音锚点、镜头数。"""

    def test_line_must_appear_in_audio_prompt(self):
        data = shots_data()
        data["shots"][0]["audio_prompt"] = "Audio: A says 牛哥，角都累歪了。"
        errors, _ = check(data)
        self.assertTrue(any("没有逐字出现在 audio_prompt" in e for e in errors), errors)

    def test_subtitle_must_fit_two_lines(self):
        data = shots_data()
        line = "一二三四，五六七八，九十一二三四"  # 14 字 + 2 个标点 → 断成 3 行
        data["shots"][0]["lines"] = [line]
        data["shots"][0]["audio_prompt"] = (
            f"Audio: A speaks beginning around 0.4s and finishing before 2.6s: {line}"
        )
        errors, _ = check(data)
        self.assertTrue(any("3 行" in e for e in errors), errors)

    def test_tail_anchor_must_respect_tail_reserve(self):
        data = shots_data()
        data["shots"][0]["audio_prompt"] = (
            "Audio: A speaks beginning around 0.4s and finishing before 9.8s: 牛哥，角都累歪了！"
        )
        errors, _ = check(data)
        self.assertTrue(any("片尾安全线" in e for e in errors), errors)

    def test_anchor_overlap_is_error(self):
        data = shots_data()
        data["shots"][0]["lines"] = ["牛哥，角都累歪了！", "不碍事"]
        data["shots"][0]["audio_prompt"] = _two_line_audio(second_start=2.0)
        errors, _ = check(data)
        self.assertTrue(any("重叠" in e for e in errors), errors)

    def test_short_gap_warns_about_subtitle_collision(self):
        # 1.7x 下两句只隔 0.3s：字幕前后各留 0.2s，变速后仍会贴在一起
        data = shots_data()
        data["shots"][0]["lines"] = ["牛哥，角都累歪了！", "不碍事"]
        data["shots"][0]["audio_prompt"] = _two_line_audio()
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertTrue(any("只隔" in w for w in warnings), warnings)

    def test_missing_anchor_warns(self):
        data = shots_data()
        data["shots"][0]["audio_prompt"] = "Audio: A says 牛哥，角都累歪了！"
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertTrue(any("时间锚点" in w for w in warnings), warnings)

    def test_anchor_count_mismatch_warns(self):
        data = shots_data()
        data["shots"][0]["lines"] = ["牛哥，角都累歪了！", "不碍事"]
        data["shots"][0]["audio_prompt"] = (
            "Audio: A speaks beginning around 0.4s and finishing before 2.6s: 牛哥，角都累歪了！ "
            "Then B says 不碍事"
        )
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertTrue(any("一一对应" in w for w in warnings), warnings)

    def test_too_many_shots_exceed_attach_budget(self):
        data = shots_data()
        base = data["shots"][0]
        data["shots"] = [dict(base, id=f"shot_{i:02d}", seed=i) for i in range(1, 11)]  # 10 段 + 尾卡 > 10
        errors, _ = check(data)
        self.assertTrue(any("附件预算" in e for e in errors), errors)

    def test_opening_card_takes_one_attachment_slot(self):
        data = shots_data(opening_card={"file": "门头.jpg", "duration": 0.8, "mode": "prepend"})
        base = data["shots"][0]
        data["shots"] = [dict(base, id=f"shot_{i:02d}", seed=i) for i in range(1, 10)]  # 9 段 + 片头 + 尾卡
        errors, _ = check(data)
        self.assertTrue(any("附件预算" in e for e in errors), errors)

    def test_eight_shots_with_opening_card_fits(self):
        data = shots_data(opening_card={"file": "门头.jpg", "duration": 0.8, "mode": "prepend"})
        base = data["shots"][0]
        data["shots"] = [dict(base, id=f"shot_{i:02d}", seed=i) for i in range(1, 9)]
        errors, _ = check(data)
        self.assertEqual(errors, [])

    def test_no_dialogue_shot_should_be_marked(self):
        data = shots_data()
        del data["shots"][0]["lines"]
        _, warnings = check(data)
        self.assertTrue(any("no_dialogue" in w for w in warnings), warnings)
        data["shots"][0]["no_dialogue"] = True
        errors, warnings = check(data)
        self.assertEqual(errors, [])
        self.assertFalse(any("no_dialogue" in w for w in warnings), warnings)

    def test_no_dialogue_conflicts_with_lines(self):
        data = shots_data()
        data["shots"][0]["no_dialogue"] = True
        errors, _ = check(data)
        self.assertTrue(any("矛盾" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
