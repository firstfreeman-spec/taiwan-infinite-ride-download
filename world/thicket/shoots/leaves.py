"""從真葉照片做葉片貼圖：描邊去背、轉正、去掉原本的光影、統一顏色。

用法：python leaves.py <照片資料夾> <輸出資料夾>
最後可加種類名稱，只做那幾種。照片為 iNaturalist 的原始大小，檔名 <照片編號>.jpg，來源與授權見 README.md。
"""

import sys
from pathlib import Path

import cv2
import numpy as np

N = 1024
PLACE = {"macaranga": ((0.5, 0.375), (0.5, 0.975)), "mulberry": ((0.5, 0.30), (0.5, 0.975)), "leucaena": ((0.5, 0.03), (0.5, 0.97)), "scaevola": ((0.5, 0.03), (0.5, 0.95))}  # 葉柄接點與葉尖在每格的位置，由左上算起
# 以寬 750 的縮圖描的輪廓、葉柄接點與葉尖
LEAVES = {
    "yuan": dict(hub=(458, 387), tip=(517, 893), edge=[(455, 192), (520, 205), (590, 235), (650, 250), (700, 280), (735, 330), (749, 390), (749, 580), (728, 640), (695, 690), (640, 735), (610, 768), (570, 790), (525, 815), (508, 835), (510, 870), (518, 895), (503, 875), (490, 845), (465, 835), (410, 825), (370, 790), (325, 770), (305, 720), (280, 680), (240, 650), (218, 610), (215, 560), (200, 500), (202, 420), (210, 360), (235, 300), (300, 250), (370, 215)]),
    "barbet": dict(hub=(406, 440), tip=(195, 925), edge=[(425, 310), (480, 308), (530, 315), (575, 345), (602, 400), (598, 460), (578, 540), (565, 600), (530, 650), (505, 700), (480, 740), (440, 775), (390, 785), (370, 810), (310, 825), (265, 850), (225, 880), (195, 925), (203, 860), (205, 800), (200, 740), (185, 690), (168, 640), (160, 560), (160, 490), (190, 430), (220, 380), (290, 350), (350, 330)]),
    "lawrey": dict(hub=(322, 370), tip=(108, 835), edge=[(312, 180), (350, 185), (400, 178), (480, 170), (540, 180), (580, 210), (588, 270), (605, 340), (605, 400), (598, 465), (560, 490), (578, 520), (570, 600), (545, 690), (480, 745), (420, 775), (330, 790), (250, 810), (170, 815), (125, 815), (108, 835), (110, 780), (100, 700), (85, 600), (80, 500), (85, 400), (100, 330), (130, 280), (190, 240), (270, 210)]),
    "barbet2": dict(hub=(305, 243), tip=(720, 393), edge=[(300, 235), (305, 190), (330, 140), (375, 115), (420, 108), (480, 120), (540, 155), (605, 200), (570, 205), (620, 235), (665, 290), (690, 345), (720, 393), (680, 410), (620, 430), (560, 452), (510, 455), (470, 455), (430, 480), (390, 485), (340, 470), (300, 430), (265, 410), (245, 370), (242, 320), (260, 275), (290, 250)]),
    "schofield": dict(hub=(350, 503), tip=(385, 960), edge=[(350, 503), (330, 478), (290, 455), (250, 442), (200, 455), (160, 500), (130, 560), (122, 620), (130, 690), (135, 750), (160, 715), (210, 712), (255, 685), (280, 635), (298, 625), (297, 640), (280, 680), (305, 690), (250, 740), (250, 790), (270, 830), (310, 850), (345, 875), (375, 910), (385, 960), (395, 910), (420, 870), (455, 845), (470, 800), (465, 750), (430, 720), (395, 708), (400, 685), (420, 690), (405, 635), (415, 625), (425, 680), (460, 720), (510, 745), (555, 770), (580, 828), (590, 770), (597, 700), (590, 600), (560, 530), (510, 470), (450, 440), (400, 450), (370, 480)]),
    "ray": dict(hub=(495, 405), tip=(430, 873), edge=[(495, 405), (450, 392), (400, 393), (360, 415), (340, 460), (375, 468), (340, 475), (300, 500), (288, 560), (292, 620), (290, 695), (310, 665), (350, 640), (400, 600), (400, 575), (415, 562), (428, 580), (420, 600), (395, 618), (355, 630), (352, 660), (370, 710), (400, 750), (430, 790), (437, 830), (430, 873), (460, 830), (500, 800), (550, 750), (585, 700), (595, 650), (585, 635), (550, 620), (545, 605), (555, 598), (575, 625), (600, 660), (635, 710), (650, 660), (670, 610), (682, 540), (665, 480), (620, 430), (610, 415), (550, 395), (510, 395)]),
    # 銀合歡：一根羽片，和一條熟莢
    "pinna2": dict(photo="chiayi", hub=(440, 195), tip=(545, 550), edge=[(440, 195), (470, 215), (520, 250), (550, 290), (560, 330), (580, 380), (588, 430), (590, 480), (590, 540), (565, 555), (525, 555), (495, 520), (478, 470), (475, 420), (478, 370), (470, 320), (452, 270), (440, 230)]),
    "pod": dict(photo="chiuluan", hub=(385, 325), tip=(652, 640), edge=[(385, 325), (415, 335), (460, 365), (500, 405), (530, 445), (570, 480), (605, 515), (635, 565), (652, 610), (652, 640), (615, 615), (570, 590), (530, 540), (495, 495), (455, 445), (420, 405), (395, 365)]),
    # 草海桐：匙形葉
    "spoon": dict(photo="taoyuan", hub=(394, 514), tip=(88, 600), edge=[(392, 508), (370, 490), (320, 484), (250, 482), (180, 492), (125, 515), (90, 540), (80, 575), (78, 610), (100, 635), (140, 650), (170, 640), (205, 615), (250, 605), (290, 590), (340, 565), (375, 542), (395, 522)]),
}
GREEN, OLD = (101, 134, 52), (178, 150, 34)  # sRGB
# 每種四格：(輪廓, 左右翻, 顏色)
SHEETS = {
    "macaranga": [("yuan", 0, GREEN), ("barbet", 0, GREEN), ("lawrey", 0, GREEN), ("barbet", 1, OLD)],
    "mulberry": [("barbet2", 0, (88, 122, 50)), ("schofield", 0, (92, 126, 56)), ("ray", 0, (92, 126, 54)), ("barbet2", 1, (168, 146, 44))],
    "leucaena": [("pinna2", 1, (88, 124, 60)), ("pinna2", 0, (92, 130, 62)), ("pod", 0, (104, 56, 34)), ("pinna2", 1, (122, 146, 58))],
    "scaevola": [("spoon", 0, (108, 142, 54)), ("spoon", 1, (120, 154, 58)), ("spoon", 0, (190, 172, 62)), ("spoon", 1, (142, 168, 70))],
}


