"""林投與刺葵的貼圖。葉片、果序與兩種樹幹照著照片畫，林投果取自照片。

用法：python crown_art.py <照片資料夾> <輸出資料夾>
每格 1024，葉片由上緣（基部）到下緣（葉尖）。
"""

import sys
from pathlib import Path

import cv2
import numpy as np

N, S = 1024, 2  # 每格像素、超取樣


def finish(colour, cover, bump):
    size = (N, N)
    colour = cv2.resize(colour.astype("f4"), size, interpolation=cv2.INTER_AREA)
    return np.clip(colour, 0, 1), cv2.resize(cover.astype("f4"), size, interpolation=cv2.INTER_AREA), cv2.resize(bump.astype("f4"), size, interpolation=cv2.INTER_AREA)


def sword(tint, seed, dead=False):
    """林投葉：長劍形，中肋凹、兩側各一道折，葉緣有往前的刺，後三分之一漸尖。"""
    rng, n = np.random.default_rng(seed), N * S
    y, x = np.mgrid[:n, :n] / n
    t = np.clip((y - 0.02) / 0.96, 0, 1)
    half = 0.24 * np.interp(t, [0, 0.03, 0.12, 0.55, 0.85, 1], [1.05, 1.0, 1.0, 0.86, 0.36, 0.0])
    wave = 0.012 * np.sin(5 * t + seed)
    off = (x - 0.5 - wave)
    u = np.abs(off) / np.maximum(half, 1e-4)
    cover = ((np.abs(off) < half) & (y > 0.02) & (y < 0.98)).astype(np.uint8)
    for side in (-1, 1):
        for q in np.arange(0.05, 0.93, 0.0125) + rng.uniform(-0.002, 0.002, 71):
            h = 0.24 * np.interp(q, [0, 0.03, 0.12, 0.55, 0.85, 1], [1.05, 1.0, 1.0, 0.86, 0.36, 0.0])
            cx, cy = 0.5 + 0.012 * np.sin(5 * q + seed) + side * h, 0.02 + 0.96 * q
            cv2.fillPoly(cover, [np.rint(np.array([[cx - side * 0.004, cy - 0.004], [cx - side * 0.004, cy + 0.003], [cx + side * 0.015, cy + 0.009]]) * n).astype(int)], 1)
    rows = np.interp(np.arange(n), np.linspace(0, n, 220), rng.normal(0, 1, 220))
    vein = rows[np.clip((off / np.maximum(half, 1e-4) * 0.24 + 0.5) * n, 0, n - 1).astype(int)]
    blot = cv2.resize(rng.normal(0, 1, (24, 24)).astype("f4"), (n, n), interpolation=cv2.INTER_CUBIC)
    shade = 1 + 0.06 * vein + 0.07 * blot + 0.18 * np.exp(-((u - 0.5) / 0.16) ** 2) - 0.30 * np.exp(-((u / 0.05) ** 2)) - 0.10 * (u > 0.93)
    base = np.array(tint) / 255
    colour = base ** 2.2 * shade[..., None]
    pale = np.clip(0.16 - t, 0, 1)[..., None] * 4
    tip = np.clip((t - 0.86) / 0.14, 0, 1)[..., None]
    colour = colour * (1 - 0.6 * pale) + np.array((0.45, 0.46, 0.28)) * 0.6 * pale
    if not dead:
        colour = colour * (1 - 0.7 * tip) + np.array((0.24, 0.17, 0.07)) * 0.7 * tip
    bump = 0.5 * np.exp(-((u - 0.5) / 0.3) ** 2) + 0.04 * vein
    return finish(np.clip(colour, 0, 1) ** (1 / 2.2), cover, bump)


