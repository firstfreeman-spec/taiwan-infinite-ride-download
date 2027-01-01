"""以 numpy 產生貼圖，全部自製，不使用照片。陣列 row 0 為最下方，對應 UV v=0。"""

from pathlib import Path

import bpy
import numpy as np

TRUNK_M = 12.0  # 樹幹貼圖涵蓋的高度


def noise(shape, power, seed):
    """可無縫拼接的雜訊，範圍約 -1 到 1。power 越大越平滑。"""
    rng = np.random.default_rng(seed)
    fy, fx = np.fft.fftfreq(shape[0])[:, None], np.fft.fftfreq(shape[1])[None]
    f = np.hypot(fy, fx)
    f[0, 0] = 1
    spectrum = np.fft.fft2(rng.standard_normal(shape)) / f**power
    spectrum[0, 0] = 0
    out = np.fft.ifft2(spectrum).real
    return np.clip(out / (2.5 * out.std()), -1, 1)


def smooth(a, b, x):
    t = np.clip((x - a) / (b - a), 0, 1)
    return t * t * (3 - 2 * t)


def mix(a, b, t):
    return np.asarray(a) * (1 - t[..., None]) + np.asarray(b) * t[..., None]


def normal_map(height, strength):
    dy = np.roll(height, -1, 0) - np.roll(height, 1, 0)
    dx = np.roll(height, -1, 1) - np.roll(height, 1, 1)
    n = np.dstack([-dx * strength, -dy * strength, np.ones_like(height)])
    return n / np.linalg.norm(n, axis=2, keepdims=True) * 0.5 + 0.5


def save(folder: Path, name: str, data, *, color=True):
    """有 alpha 存 PNG，其餘存 JPEG。"""
    h, w, c = data.shape
    image = bpy.data.images.new(name, w, h, alpha=c == 4)
    if not color:
        image.colorspace_settings.name = "Non-Color"
    rgba = np.ones((h, w, 4), np.float32)
    rgba[..., :c] = np.clip(data, 0, 1)
    image.pixels.foreach_set(rgba.ravel())
    image.file_format = "PNG" if c == 4 else "JPEG"
    path = folder / f"{name}{'.png' if c == 4 else '.jpg'}"
    image.filepath_raw = str(path)
    image.save(quality=90)
    bpy.data.images.remove(image)
    loaded = bpy.data.images.load(str(path))
    if not color:
        loaded.colorspace_settings.name = "Non-Color"
    return loaded


def trunk(folder):
    """檳榔樹幹：下段灰褐，越往上越綠，環狀葉痕為淺色。"""
    h, w = 2048, 256
    z = np.arange(h)[:, None] / h * TRUNK_M + noise((h, w), 1.6, 1) * 0.012
    rings, at = [], 0.04
    rng = np.random.default_rng(2)
    while at < TRUNK_M:
        rings.append(at)
        at += (0.07 + 0.07 * np.sin(np.pi * min(at / TRUNK_M, 1))) * rng.uniform(0.8, 1.2)
    rings = np.array(rings)
    gap = np.abs(z[..., None] - rings[np.clip(np.searchsorted(rings, z)[..., None] + [-1, 0], 0, len(rings) - 1)]).min(-1)
    scar, groove = np.exp(-((gap / 0.011) ** 2)), np.exp(-(((gap - 0.018) / 0.006) ** 2))
    fine, broad = noise((h, w), 0.7, 3), noise((h, w), 1.5, 4)
    green = smooth(7.0, 11.5, z + broad * 0.8)
    base = mix((0.50, 0.46, 0.40), (0.33, 0.43, 0.20), green)
    base = base * (1 + 0.10 * fine + 0.13 * broad)[..., None]
    base = mix(base, (0.70, 0.69, 0.62), 0.45 * smooth(0.35, 0.8, noise((h, w), 1.3, 5)) * (1 - green))  # 地衣
    base = mix(base, (0.72, 0.68, 0.56), 0.62 * scar)
    base = base * (1 - 0.42 * groove)[..., None]
    height = scar * 0.9 - groove * 0.7 + fine * 0.25
    return save(folder, "areca_trunk", base), save(folder, "areca_trunk_n", normal_map(height, 0.9), color=False)