def cut(photo, leaf, place):
    """回傳轉正後的顏色（去光影，平均為 1）與透明度。"""
    s = photo.shape[1] / 750
    edge = np.array(leaf["edge"], "f8") * s
    rough = cv2.fillPoly(np.zeros(photo.shape[:2], np.uint8), [np.rint(edge).astype(int)], 1)
    k = lambda r: cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (2 * int(r * s) + 1,) * 2)
    mark = np.where(cv2.erode(rough, k(9)), cv2.GC_FGD, np.where(cv2.dilate(rough, k(7)), np.where(rough, cv2.GC_PR_FGD, cv2.GC_PR_BGD), cv2.GC_BGD)).astype(np.uint8)
    cv2.grabCut(photo, mark, None, np.zeros((1, 65)), np.zeros((1, 65)), 4, cv2.GC_INIT_WITH_MASK)
    mask = cv2.morphologyEx(((mark == 1) | (mark == 3)).astype(np.uint8), cv2.MORPH_OPEN, k(3))
    many, part, size, _ = cv2.connectedComponentsWithStats(mask)
    mask = (part == 1 + size[1:, 4].argmax()).astype(np.uint8)
    hull = np.zeros_like(mask)  # 蟲孔補滿
    cv2.drawContours(hull, cv2.findContours(mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_NONE)[0], -1, 1, -1)
    mask = cv2.erode(hull, k(1))
    a, b = np.array(leaf["hub"]) * s, np.array(leaf["tip"]) * s
    p, q = np.array(place[0]) * N, np.array(place[1]) * N
    turn = complex(*(q - p)) / complex(*(b - a))
    m = np.array([[turn.real, -turn.imag], [turn.imag, turn.real]])
    m = np.column_stack([m, p - m @ a])
    alpha = cv2.warpAffine(mask.astype("f4"), m, (N, N), flags=cv2.INTER_AREA)
    lin = (photo[..., ::-1] / 255.0) ** 2.2
    lin = cv2.warpAffine(lin.astype("f4"), m, (N, N), flags=cv2.INTER_AREA, borderMode=cv2.BORDER_REPLICATE)
    inside = (alpha > 0.5).astype("f4")
    blur = lambda x, r: cv2.GaussianBlur(x, (0, 0), r)
    glow = blur((lin * inside[..., None]).astype("f4"), 45) / np.maximum(blur(inside, 45), 1e-3)[..., None]
    flat = lin / np.maximum(glow, 1e-3)
    # 葉外填滿葉色，縮小後邊緣不會滲出背景色
    return np.where(inside[..., None] > 0, np.clip(flat, 0.25, 2.6), 1), alpha


