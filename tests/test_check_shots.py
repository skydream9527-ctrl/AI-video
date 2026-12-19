import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "pipeline"))

from check_shots import check  # noqa: E402

STYLE = "warm bathhouse, no text"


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
            "audio_prompt": "Audio: A says 牛哥，角都累歪了！",
            "lines": ["牛哥，角都累歪了！"],
        }],
    }
    for key, value in overrides.items():
        if isinstance(value, dict) and isinstance(data.get(key), dict):
            data[key].update(value)
        else:
            data[key] = value
    return data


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
        data["shots"][0]["kf_prompt"] = STYLE
        errors, _ = check(data)
        self.assertTrue(any("characters" in e for e in errors), errors)

    def test_i2v_needs_first_frame(self):
        data = shots_data()
        data["shots"][0]["first_frame"] = ""
        self.assertTrue(check(data, i2v=True)[0])
        self.assertFalse(check(data, i2v=False)[0])

    def test_warnings(self):
        data = shots_data()
        data["shots"][0]["lines"] = ["这一句台词实在是太长了肯定超过十二个字了"]
        data["shots"][0]["audio_prompt"] = "Audio: about 15-20% faster than normal conversation."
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


if __name__ == "__main__":
    unittest.main()