def feather(tint, seed, dead=False):
    """刺葵葉：羽狀全裂，小葉窄長、往前斜，基部的變成刺。"""
    rng, n = np.random.default_rng(seed), N * S
    colour, cover, bump = np.zeros((n, n, 3), "f4"), np.zeros((n, n), np.uint8), np.zeros((n, n), "f4")
    base = np.array(tint) / 255.0
    colour[:] = base
    order = [(q, side) for q in np.linspace(0.05, 0.955, 40) for side in (-1, 1)]
    for q, side in order:
        t = q + rng.uniform(-0.006, 0.006)
        reach = 0.44 * np.interp(t, [0.05, 0.12, 0.2, 0.55, 0.85, 1], [0.10, 0.18, 0.75, 1.0, 0.70, 0.34]) * rng.uniform(0.9, 1.06)
        lean = np.radians(np.interp(t, [0, 0.6, 1], [58, 47, 16]) + rng.uniform(-6, 6))  # 和葉軸的夾角
        a = np.array([0.5, 0.02 + 0.93 * t])
        way = np.array([side * np.sin(lean), np.cos(lean)])
        if dead and rng.random() < 0.25:
            continue
        reach = min(reach, 0.965 * (1 - a[1]) / max(way[1], 0.05) if way[1] > 0 else reach)
        cross = np.array([-way[1], way[0]])
        wide = 0.0145 * min(1, 0.35 + t * 4)
        shape = np.array([a - cross * wide * 0.7, a + way * reach * 0.35 - cross * wide, a + way * reach, a + way * reach * 0.35 + cross * wide, a + cross * wide * 0.7])
        tone = base * rng.uniform(0.86, 1.14)
        cv2.fillPoly(colour, [np.rint(shape * n).astype(int)], tone.tolist())
        cv2.fillPoly(cover, [np.rint(shape * n).astype(int)], 1)
        fold = np.array([a, a + way * reach])
        cv2.line(colour, *[tuple(int(v) for v in p * n) for p in fold], (tone * 1.22).tolist(), 2 * S)
        cv2.line(bump, *[tuple(int(v) for v in p * n) for p in fold], -1.0, 4 * S)
    for y in range(int(0.0 * n), int(0.97 * n)):
        w = int(n * np.interp(y / n, [0, 0.1, 1], [0.017, 0.010, 0.002]))
        colour[y, n // 2 - w : n // 2 + w + 1] = np.array((0.52, 0.56, 0.28)) if not dead else base * 0.9
        cover[y, n // 2 - w : n // 2 + w + 1] = 1
    return finish(colour, cover, cv2.GaussianBlur(bump, (0, 0), 1.5 * S))


def fruit(photo):
    """林投果：照片中央的一顆，去掉光影，改成將熟時的黃綠色。"""
    k = photo.shape[1] / 640
    cx, cy, r = 308 * k, 218 * k, 112 * k
    crop = photo[int(cy - r) : int(cy + r), int(cx - r) : int(cx + r), ::-1] / 255.0
    crop = cv2.resize(crop.astype("f4"), (N, N))
    lin = crop ** 2.2
    grey = lin.mean(-1)
    flat = grey / cv2.GaussianBlur(grey, (0, 0), 130)
    tone = np.clip(flat, 0.15, 2.0)[..., None]
    low, high = np.array((0.10, 0.11, 0.02)), np.array((0.42, 0.40, 0.09))
    mix = np.clip((tone - 0.5) / 1.0, 0, 1)
    colour = (low * (1 - mix) + high * mix) * (0.55 + 0.45 * tone)
    return np.clip(colour, 0, 1) ** (1 / 2.2), np.ones((N, N), "f4"), cv2.GaussianBlur(tone[..., 0].astype("f4"), (0, 0), 4) * 1.5


def berries(seed):
    """刺葵果序：橙色細梗從基部散開，結滿橙黃到黑紫的小果。"""
    rng, n = np.random.default_rng(seed), N * S
    colour, cover, bump = np.full((n, n, 3), (0.78, 0.40, 0.08), "f4"), np.zeros((n, n), np.uint8), np.zeros((n, n), "f4")
    for k in range(38):
        a = rng.normal(0, 0.36)
        line = [np.array([0.5, 0.03])]
        for i in range(12):
            a *= 0.93
            line.append(line[-1] + 0.074 * rng.uniform(0.7, 1.05) * np.array([np.sin(a), np.cos(a)]))
        pts = np.rint(np.clip(line, 0.02, 0.97) * n).astype(int)
        cv2.polylines(colour, [pts], False, (0.80, 0.42, 0.08), 5 * S)
        cv2.polylines(cover, [pts], False, 1, 5 * S)
        for p in pts[4:]:
            for _ in range(3):
                c = np.clip(p + rng.normal(0, 13 * S, 2), 0.02 * n, 0.97 * n).astype(int)
                tone = np.array((0.86, 0.46, 0.08)) if rng.random() < 0.85 else np.array((0.16, 0.09, 0.09))
                tone = tone * rng.uniform(0.75, 1.1)
                cv2.ellipse(colour, tuple(int(v) for v in c), (9 * S, 13 * S), 0, 0, 360, tone.tolist(), -1)
                cv2.ellipse(cover, tuple(int(v) for v in c), (9 * S, 13 * S), 0, 0, 360, 1, -1)
                cv2.circle(colour, (int(c[0] - 3 * S), int(c[1] - 4 * S)), 3 * S, np.minimum(tone * 1.4, 1).tolist(), -1)
    return finish(colour, cover, bump)


def sheet(cells, out, name):
    colour, alpha, bump = np.zeros((2 * N, 2 * N, 3), "f4"), np.zeros((2 * N, 2 * N), "f4"), np.zeros((2 * N, 2 * N), "f4")
    for i, (c, a, b) in enumerate(cells):
        r, k = divmod(i, 2)
        part = np.s_[r * N : (r + 1) * N, k * N : (k + 1) * N]
        colour[part], alpha[part], bump[part] = c, a, b
    save(colour, alpha, 9 * bump, out, name)


def save(colour, alpha, bump, out, name):
    dx, dy = cv2.Sobel(bump, cv2.CV_32F, 1, 0), cv2.Sobel(bump, cv2.CV_32F, 0, 1)
    n = np.dstack([-dx, dy, np.ones_like(dx)])
    n /= np.linalg.norm(n, axis=-1, keepdims=True)
    rgba = np.dstack([colour[..., ::-1], alpha]) if alpha is not None else colour[..., ::-1]
    cv2.imwrite(str(out / f"{name}.png"), np.rint(rgba * 255).astype(np.uint8))
    cv2.imwrite(str(out / f"{name}_n.png"), np.rint((n[..., ::-1] * 0.5 + 0.5) * 255).astype(np.uint8))


def trunk(out, seed=8):
    """刺葵樹幹：一圈圈往上翹的葉柄殘基，可接續。"""
    rng, n = np.random.default_rng(seed), N
    colour, bump = np.full((n, n, 3), (0.012, 0.010, 0.008), "f4"), np.zeros((n, n), "f4")
    across, rows = 8, 20
    wide, tall = n / across, n / rows
    grain = cv2.GaussianBlur(rng.normal(0, 1, (n, n)).astype("f4"), (0, 0), 1.2) * 3
    for r in range(rows + 2, -3, -1):  # 上面的蓋住下面的
        for c in range(-1, across + 1):
            home = np.random.default_rng((r % rows) * 100 + c % across)
            x, y = (c + 0.5 * (r % 2) + 0.5 + home.uniform(-0.06, 0.06)) * wide, (r + home.uniform(-0.12, 0.12)) * tall
            w, h, tone = wide * 0.52, tall * home.uniform(1.25, 1.6), home.uniform(0.7, 1.3)
            shape = np.rint([[x - w, y + h * 0.55], [x - w * 0.8, y - h * 0.1], [x - w * 0.25, y - h * 0.45], [x + w * 0.3, y - h * 0.42], [x + w * 0.8, y - h * 0.05], [x + w, y + h * 0.55], [x, y + h * 0.8]]).astype(int)
            mask = cv2.fillPoly(np.zeros((n, n), np.uint8), [shape], 1).astype(bool)
            if not mask.any():
                continue
            yy = np.broadcast_to(np.arange(n)[:, None], (n, n))[mask]
            up = np.clip((y + h * 0.8 - yy) / (h * 1.25), 0, 1)
            base = np.array((0.125, 0.095, 0.066)) * tone
            colour[mask] = base * (0.25 + 1.0 * up)[:, None] * (1 + 0.16 * grain[mask])[:, None]
            bump[mask] = up + 0.05 * grain[mask]
    save(np.clip(colour, 0, 1) ** (1 / 2.2), None, 7 * cv2.GaussianBlur(bump, (0, 0), 1.2), out, "phoenix_bark")


def rings(out, seed=9):
    """林投樹幹：灰褐色，一圈圈葉痕，散布氣根留下的小突起。可接續。"""
    rng, n = np.random.default_rng(seed), N
    y, x = np.mgrid[:n, :n] / n

    def soft(sx, sy):
        a = cv2.GaussianBlur(np.tile(rng.normal(0, 1, (n, n)).astype("f4"), (3, 3)), (0, 0), sigmaX=sx, sigmaY=sy)[n : 2 * n, n : 2 * n]
        return a / a.std()

    phase = 26 * y + 0.20 * soft(60, 20) + 0.5 * np.sin(2 * np.pi * x) / np.pi
    scar = np.exp(-(((phase % 1) - 0.5) / 0.09) ** 2)
    fine, wide, long = soft(1.2, 1.2), soft(70, 70), soft(3, 28)
    knob = np.zeros((n, n), "f4")
    for _ in range(90):
        cx, cy, r = *rng.integers(0, n, 2), rng.uniform(5, 11)
        dx, dy = (x * n - cx + n / 2) % n - n / 2, (y * n - cy + n / 2) % n - n / 2
        knob = np.maximum(knob, np.clip(1 - (dx * dx + dy * dy) / (r * r), 0, 1) ** 0.5)
    tone = (1 + 0.08 * fine + 0.13 * wide + 0.09 * long) * (1 - 0.45 * scar) * (1 + 0.25 * knob)
    colour = np.clip(np.array((0.31, 0.245, 0.165)) * tone[..., None], 0, 1) ** (1 / 2.2)
    save(colour, None, (3 * knob - 1.6 * scar + 0.15 * fine + 0.2 * long).astype("f4"), out, "pandanus_bark")


def main(photos, out):
    out.mkdir(parents=True, exist_ok=True)
    sheet([sword((96, 128, 62), 1), sword((122, 148, 72), 2), sword((128, 104, 72), 3, True), fruit(cv2.imread(str(photos / "maobitou.jpg")))], out, "pandanus_leaf")
    sheet([feather((104, 128, 58), 4), feather((126, 146, 66), 5), feather((134, 108, 70), 6, True), berries(7)], out, "phoenix_leaf")
    trunk(out)
    rings(out)


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]))