def main(photos, out, kinds=()):
    out.mkdir(parents=True, exist_ok=True)
    for name in kinds or SHEETS:
        sheet = SHEETS[name]
        colour, alpha, bump = np.zeros((2 * N, 2 * N, 3)), np.zeros((2 * N, 2 * N)), np.zeros((2 * N, 2 * N), "f4")
        for i, (key, flip, tint) in enumerate(sheet):
            leaf = LEAVES[key]
            flat, a = cut(cv2.imread(str(photos / f"{leaf.get('photo', key)}.jpg")), leaf, PLACE[name])
            if flip:
                flat, a = flat[:, ::-1], a[:, ::-1]
            r, c = divmod(i, 2)
            cell = np.s_[r * N : (r + 1) * N, c * N : (c + 1) * N]
            grey = flat.mean(-1, keepdims=True)
            detail = grey + 0.6 * (flat - grey)
            colour[cell] = np.clip((np.array(tint) / 255) ** 2.2 * detail, 0, 1) ** (1 / 2.2)
            edge = np.minimum.reduce(np.meshgrid(*[np.minimum(np.arange(N), N - 1 - np.arange(N))] * 2))
            alpha[cell] = a * (edge > 3)
            bump[cell] = -cv2.GaussianBlur(np.clip(grey[..., 0], 0.5, 1.8).astype("f4"), (0, 0), 1.6)  # 葉脈在正面是凹溝
            print(name, key, "寬/長 %.2f" % (np.ptp(np.flatnonzero((a > 0.5).any(0))) / np.ptp(np.flatnonzero((a > 0.5).any(1)))))
        dx, dy = cv2.Sobel(bump, cv2.CV_32F, 1, 0), cv2.Sobel(bump, cv2.CV_32F, 0, 1)
        n = np.dstack([-1.1 * dx, 1.1 * dy, np.ones_like(dx)])
        n /= np.linalg.norm(n, axis=-1, keepdims=True)
        rgba = np.dstack([colour, alpha])
        cv2.imwrite(str(out / f"{name}_leaf.png"), np.rint(rgba[..., [2, 1, 0, 3]] * 255).astype(np.uint8))
        cv2.imwrite(str(out / f"{name}_leaf_n.png"), np.rint((n[..., ::-1] * 0.5 + 0.5) * 255).astype(np.uint8))


if __name__ == "__main__":
    main(Path(sys.argv[1]), Path(sys.argv[2]), sys.argv[3:])
