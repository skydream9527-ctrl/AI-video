import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, r"E:/video/examples/new_insp_3/tools/pylib")
sys.path.insert(0, r"E:/video/examples/new_insp_3")
sys.path.insert(0, r"E:/video/pipeline")

from PIL import Image, ImageFilter
import composite_frames as C
import frames

B = Path(r"E:/video/视频项目/顺风顺水休闲洗浴/新灵感独立3条")


def person_from(path, bbox):
    im = Image.open(path).convert("RGB")
    m = C.load_mask(im)
    x0, y0, x1, y1 = bbox
    ma = np.array(m)
    mask_full = np.zeros_like(ma)
    mask_full[y0:y1, x0:x1] = ma[y0:y1, x0:x1]
    mm = Image.fromarray(mask_full).filter(ImageFilter.GaussianBlur(1.2))
    return im.crop((x0, y0, x1, y1)), mm.crop((x0, y0, x1, y1))


p_sit = person_from(B / "ep_02_工牌还在外套先飞/02_素材/first_frames/shot_07_firstframe.jpg", (148, 465, 392, 740))
p_deck = person_from(
    B / "ep_01_同一晚两种耗法/02_剧情卡/候选/shot_03/f4d6531cc27a37e2ece1c8c969a166cd561f434aa9ed681e7f2e3e498aec38fa/03.jpg",
    (258, 398, 378, 538),
)
p_point = person_from(B / "ep_03_肩峰抬到一半僵住/02_素材/first_frames/shot_01_firstframe.jpg", (195, 165, 398, 545))

bg_pool = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_02_photo_02_20261213-182411.jpg"
bg_fan = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_07_photo_07_20261213-182429.jpg"
bg_lounge = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_03_photo_03_20261213-182415.jpg"
fan_crop = {"x": 0.0, "y": 0.02, "w": 0.84, "h": 0.94}
lounge_crop = {"x": 0.0, "y": 0.12, "w": 0.39, "h": 0.88}

# (ep, sid, bg, crop, person_tuple, target_h, cx, bottom_ratio, flip, warm)
plan = [
    ("ep_01_同一晚两种耗法", "shot_01", bg_pool, None, p_sit, 470, 0.34, 0.93, False, 0.4),
    ("ep_01_同一晚两种耗法", "shot_03", bg_pool, None, p_deck, 225, 0.64, 0.558, False, 0.4),
    ("ep_01_同一晚两种耗法", "shot_06", bg_fan, fan_crop, p_sit, 400, 0.68, 0.98, False, 1.5),
    ("ep_01_同一晚两种耗法", "shot_07", bg_lounge, lounge_crop, p_sit, 470, 0.36, 0.98, False, 1.0),
    ("ep_01_同一晚两种耗法", "shot_08", bg_fan, fan_crop, p_sit, 420, 0.64, 0.99, True, 1.5),
    ("ep_02_工牌还在外套先飞", "shot_03", bg_pool, None, p_sit, 490, 0.40, 0.95, False, 0.4),
    ("ep_02_工牌还在外套先飞", "shot_08", bg_fan, fan_crop, p_sit, 410, 0.68, 0.99, False, 1.5),
    ("ep_03_肩峰抬到一半僵住", "shot_02", bg_pool, None, p_deck, 235, 0.56, 0.558, False, 0.4),
    ("ep_03_肩峰抬到一半僵住", "shot_04", bg_fan, fan_crop, p_point, 500, 0.62, 0.99, False, 1.5),
]

for ep, sid, bg, crop, (p, m), th, cx, br, flip, warm in plan:
    root = B / ep
    img = C.compose(C.crop_bg(bg, crop), p, m, th, cx, br, flip, warm)
    folder = next(f for s, b, r, dirs, wf, f in frames.jobs(root, [sid]))
    dest = folder / "03.jpg"
    img.save(dest, quality=95)
    rec = frames.pick(root, sid, 3)
    print(ep[:5], sid, "picked 3", rec["sha256"][:12])

# verify all 21 shots ready across all 3 episodes
for ep in sorted(B.iterdir()):
    if not ep.is_dir():
        continue
    notready = [s for s, b, r, dirs, wf, f in frames.jobs(ep, None) if not frames.ready(ep, s, f)]
    print(ep.name, "not_ready =", notready)
