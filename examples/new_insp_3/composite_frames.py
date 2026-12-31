import sys
from collections import deque
from pathlib import Path

import numpy as np
import onnxruntime as ort

sys.path.insert(0, r"E:/video/examples/new_insp_3/tools/pylib")
from PIL import Image, ImageFilter

MODEL = str(Path.home() / "AppData/Local/Temp/u2net_human_seg.onnx")
if not Path(MODEL).exists():
    MODEL = r"E:/video/examples/new_insp_3/tools/u2net_human_seg.onnx"
sess = ort.InferenceSession(MODEL, providers=["CPUExecutionProvider"])


def load_mask(img):
    w, h = img.size
    im = img.convert("RGB").resize((320, 320), Image.BILINEAR)
    arr = np.asarray(im).astype(np.float32) / 255.0
    mean = np.array([0.485, 0.456, 0.406], dtype=np.float32)
    std = np.array([0.229, 0.224, 0.225], dtype=np.float32)
    arr = (arr - mean) / std
    arr = np.transpose(arr, (2, 0, 1))[None].astype(np.float32)
    out = sess.run(None, {sess.get_inputs()[0].name: arr})[0][0, 0]
    out = (out - out.min()) / (out.max() - out.min() + 1e-8)
    m = Image.fromarray((out * 255).astype(np.uint8)).resize((w, h), Image.BILINEAR)
    ma = np.array(m) > 128
    lbl = np.zeros(ma.shape, dtype=np.int32)
    cur = 0
    best = 0
    best_size = 0
    H, W = ma.shape
    for y in range(H):
        for x in range(W):
            if ma[y, x] and lbl[y, x] == 0:
                cur += 1
                q = deque([(y, x)])
                lbl[y, x] = cur
                cnt = 0
                while q:
                    cy, cx = q.popleft()
                    cnt += 1
                    for ny, nx in ((cy - 1, cx), (cy + 1, cx), (cy, cx - 1), (cy, cx + 1)):
                        if 0 <= ny < H and 0 <= nx < W and ma[ny, nx] and lbl[ny, nx] == 0:
                            lbl[ny, nx] = cur
                            q.append((ny, nx))
                if cnt > best_size:
                    best_size = cnt
                    best = cur
    clean = (lbl == best).astype(np.float32)
    return Image.fromarray((clean * 255).astype(np.uint8)).filter(ImageFilter.GaussianBlur(1.8))


def extract_person(src_path, crop_rel=None):
    im = Image.open(src_path).convert("RGB")
    if crop_rel:
        w, h = im.size
        im = im.crop((int(w * crop_rel[0]), int(h * crop_rel[1]), int(w * crop_rel[2]), int(h * crop_rel[3])))
    m = load_mask(im)
    ys, xs = np.where(np.array(m) > 40)
    x0, x1, y0, y1 = xs.min(), xs.max(), ys.min(), ys.max()
    pad = 8
    x0 = max(0, x0 - pad)
    y0 = max(0, y0 - pad)
    x1 = min(im.width, x1 + pad)
    y1 = min(im.height, y1 + pad)
    return im.crop((x0, y0, x1, y1)), m.crop((x0, y0, x1, y1))


def crop_bg(src, crop, size=(544, 960)):
    im = Image.open(src).convert("RGB")
    if crop:
        x, y, w, h = crop["x"] * im.width, crop["y"] * im.height, crop["w"] * im.width, crop["h"] * im.height
        im = im.crop((int(x), int(y), int(x + w), int(y + h)))
    tw, th = size
    s = max(tw / im.width, th / im.height)
    im2 = im.resize((int(im.width * s + 0.5), int(im.height * s + 0.5)), Image.LANCZOS)
    l = (im2.width - tw) // 2
    t = (im2.height - th) // 2
    return im2.crop((l, t, l + tw, t + th))


def compose(bg, person, pmask, target_h, cx_ratio, bottom_ratio=1.0, flip=False, warm=1.0):
    out = bg.copy().convert("RGBA")
    fg = person.transpose(Image.FLIP_LEFT_RIGHT) if flip else person
    m = pmask.transpose(Image.FLIP_LEFT_RIGHT) if flip else pmask
    s = target_h / fg.height
    nw = int(fg.width * s)
    fg = fg.resize((nw, target_h), Image.LANCZOS)
    m = m.resize((nw, target_h), Image.BILINEAR)
    arr = np.array(fg).astype(np.float32)
    arr[..., 0] *= 1.0 + 0.06 * warm
    arr[..., 2] *= 1.0 - 0.08 * warm
    fg = Image.fromarray(np.clip(arr, 0, 255).astype(np.uint8)).convert("RGBA")
    fg.putalpha(m)
    px = int(544 * cx_ratio - nw / 2)
    py = int(960 * bottom_ratio - target_h)
    out.alpha_composite(fg, (max(-nw // 4, min(544 - nw // 4, px)), py))
    return out.convert("RGB")