def palm_atlas(folder):
    """由左至右：小葉 0–0.25、葉鞘 0.25–0.5、葉軸 0.5–0.625、果 0.625–0.8125、果梗 0.8125–1。"""
    n = 1024
    u, v = np.meshgrid((np.arange(n) + 0.5) / n, (np.arange(n) + 0.5) / n)
    fine, broad = noise((n, n), 0.6, 11), noise((n, n), 1.5, 12)
    out, height = np.zeros((n, n, 3)), np.zeros((n, n))

    x = u / 0.25
    leaf = mix((0.17, 0.31, 0.09), (0.33, 0.45, 0.14), smooth(0.35, 1.0, v + 0.15 * broad))
    veins = np.cos(2 * np.pi * x * 11)
    leaf = leaf * (1 + 0.07 * veins + 0.05 * fine + 0.08 * broad)[..., None]
    rib = np.exp(-(((x - 0.5) / 0.035) ** 2))
    leaf = mix(leaf, (0.52, 0.58, 0.28), 0.75 * rib)
    leaf = mix(leaf, (0.52, 0.42, 0.20), 0.6 * smooth(0.965, 1.0, v))
    m = u < 0.25
    out[m], height[m] = leaf[m], (0.5 * veins + 2 * rib)[m]

    m = (u >= 0.25) & (u < 0.5)
    sheath = mix((0.46, 0.52, 0.22), (0.31, 0.46, 0.17), smooth(0.0, 0.5, v))
    streak = noise((1, n), 0.8, 13)
    sheath = sheath * (1 + 0.07 * streak + 0.05 * broad)[..., None]
    out[m] = sheath[m]
    m = (u >= 0.5) & (u < 0.625)
    out[m] = (mix((0.44, 0.52, 0.22), (0.35, 0.46, 0.16), v) * (1 + 0.05 * broad)[..., None])[m]
    m = (u >= 0.625) & (u < 0.8125)
    fruit = mix((0.36, 0.44, 0.14), (0.83, 0.45, 0.10), smooth(0.25, 0.75, v))
    out[m] = (fruit * (1 + 0.06 * fine)[..., None])[m]
    out[u >= 0.8125] = (0.62, 0.60, 0.32)
    return save(folder, "areca_leaf", out), save(folder, "areca_leaf_n", normal_map(height, 0.35), color=False)


def _stroke(canvas, base, angle, length, width, color, *, serrate=0.0, veins=8, wrap=False, power=0.75):
    """在 RGBA 畫布畫一片葉。座標以畫布高為 1，回傳前直接覆蓋。"""
    h, w = canvas.shape[:2]
    reach = length + width
    copies = [(0, 0)]
    if wrap:
        copies = [(i, j) for i in (-1, 0, 1) for j in (-1, 0, 1)]
    for ox, oy in copies:
        bx, by = base[0] + ox, base[1] + oy
        x0, x1 = max(int((bx - reach) * h), 0), min(int((bx + reach) * h) + 2, w)
        y0, y1 = max(int((by - reach) * h), 0), min(int((by + reach) * h) + 2, h)
        if x0 >= x1 or y0 >= y1:
            continue
        px, py = np.meshgrid((np.arange(x0, x1) + 0.5) / h - bx, (np.arange(y0, y1) + 0.5) / h - by)
        s = (px * np.cos(angle) + py * np.sin(angle)) / length
        t = (-px * np.sin(angle) + py * np.cos(angle)) / (width / 2)
        inside = (s > 0) & (s < 1)
        edge = np.sin(np.pi * np.clip(s, 0, 1) ** power)
        edge = edge * (1 + serrate * (np.abs((s * 26) % 1 - 0.5) - 0.25))
        cover = np.clip((edge - np.abs(t)) * width / 2 * h + 0.5, 0, 1) * inside
        rib = np.exp(-((t / 0.07) ** 2))
        side = np.cos(2 * np.pi * (s * veins - np.abs(t) * 1.6))
        shade = 1 + 0.10 * np.sign(t) * smooth(0, 0.1, np.abs(t)) + 0.05 * side - 0.12 * np.abs(t)
        rgb = np.asarray(color) * shade[..., None]
        rgb = mix(rgb, np.minimum(np.asarray(color) * 1.7 + 0.06, 1), 0.6 * rib)
        part = canvas[y0:y1, x0:x1]
        part[..., :3] = part[..., :3] * (1 - cover[..., None]) + rgb * cover[..., None]
        part[..., 3] = np.maximum(part[..., 3], cover)


