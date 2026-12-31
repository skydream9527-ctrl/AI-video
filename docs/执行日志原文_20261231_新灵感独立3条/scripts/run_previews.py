import sys
from pathlib import Path

import numpy as np
import sys
sys.path.insert(0, r"E:/video/examples/new_insp_3/tools/pylib")
from PIL import Image, ImageFilter

sys.path.insert(0, r"E:/video/examples/new_insp_3")
import composite_frames as C

B = Path(r"E:/video/视频项目/顺风顺水休闲洗浴/新灵感独立3条")
OUT = Path(r"E:/video/examples/new_insp_3/previews2")
OUT.mkdir(exist_ok=True)


def person_from(path, bbox):
    im = Image.open(path).convert("RGB")
    m = C.load_mask(im)
    x0, y0, x1, y1 = bbox
    ma = np.array(m)
    mask_full = np.zeros_like(ma)
    mask_full[y0:y1, x0:x1] = ma[y0:y1, x0:x1]
    from PIL import ImageFilter
    mm = Image.fromarray(mask_full).filter(ImageFilter.GaussianBlur(1.2))
    return im.crop((x0, y0, x1, y1)), mm.crop((x0, y0, x1, y1))


P1 = B / "ep_02_工牌还在外套先飞/02_素材/first_frames/shot_07_firstframe.jpg"
P2 = B / "ep_01_同一晚两种耗法/02_剧情卡/候选/shot_03/f4d6531cc27a37e2ece1c8c969a166cd561f434aa9ed681e7f2e3e498aec38fa/03.jpg"
P3 = B / "ep_03_肩峰抬到一半僵住/02_素材/first_frames/shot_01_firstframe.jpg"
P4 = B / "ep_02_工牌还在外套先飞/02_剧情卡/候选/shot_03/af3efda56f2d451bb1fc42fcf7364db1042de81fc1b78fb7c31623727732756a/02.jpg"

# sit_bed: seated knees slightly out, hands on lap -> cut at bottom thigh line naturally
p_sit = person_from(P1, (148, 465, 392, 740))
# cross_leg pool candidate 03: small seated full body on pool deck (264,402)-(371,535)
p_deck = person_from(P2, (258, 398, 378, 538))
# point shoulder (right hand raised pointing at shoulder)
p_point = person_from(P3, (195, 165, 398, 545))
# cross_leg on far pool rim (0,319)-(120,572): left edge touches border, skip for closeup

bg_pool = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_02_photo_02_20261213-182411.jpg"
bg_fan = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_07_photo_07_20261213-182429.jpg"
bg_lounge = r"E:/video/视频项目/顺风顺水休闲洗浴/raw_photos/photo_03_photo_03_20261213-182415.jpg"

fan_crop = {"x": 0.0, "y": 0.02, "w": 0.84, "h": 0.94}
lounge_crop = {"x": 0.0, "y": 0.12, "w": 0.39, "h": 0.88}

# For pool: place seated man on granite foreground edge (bottom ~0.88-0.95 of frame)
# For fan room: bed occupies y=0.55..1.0, place man sitting on right/left side of bed (bottom 0.98, right of center, below fan)
# For lounge: place sitting on foreground bed edge on left/center (bottom 0.98)
specs = [
    ("ep_01_同一晚两种耗法", "shot_01", bg_pool, None, p_sit, 470, 0.34, 0.93, False, 0.4),
    ("ep_01_同一晚两种耗法", "shot_03", bg_pool, None, p_deck, 300, 0.62, 0.86, False, 0.4),
    ("ep_01_同一晚两种耗法", "shot_06", bg_fan, fan_crop, p_sit, 400, 0.68, 0.98, False, 1.5),
    ("ep_01_同一晚两种耗法", "shot_07", bg_lounge, lounge_crop, p_sit, 470, 0.42, 0.98, False, 1.0),
    ("ep_01_同一晚两种耗法", "shot_08", bg_fan, fan_crop, p_sit, 420, 0.64, 0.99, True, 1.5),
    ("ep_02_工牌还在外套先飞", "shot_03", bg_pool, None, p_sit, 490, 0.40, 0.95, False, 0.4),
    ("ep_02_工牌还在外套先飞", "shot_08", bg_fan, fan_crop, p_sit, 410, 0.68, 0.99, False, 1.5),
    ("ep_03_肩峰抬到一半僵住", "shot_02", bg_pool, None, p_deck, 310, 0.50, 0.87, False, 0.4),
    ("ep_03_肩峰抬到一半僵住", "shot_04", bg_fan, fan_crop, p_point, 450, 0.62, 0.99, False, 1.5),
]

for ep, sid, bg, crop, (p, m), th, cx, br, flip, warm in specs:
    out = C.compose(C.crop_bg(bg, crop), p, m, th, cx, br, flip, warm)
    out.save(OUT / f"{ep[:5]}_{sid}.jpg", quality=94)
print("previews2 done")