def frond_card(folder):
    """LOD2 用的整片羽葉，葉軸在 v=0.5，由左至右為基部到末端。"""
    canvas = np.zeros((512, 1024, 4))
    canvas[..., :3] = (0.22, 0.35, 0.11)
    rng = np.random.default_rng(21)
    for k in range(23):
        s = 0.08 + 0.9 * k / 22
        size = 0.52 * (0.55 + 0.45 * np.sin(np.pi * min(s * 1.15, 1) ** 0.8))
        lean = np.radians(66 - 42 * s)
        for sign in (1, -1):
            color = np.array((0.21, 0.35, 0.10)) * rng.uniform(0.85, 1.2)
            length = min(size, (2 - 2 * s) / np.cos(lean)) if s < 0.97 else 0.05
            _stroke(canvas, (2 * s, 0.5), sign * lean, length, 0.050, color, veins=0, power=0.6)
    y = np.abs((np.arange(512) + 0.5) / 512 - 0.5)
    canvas[y < 0.007, : int(1024 * 0.95)] = (0.42, 0.50, 0.21, 1)
    return save(folder, "areca_frond", canvas)


def tea_sprigs(folder):
    """2×2 茶枝：下排為成熟深綠枝，上排為嫩芽。"""
    out = np.zeros((1024, 1024, 4))
    rng = np.random.default_rng(31)
    for index in range(4):
        tile = np.zeros((512, 512, 4))
        young = index >= 2
        base = np.array((0.40, 0.55, 0.15) if young else (0.15, 0.30, 0.08))
        tile[..., :3] = base * 0.8
        count = 7 if young else 9
        _stroke(tile, (0.5, 0.02), np.pi / 2, 0.72, 0.022, (0.38, 0.42, 0.18), veins=0, power=0.3)
        for k in range(count):
            s = k / (count - 1)
            sign = 1 if (k + index) % 2 else -1
            angle = np.pi / 2 - sign * np.radians(74 - 62 * s + rng.uniform(-9, 9))
            length = (0.46 - 0.16 * s) * (0.86 if young else 1) * rng.uniform(0.9, 1.08)
            color = base * rng.uniform(0.82, 1.18) * (1 + (0.25 if young else 0.18) * s)
            y = 0.10 + 0.50 * s
            _stroke(tile, (0.5, y), angle, length, length * 0.40, color, serrate=0.12)
        row, col = divmod(index, 2)
        out[row * 512 : row * 512 + 512, col * 512 : col * 512 + 512] = tile
    return save(folder, "tea_sprig", out)


def tea_surface(folder):
    """茶叢內層與遠景用的密葉面，可無縫拼接，一格代表 0.5 m。"""
    canvas = np.zeros((1024, 1024, 4))
    canvas[..., :3] = (0.05, 0.10, 0.03)
    rng = np.random.default_rng(41)
    for k in range(620):
        depth = k / 619
        base = np.array((0.10, 0.20, 0.05)) * (1 - depth) + np.array((0.22, 0.38, 0.10)) * depth
        if depth > 0.8 and rng.random() < 0.4:
            base = np.array((0.38, 0.52, 0.15))
        length = rng.uniform(0.10, 0.16)
        _stroke(canvas, rng.random(2), rng.uniform(0, 2 * np.pi), length, length * 0.42, base * rng.uniform(0.85, 1.15), serrate=0.1, wrap=True)
    return save(folder, "tea_surface", canvas[..., :3])
