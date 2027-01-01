"""道路網：雙向分隔、岔路與橋梁。由中線路段找出各路線，接成共用節點的有向網。"""

import math
from dataclasses import dataclass, field

import numpy as np
from scipy.ndimage import distance_transform_edt
from scipy.sparse import coo_matrix
from scipy.sparse.csgraph import connected_components, dijkstra
from scipy.sparse.linalg import spsolve
from scipy.spatial import cKDTree

from . import glb, road
from .road_source import JOIN, RoadError, _clip

SAME = 0.002  # 兩條平滑線相距 2 mm 內視為同一段
AGAINST = 5  # 分隔道路逆向行走的代價倍數
EXACT = 0.0003  # exact_merge 時的門檻。併線處的橫移更小，節點間距 0.2 m 時才不會折角
BLEND = 18.0
PARAPET, CURB = 1.0, 0.3  # 橋側護欄高與厚
EXTEND = 3.0  # sloped_ends 時橋頭地面沿橋面延伸的長度
LEDGE = 2.0  # 橋台後保留與橋面同高的地形長度
LARGEST = 65535  # 16 位元索引的頂點上限
TUNNEL = "tunnel:"  # 路段屬於隧道時，名稱前加此字樣
CLEAR, ROOF, COVER = 5.0, 0.5, 0.5  # 隧道淨高、頂板厚、頂板上至少的覆土
CONCRETE = (0.46, 0.45, 0.42, 1.0)


def kind(title: str | None) -> int:
    """0 為陸上，1 為橋梁，2 為隧道。"""
    return 0 if not title else 2 if title.startswith(TUNNEL) else 1


def need(ok, message: str) -> None:
    if not ok:
        raise RoadError(message)


@dataclass
class Source:
    """裁切後的中線圖。arcs 的方向為原始數化方向。"""

    places: np.ndarray
    arcs: dict  # (a, b) -> (長度, 橋名或 None, 更新年月)

    def degree(self) -> np.ndarray:
        near = [set() for _ in self.places]
        for a, b in self.arcs:
            near[a].add(b)
            near[b].add(a)
        return np.array([len(x) for x in near])


def bridge_name(record: dict, surface: list | tuple = (), tunnels: bool = False) -> str | None:
    """代碼 94401 為隧道、94402 為橋梁。其餘代碼卻有橋隧名稱者意義不明，拒收。"""
    code, name = record["ROADCLASS2"], record["BRITUNNAME"].strip()
    if code.startswith("94401") and (name or "未命名") in surface:
        return None  # 明隧道或地下道，路面在地表
    if code.startswith("94401") and tunnels:
        return TUNNEL + (name or "未命名")
    need(not code.startswith("94401"), f"含隧道：{name or code}")
    if code.startswith("94402"):
        return name or "未命名橋"
    need(not code.startswith("944") and not name, f"橋隧名稱與類別不符：{name or code}")
    return None


def read(segments: list[tuple[dict, np.ndarray]], box: tuple, surface: list | tuple = (), skip: list | tuple = (), connectors: list | tuple = (), tunnels: bool = False, links: list | tuple = ()) -> Source:
    """surface 為當成平面道路的明隧道，skip 為路線不經過、直接略去的隧道或橋梁，connectors 為可借用平面連接道的國道編號，tunnels 為真時隧道照做。

    links 為路口內來源漏畫的短接道，兩端須接在既有端點上，最長 40 m，依 from 到 to 單向。
    """
    pieces, facts = [], []
    for record, points in segments:
        inside = [x for x in _clip(points, box) if np.linalg.norm(x[1] - x[0]) > 0]
        if not inside or (record["ROADCLASS2"].startswith("944") and record["BRITUNNAME"].strip() in skip):
            continue
        listed = bool(connectors) and record["ROADNUM"] in connectors
        borrowed = listed and record["ROADCLASS2"].startswith("94210")  # 國道編號的平面路口短段
        if listed and not borrowed:
            continue  # 主線與匝道不借用
        need(borrowed or record["ROADCLASS1"] in ("1U", "1W", "1E"), f"含國道或快速公路，類別 {record['ROADCLASS1']}")
        fact = (bridge_name(record, surface, tunnels), record["UPD_YYYYMM"])
        pieces += inside
        facts += [fact] * len(inside)
    need(pieces, "範圍內沒有指定道路")
    ends = np.concatenate(pieces)
    for link in links:
        pair = np.array([link["from"], link["to"]], float)
        far, k = cKDTree(ends).query(pair)
        need(far.max() <= 1, f"links 的端點不在既有道路端點上：{link['from']} {link['to']}")
        need(0 < math.dist(*ends[k]) <= 40, "links 只可用於 40 m 內的路口短接道")
        pieces.append(ends[k])
        facts.append((None, facts[k[0] // 2][1]))
    ends = np.concatenate(pieces)
    pairs = cKDTree(ends).query_pairs(JOIN, output_type="ndarray")
    joined = coo_matrix((np.ones(len(pairs)), pairs.T), shape=(len(ends),) * 2)
    count, label = connected_components(joined, directed=False)
    total = np.stack([np.bincount(label, ends[:, k], count) for k in (0, 1)], axis=1)
    places = total / np.bincount(label, minlength=count)[:, None]
    arcs = {}
    for (a, b), fact in zip(label.reshape(-1, 2).tolist(), facts):
        if a != b:
            arcs.setdefault((a, b), (math.dist(places[a], places[b]), *fact))
    return Source(places, arcs)


def divided(source: Source) -> set:
    """旁邊 2–40 m 有反向平行路段者，視為分隔道路的單向車道。"""
    pairs = list(source.arcs)
    spots, ways, owner = [], [], []
    for k, (a, b) in enumerate(pairs):
        p, d = source.places[a], source.places[b] - source.places[a]
        length = np.hypot(*d)
        for t in np.linspace(0, 1, max(2, math.ceil(length / 5)) + 1)[1:-1]:
            spots.append(p + t * d)
            ways.append(d / length)
            owner.append(k)
    spots, ways, owner = np.array(spots), np.array(ways), np.array(owner)
    i, j = cKDTree(spots).query_pairs(40, output_type="ndarray").T
    move = spots[j] - spots[i]
    beside = np.abs(ways[i, 0] * move[:, 1] - ways[i, 1] * move[:, 0]) > 2
    level = np.abs((ways[i] * move).sum(axis=1)) < 10
    pick = beside & level & ((ways[i] * ways[j]).sum(axis=1) < -0.9)
    return {pairs[k] for k in {*owner[i[pick]].tolist(), *owner[j[pick]].tolist()}}


def _near(source: Source, degree: np.ndarray, at, snap: float, tips: bool, label: str) -> np.ndarray:
    far = np.hypot(*(source.places - at).T)
    if tips:
        found = np.flatnonzero((far <= snap) & (degree == 1))
        if len(found):
            return found
    found = np.flatnonzero(far <= snap)
    need(len(found), f"{label} {list(at)} 的 {snap} m 內沒有道路")
    return found[[far[found].argmin()]] if tips else found


def walk(source: Source, stops: list, snap: float, label: str) -> list[int]:
    """依序經過 stops 的最短路徑。分隔道路順數化方向優先，因此會走在正確一側。"""
    single = divided(source)
    size, degree, cost = len(source.places), source.degree(), {}
    for (a, b), (length, *_) in source.arcs.items():
        cost[a, b] = length
        if (b, a) not in source.arcs:
            cost[b, a] = length * (AGAINST if (a, b) in single else 1)
    layers, items = len(stops) - 1, []
    for k in range(layers):
        items += [(a + k * size, b + k * size, v) for (a, b), v in cost.items()]
        if k:
            items += [(p + (k - 1) * size, p + k * size, 1e-6) for p in _near(source, degree, stops[k], snap, False, label)]
    i, j, v = zip(*items)
    graph = coo_matrix((v, (i, j)), shape=(layers * size,) * 2).tocsr()
    starts = _near(source, degree, stops[0], snap, True, label)
    ends = _near(source, degree, stops[-1], snap, True, label) + (layers - 1) * size
    far, before, _ = dijkstra(graph, indices=starts, return_predecessors=True, min_only=True)
    last = int(ends[far[ends].argmin()])
    need(np.isfinite(far[last]), f"{label} 起訖之間道路中斷")
    path = [last]
    while before[path[-1]] >= 0:
        path.append(int(before[path[-1]]))
    path = [k % size for k in path[::-1]]
    path = [a for a, b in zip(path, [None, *path]) if a != b]
    need(len(path) > 1 and len(set(path)) == len(path), f"{label} 路線折返或重複經過同一點")
    return path


@dataclass
class Path:
    """一個方向的路線。curve 為平滑後的等距線，seq 為節點編號，at 為節點在 curve 上的里程。"""

    name: str
    reverse: bool
    raw: np.ndarray
    curve: np.ndarray
    step: float
    bridge: list
    seq: list = field(default_factory=list)
    at: np.ndarray = None

    def __post_init__(self):
        self.s = road._cumulative(self.curve)
        self.tree = cKDTree(self.curve)

    def redraw(self, curve: np.ndarray, raw: np.ndarray) -> None:
        """換上新的平滑線並重新等距取樣，橋段標記隨原位置搬移。"""
        s = road._cumulative(curve)
        at = np.linspace(0, s[-1], round(s[-1] / self.step) + 1)
        near = np.clip(np.round(np.interp(at, s, np.arange(len(curve)))).astype(int), 0, len(curve) - 1)
        self.curve, self.raw = np.stack([np.interp(at, s, curve[:, k]) for k in (0, 1)], axis=1), raw
        self.bridge = [self.bridge[k] for k in near]
        self.__post_init__()

    def locate(self, points) -> tuple[np.ndarray, np.ndarray]:
        """各點到線的距離與里程。"""
        points = np.atleast_2d(points)
        _, k = self.tree.query(points)
        best, at = np.full(len(points), np.inf), np.zeros(len(points))
        for i in (k - 1, k):
            i = np.clip(i, 0, len(self.curve) - 2)
            a, d = self.curve[i], self.curve[i + 1] - self.curve[i]
            t = np.clip(((points - a) * d).sum(axis=1) / (d * d).sum(axis=1), 0, 1)
            gap = np.hypot(*(points - a - t[:, None] * d).T)
            closer = gap < best
            best[closer], at[closer] = gap[closer], (self.s[i] + t * (self.s[i + 1] - self.s[i]))[closer]
        return best, at

    def place(self, at) -> np.ndarray:
        return np.stack([np.interp(at, self.s, self.curve[:, k]) for k in (0, 1)], axis=-1)

    def heading(self) -> np.ndarray:
        d = np.gradient(self.curve, axis=0)
        return d / np.hypot(*d.T)[:, None]


def smooth(points: np.ndarray, half: int, step: float) -> np.ndarray:
    """等距重採樣後做兩次移動平均，端點不動。第 k 點仍對應原線里程 k·step。"""
    s = road._cumulative(points)
    at = np.linspace(0, s[-1], round(s[-1] / step) + 1)
    line, reach = np.stack([np.interp(at, s, points[:, k]) for k in (0, 1)], axis=1), round(half / step)
    need(len(line) > 2 * reach + 1, "道路太短，無法平滑")
    for _ in range(2):
        padded = np.pad(line, ((reach, reach), (0, 0)), mode="reflect", reflect_type="odd")
        total = np.concatenate([np.zeros((1, 2)), np.cumsum(padded - line[0], axis=0)])
        line = (total[2 * reach + 1 :] - total[: -2 * reach - 1]) / (2 * reach + 1) + line[0]
    return line


def ease(raw: np.ndarray, curve: np.ndarray, step: float, spots: list) -> np.ndarray:
    """在指定位置改用較長的平滑，修掉來源中線的折角，往外 radius_m 內漸變回原線。"""
    out = curve.copy()
    for spot in spots:
        t = np.clip(np.hypot(*(curve - spot["at"]).T) / spot["radius_m"], 0, 1)[:, None]
        if (t < 1).any():
            weight = 1 - t * t * (3 - 2 * t)
            out = out * (1 - weight) + smooth(raw, spot["half_m"], step) * weight
    return out


def bend(curve: np.ndarray) -> np.ndarray:
    """各內部節點的曲率（1/m），依實際點距計算。"""
    d = np.diff(curve, axis=0)
    run = np.hypot(*d.T)
    turn = np.abs(np.arctan2(d[:-1, 0] * d[1:, 1] - d[:-1, 1] * d[1:, 0], (d[:-1] * d[1:]).sum(axis=1)))
    return turn / np.maximum((run[:-1] + run[1:]) / 2, 1e-9)


def _box(values: np.ndarray, reach: int) -> np.ndarray:
    padded = np.pad(values, ((reach, reach), (0, 0)), mode="edge")
    total = np.concatenate([np.zeros((1, values.shape[1])), np.cumsum(padded, axis=0)])
    return (total[2 * reach + 1 :] - total[: -2 * reach - 1]) / (2 * reach + 1)


def round_off(curve: np.ndarray, step: float, radius: float) -> np.ndarray:
    """只在半徑小於 radius 的地方反覆修圓，直到夠平緩。點數不變，其他路段一動也不動。"""
    out = curve.copy()
    for k in range(3000):
        reach = max(1, round((3 + k // 200) / step))  # 久久修不好就放寬範圍
        tight = np.zeros((len(out), 1))
        tight[1:-1, 0] = bend(out) > 1 / radius
        if not tight.any():
            return out
        near = (_box(tight, 2 * reach) > 0).astype(float)
        weight = _box(near, reach)
        weight[[0, -1]] = 0
        base = out.mean(axis=0)
        out = out + weight * (_box(out - base, reach) + base - out)
    raise RoadError(f"轉彎無法修到半徑 {radius} m")


def trace(source: Source, route: dict, snap: float, half: int, spacing: float, spots: list = (), radius: float = 0, back: list = ()) -> list[tuple[Path, list[int]]]:
    out, stops = [], [route["from"], *route["via"], route["to"]]
    step = min(1.0, spacing)
    for reverse in (False, True):
        nodes = walk(source, [back[0], *route["via"][::-1], back[1]] if reverse and back else stops[::-1] if reverse else stops, snap, f"路線 {route['id']}")
        raw = source.places[nodes]
        curve = ease(raw, smooth(raw, half, step), step, spots)
        curve = round_off(curve, step, radius) if radius else curve
        s = road._cumulative(raw)
        own = [source.arcs.get((a, b)) or source.arcs[b, a] for a, b in zip(nodes, nodes[1:])]
        middle = np.clip(np.searchsorted(s, np.linspace(0, s[-1], len(curve)), side="right") - 1, 0, len(own) - 1)
        out.append((Path(route["id"], reverse, raw, curve, step, [own[k][1] for k in middle]), nodes))
    return out


def mark(paths: list[Path], spans: list) -> None:
    """補標來源漏標的橋段。起訖投影到每條經過的路線，不可蓋掉不同名稱的橋。"""
    for span in spans:
        hit = 0
        for path in paths:
            far, at = path.locate(np.array([span["from"], span["to"]], float))
            if far.max() > 30:
                continue
            low, high = np.searchsorted(path.s, sorted(at))
            need(high - low > 1, f"補標橋段太短：{span['name']}")
            need({*path.bridge[low:high]} <= {None, span["name"]}, f"補標橋段與既有橋名衝突：{span['name']}")
            path.bridge[low:high] = [span["name"]] * (high - low)
            hit += 1
        need(hit, f"補標橋段不在任何路線上：{span['name']}")


def unite(ahead: Path, back: Path, plan: list) -> None:
    """把指定範圍的分隔車道改回一條，位置取兩側車道的正中間，範圍外 taper_m 內漸變回各自的車道。"""
    for item in plan:
        ends = np.array([item["from"], item["to"]], float)
        far, at = ahead.locate(ends)
        need(far.max() <= 30, "undivided 的起訖不在路線上")
        (low, high), mileage = sorted(at), ahead.s
        need(high - low > 20, "undivided 的範圍太短")
        reach = np.flatnonzero((ahead.s >= low - item["taper_m"]) & (ahead.s <= high + item["taper_m"]))
        inside = ahead.bridge[reach[0] : reach[-1] + 1]
        need(not any(inside), "undivided 的範圍或漸變段落在橋上")

        def weight(s):
            t = np.clip(np.maximum(low - s, s - high) / item["taper_m"], 0, 1)
            return (1 - t * t * (3 - 2 * t))[:, None]

        gap, k = back.locate(ahead.curve)
        need(gap[reach].max() < 40, "undivided 範圍內兩側車道相距過遠")
        centre = Path(ahead.name, False, ahead.raw, (ahead.curve + back.place(k)) / 2, ahead.step, [])
        for path in (ahead, back):
            lines = []
            for line in (path.curve, smooth(path.raw, 0, path.step)):
                _, k = centre.locate(line)
                w = weight(np.interp(k, centre.s, mileage))
                lines.append(line * (1 - w) + centre.place(k) * w)
            path.redraw(*lines)


def check_direction(source: Source, traced: list[tuple[Path, list[int]]], two_way: list | tuple = (), areas: list | tuple = ()) -> None:
    """只有單向使用的路段須順著數化方向，且對向車道須在左側。two_way 列出雙向短接道的起點，每段最長 30 m。areas 為 [E0, N0, E1, N1]，範圍內的舊線雙向通行。"""
    used = {pair for _, nodes in traced for pair in zip(nodes, nodes[1:])}
    for a, b in used:
        if any(all((source.places[k] >= x[:2]).all() and (source.places[k] <= x[2:]).all() for k in (a, b)) for x in areas):
            continue
        if (a, b) not in source.arcs and any(math.dist(source.places[a], p) < 1 for p in two_way):
            need(source.arcs[b, a][0] <= 30, "two_way 只可用於 30 m 內的短接道")
            continue
        need((a, b) in source.arcs or (b, a) in used, f"單向車道逆向行駛，位置 {source.places[a].round(1).tolist()}")
    for (ahead, _), (back, _) in zip(traced[::2], traced[1::2]):
        far, k = back.tree.query(ahead.curve)
        mine, other = ahead.heading(), back.heading()[k]
        side = back.curve[k] - ahead.curve
        pick = (far > 1) & (far < 40) & ((mine * other).sum(axis=1) < -0.9)
        for x in areas:  # 舊線與新橋分走兩處，左右無從比較
            pick &= ~((ahead.curve >= x[:2]) & (ahead.curve <= x[2:])).all(axis=1)
        left = mine[:, 0] * side[:, 1] - mine[:, 1] * side[:, 0]
        need(not pick.any() or (left[pick] > 0).mean() > 0.95, f"路線 {ahead.name} 對向車道不在左側，與靠右行駛不符")


@dataclass
class Net:
    """節點與連線。strand 為第一次建立該連線的路段。"""

    points: list
    links: dict = field(default_factory=dict)  # (小, 大) -> {"strand", "bridge", "way"}


def _runs(values: np.ndarray) -> list[tuple[int, int, int]]:
    cuts = np.flatnonzero(np.diff(values)) + 1
    edges = [0, *cuts.tolist(), len(values)]
    return [(int(values[a]), a, b) for a, b in zip(edges, edges[1:])]


def weave(paths: list[Path], spacing: float, split, same_m: float = SAME, digits: int = 3) -> Net:
    """逐條建立節點。與先前路線重合之處直接沿用節點，分開後才新增。"""
    net, strand = Net([]), 0
    for k, path in enumerate(paths):
        owner = np.full(len(path.curve), -1)
        mine = path.heading()
        for j, other in enumerate(paths[:k]):
            far, at = other.locate(path.curve)
            _, i = other.tree.query(path.curve)
            same = (owner < 0) & (far < same_m) & (np.abs((mine * other.heading()[i]).sum(axis=1)) > 0.999)
            for value, a, b in _runs(same.astype(int)):
                if value and b - a > 4 * max(spacing, 1) / path.step:
                    owner[a:b] = j
        parts = []  # (起里程, 迄里程, 沿用的節點)
        for j, a, b in _runs(owner):
            if j < 0:
                continue
            other = paths[j]
            _, (u, v) = other.locate(path.curve[[a, b - 1]])
            inside = np.flatnonzero((other.at >= min(u, v) - 0.01) & (other.at <= max(u, v) + 0.01))
            shared = [other.seq[i] for i in inside][:: 1 if v > u else -1]
            if len(shared) < 2:
                continue
            _, ends = path.locate(np.array([net.points[shared[0]], net.points[shared[-1]]]))
            parts.append((float(ends[0]), float(ends[1]), shared))
        seq, here = [], 0.0
        for start, stop, shared in [*parts, (float(path.s[-1]), None, None)]:
            touch = seq and shared and start - here <= 2 * spacing
            if not touch and start - here > 0.01:
                count = max(2, round((start - here) / spacing) + 1)
                fresh = np.round(path.place(np.linspace(here, start, count)), digits)
                if seq:
                    fresh[0] = net.points[seq[-1]]
                if shared:
                    fresh[-1] = net.points[shared[0]]
                fresh = split(fresh, spacing)
                first, last = 1 if seq else 0, -1 if shared else None
                new = []
                for p in fresh[first:last]:
                    new.append(len(net.points))
                    net.points.append(p)
                chain = [*seq[-1:], *new, *([shared[0]] if shared else [])]
                for a, b in zip(chain, chain[1:]):
                    net.links.setdefault((min(a, b), max(a, b)), {"strand": strand, "way": (a, b)})
                strand += 1
                seq += new
            if shared:
                if touch and seq[-1] != shared[0]:
                    a, b = seq[-1], shared[0]
                    net.links.setdefault((min(a, b), max(a, b)), {"strand": strand, "way": (a, b)})
                seq += shared[1:] if seq and seq[-1] == shared[0] else shared
                here = stop
        path.seq = seq
        path.at = path.locate(np.array([net.points[i] for i in seq]))[1]
        need((np.diff(path.at) > 0).all(), f"路線 {path.name} 節點順序錯亂")
        for i, (a, b) in enumerate(zip(seq, seq[1:])):
            low, high = (int(v) for v in (path.at[i] / path.s[-1] * (len(path.curve) - 1), math.ceil(path.at[i + 1] / path.s[-1] * (len(path.curve) - 1))))
            names = [x for x in path.bridge[low : high + 1] if x]
            net.links[min(a, b), max(a, b)].setdefault("bridge", names[0] if names else None)
    net.points = np.array(net.points)
    return net


def ground_line(path: Path, natural: np.ndarray, e0: int, n0: int, anchor: float) -> np.ndarray:
    """沿線地面高。橋梁兩端各外推 anchor 公尺，其間改為直線，避免跟著河谷下凹。"""
    z = road.bilinear(natural, e0, n0, path.curve[:, 0], path.curve[:, 1])
    marked = np.array([x is not None for x in path.bridge])
    if not marked.any():
        return z
    masked = distance_transform_edt(~marked) * path.step <= anchor
    need(not masked[0] and not masked[-1], f"路線 {path.name} 的橋梁太靠近處理範圍外緣")
    keep = np.flatnonzero(~masked)
    return np.interp(np.arange(len(z)), keep, z[keep])


def heights(paths: list[Path], net: Net, natural: np.ndarray, e0: int, n0: int, half: float, anchor: float, flat: float, pins: dict | None = None, level: list | tuple = (), keep_lanes: bool = False, firm_lanes: bool = False, digits: int = 3) -> np.ndarray:
    """一次解出全部節點高程：貼近地面、縱坡平順，並排路面在重疊處等高。level 列出的橋，兩座並行橋面也等高。

    keep_lanes 為真時，橋面也與旁邊仍在陸上的車道等高。firm_lanes 為真時，並排路面綁得更緊。
    """
    size, target = len(net.points), np.full(len(net.points), np.nan)
    rows, right = [], []

    def add(items, value):
        for k, weight in items:
            rows.append((len(right), k, weight))
        right.append(value)

    triples, stiff = set(), (0.6 * half) ** 4
    for path in paths:
        z = ground_line(path, natural, e0, n0, anchor)
        for k, at in zip(path.seq, path.at):
            if np.isnan(target[k]):
                target[k] = np.interp(at, path.s, z)
        p = net.points[path.seq]
        run = np.hypot(*np.diff(p, axis=0).T)
        for a, b, c, l1, l2 in zip(path.seq, path.seq[1:], path.seq[2:], run, run[1:]):
            key = (b, min(a, c), max(a, c))
            if key in triples:
                continue
            triples.add(key)
            mean = (l1 + l2) / 2
            w = math.sqrt(stiff * mean) / mean
            add([(a, w / l1), (b, -w / l1 - w / l2), (c, w / l2)], 0.0)
    share = np.zeros(size)
    for a, b in net.links:
        length = math.dist(net.points[a], net.points[b]) / 2
        share[a] += length
        share[b] += length
    for k in range(size):
        add([(k, math.sqrt(share[k]))], math.sqrt(share[k]) * target[k])

    strands, over, decked = {}, set(), {}
    for (a, b), link in net.links.items():
        if link["bridge"]:
            over |= {a, b}
            decked.setdefault(link["strand"], set()).update((a, b))
        else:
            strands.setdefault(link["strand"], []).append((a, b))
    members = {k: {i for pair in pairs for i in pair} for k, pairs in strands.items()}
    for name, pairs in strands.items():
        a, b = (np.array(x) for x in zip(*pairs))
        pa, d = net.points[a], net.points[b] - net.points[a]
        middle = cKDTree(pa + d / 2)
        others = {i for k, x in members.items() if k != name for i in x} - members[name]
        others = sorted((others | over) - members[name] - decked.get(name, set()) if keep_lanes else others - over)
        if not others:
            continue
        q = net.points[others]
        far, k = middle.query(q, distance_upper_bound=2 * flat + 12)
        for i, j in zip(np.flatnonzero(np.isfinite(far)), k[np.isfinite(far)]):
            t = float(np.dot(q[i] - pa[j], d[j]) / np.dot(d[j], d[j]))
            if not -0.5 <= t <= 1.5:
                continue
            t = min(max(t, 0.0), 1.0)
            gap = math.dist(q[i], pa[j] + t * d[j])
            weight = (3000 if firm_lanes else 300) * min(max((2 * flat + 8 - gap) / 8, 0.0), 1.0)
            if weight:
                add([(others[i], weight), (a[j], -weight * (1 - t)), (b[j], -weight * t)], 0.0)
    for name in level:
        decks = {}
        for (a, b), link in net.links.items():
            if link["bridge"] == name:
                decks.setdefault(link["strand"], []).append((a, b))
        need(len(decks) == 2, f"level_decks 的 {name} 須有兩座並行橋面，實際為 {len(decks)}")
        one, two = decks.values()
        a, b = (np.array(x) for x in zip(*one))
        pa, d = net.points[a], net.points[b] - net.points[a]
        ends = sorted({k for pair in two for k in pair})
        far, k = cKDTree(pa + d / 2).query(net.points[ends])
        need(far.min() <= 40, f"level_decks 的 {name} 兩座橋面相距過遠")
        for i, j in zip(ends, k):
            t = float(np.dot(net.points[i] - pa[j], d[j]) / np.dot(d[j], d[j]))
            if -0.5 <= t <= 1.5:  # 橋面兩端錯開處，只有一側是橋，不綁
                t = min(max(t, 0.0), 1.0)
                add([(i, 300), (a[j], -300 * (1 - t)), (b[j], -300 * t)], 0.0)
    pins = pins or {}
    for k, value in pins.items():
        add([(k, 1e4)], 1e4 * value)
    r, c, v = zip(*rows)
    system = coo_matrix((v, (r, c)), shape=(len(right), size)).tocsr()
    out = np.round(spsolve((system.T @ system).tocsc(), system.T @ np.array(right)), digits)
    for k, value in pins.items():
        out[k] = round(value, 3)
    return out


def stitch(ground: np.ndarray, e0: int, n0: int, ring: np.ndarray, west: int, south: int, fade: float = 20.0) -> np.ndarray:
    """既有區塊（含外圈）的高程原樣沿用，差值往外 fade 公尺內漸變為零，接縫高程與法線因此完全相同。"""
    size, patch = ring.shape[0], np.full(ground.shape, np.nan)
    r, c = south - 1 - n0, west - 1 - e0
    r0, r1, c0, c1 = max(r, 0), min(r + size, ground.shape[0]), max(c, 0), min(c + size, ground.shape[1])
    need(r1 > r0 and c1 > c0, "要接合的區塊不在處理範圍內")
    patch[r0:r1, c0:c1] = ring[r0 - r : r1 - r, c0 - c : c1 - c]
    known = np.isfinite(patch)
    gap = np.where(known, patch - ground, 0)
    far, (i, j) = distance_transform_edt(~known, return_indices=True)
    t = np.clip(far / fade, 0, 1)
    return np.round(ground + gap[i, j] * (1 - t * t * (3 - 2 * t)), 3)


def chains(net: Net, want: int) -> list[tuple[list[int], tuple[bool, bool]]]:
    """同一路段連續的陸上（0）、橋上（1）或隧道內（2）節點，並標出兩端是否為真正的盡頭（而非接到另一段）。"""
    groups, degree = {}, {}
    for (a, b), link in net.links.items():
        for k in (a, b):
            degree.setdefault(k, []).append(kind(link["bridge"]))
        if kind(link["bridge"]) == want:
            groups.setdefault(link["strand"], []).append(link["way"])
    out = []
    for pairs in groups.values():
        run = [*pairs[0]]
        runs = [run]
        for a, b in pairs[1:]:
            if a == run[-1]:
                run.append(b)
            else:
                run = [a, b]
                runs.append(run)
        out += [(r, tuple(degree[k].count(want) == 1 for k in (r[0], r[-1]))) for r in runs]
    return out


def _cells(line: np.ndarray, reach: float, e0: int, n0: int, shape, ends) -> tuple:
    """line 周圍格點的列、行、距離、對應高程與里程。未盡頭的一端不向外延伸。"""
    low, high = np.floor(line[:, :2].min(axis=0) - reach).astype(int), np.ceil(line[:, :2].max(axis=0) + reach).astype(int)
    c0, r0 = max(low[0] - e0, 0), max(low[1] - n0, 0)
    c1, r1 = min(high[0] - e0 + 1, shape[1]), min(high[1] - n0 + 1, shape[0])
    rr, cc = (x.ravel() for x in np.mgrid[r0:r1, c0:c1])
    cells = np.stack([cc + e0, rr + n0], axis=1).astype(float)
    far, index = cKDTree(line[:, :2]).query(cells, distance_upper_bound=reach + 3)
    keep = np.isfinite(far)
    cells, rr, cc, index = cells[keep], rr[keep], cc[keep], index[keep]
    s = road._cumulative(line[:, :2])
    best, height, at, beyond = np.full(len(cells), np.inf), np.zeros(len(cells)), np.zeros(len(cells)), np.zeros(len(cells), bool)
    for k in (index - 1, index):
        k = np.clip(k, 0, len(line) - 2)
        a, b = line[k], line[k + 1]
        d = b[:, :2] - a[:, :2]
        free = ((cells - a[:, :2]) * d).sum(axis=1) / (d * d).sum(axis=1)
        t = np.clip(free, 0, 1)
        gap = np.hypot(*(cells - a[:, :2] - t[:, None] * d).T)
        closer = gap < best
        best[closer], height[closer] = gap[closer], (a[:, 2] + t * (b[:, 2] - a[:, 2]))[closer]
        at[closer] = (s[k] + t * (s[k + 1] - s[k]))[closer]
        outside = ((k == 0) & (free < 0) & (not ends[0])) | ((k == len(line) - 2) & (free > 1) & (not ends[1]))
        beyond[closer] = outside[closer]
    keep = (best <= reach) & ~beyond
    return rr[keep], cc[keep], best[keep], height[keep], at[keep], s[-1]


def grade(natural: np.ndarray, e0: int, n0: int, net: Net, z: np.ndarray, width: float, shoulder: float, thickness: float, keep_lanes: bool = False, sloped_ends: bool = False) -> np.ndarray:
    """陸上路段整平並接回原地形。多條路面相近時依距離加權。橋下地形壓低，橋旁高於橋面的土坡削成 1:2。

    keep_lanes 為真時，橋下壓低的範圍避開相鄰的陸上車道，用於兩向橋頭前後錯開之處。
    sloped_ends 為真時，橋頭地面順著橋面坡度延伸，用於陡坡彎道上的橋頭。
    """
    flat, line = width / 2 + shoulder, np.column_stack([net.points, z])
    near, total, weight = np.full(natural.shape, np.inf), np.zeros(natural.shape), np.zeros(natural.shape)
    decks = [r[::k] for r, _ in chains(net, True) for k in (1, -1)] if sloped_ends else []
    for run, ends in chains(net, False):
        for deck_run in decks:  # 兩端各接上橋面最前面 EXTEND 公尺
            reach = 1 + int(np.searchsorted(road._cumulative(net.points[deck_run]), EXTEND))
            if deck_run[0] == run[-1] and deck_run[1] not in run:
                run = [*run, *deck_run[1:reach]]
            elif deck_run[0] == run[0] and deck_run[1] not in run:
                run = [*deck_run[1:reach][::-1], *run]
        rr, cc, far, height, at, length = _cells(line[run], flat + BLEND, e0, n0, natural.shape, ends)
        w = 1 / (np.maximum(far - flat, 0) + 1e-3) ** 2
        if keep_lanes:  # 端點往外延伸的部分讓給旁邊的車道
            w = np.where((at <= 0) | (at >= length), w * 1e-6, w)
        total[rr, cc] += w * height
        weight[rr, cc] += w
        near[rr, cc] = np.minimum(near[rr, cc], far)
    done = weight > 0
    t = np.clip((near[done] - flat) / BLEND, 0, 1)
    blend = t * t * (3 - 2 * t)
    out = natural.copy()
    out[done] = total[done] / weight[done] * (1 - blend) + natural[done] * blend
    for run, ends in chains(net, True):
        rr, cc, far, height, at, length = _cells(line[run], flat + BLEND, e0, n0, natural.shape, (False, False))
        pick = (far <= flat) | (near[rr, cc] > flat)  # 旁邊陸上車道的路面不削
        rr, cc, far, height, at = (x[pick] for x in (rr, cc, far, height, at))
        inner = ((at > LEDGE) | (not ends[0])) & ((length - at > LEDGE) | (not ends[1]))
        lowered = height - np.where(inner, thickness + 0.2, 0) + np.maximum(far - flat, 0) / 2
        if keep_lanes:  # 陸上車道的路面範圍內只削到橋面高，不往下挖
            lowered = np.where(near[rr, cc] <= flat, height, lowered)
        out[rr, cc] = np.minimum(out[rr, cc], lowered)
    for run, ends in chains(net, 2):  # 覆土不足的洞口段，把隧道斷面內的地面壓到路面下，由頂板蓋住
        rr, cc, far, height, at, length = _cells(line[run], width / 2 + 0.5 + 1.5, e0, n0, natural.shape, (False, False))
        inner = ((at > LEDGE) | (not ends[0])) & ((length - at > LEDGE) | (not ends[1]))
        shallow = out[rr, cc] < height + CLEAR + ROOF + COVER
        shallow |= ((at < LEDGE + 1.5) & ends[0]) | ((length - at < LEDGE + 1.5) & ends[1])  # 洞口本身一定要開
        lowered = np.where(inner, height - thickness - 0.2, height)
        out[rr, cc] = np.where(shallow, np.minimum(out[rr, cc], lowered), out[rr, cc])
    return np.round(out, 3)


def holes(net: Net, z: np.ndarray, ground: np.ndarray, west: int, south: int, size: int, width: float) -> list[list[int]]:
    """本格須挖空的地形方格 [東, 北]（西南角，公尺）：地面從路面下跳到頂板上、會擋在隧道裡的方格。"""
    line, found = np.column_stack([net.points, z]), set()
    for run, _ in chains(net, 2):
        reach = width / 2 + 0.5
        low, high = line[run][:, :2].min(axis=0) - [west, south], line[run][:, :2].max(axis=0) - [west, south]
        if (high < -reach).any() or (low > size + reach).any():
            continue  # 這座隧道不經過本格
        rr, cc, far, height, *_ = _cells(line[run], reach + 1.5, west, south, ground.shape, (True, True))
        floor = np.full(ground.shape, np.nan)
        floor[rr, cc] = height
        gap = np.full(ground.shape, np.inf)
        gap[rr, cc] = far
        parts = [np.s_[:-1, :-1], np.s_[1:, :-1], np.s_[:-1, 1:], np.s_[1:, 1:]]
        rise = np.array([ground[k] - floor[k] for k in parts])
        close = np.array([gap[k] for k in parts])
        with np.errstate(invalid="ignore"):
            block = (close.min(axis=0) < reach + 0.5) & np.isfinite(rise).all(axis=0) & (rise.min(axis=0) < CLEAR) & (rise.max(axis=0) > 0.02)
        found |= {(int(c), int(r)) for r, c in np.argwhere(block)}
    return [list(x) for x in sorted(found) if x[0] < size and x[1] < size]


def deck(net: Net, z: np.ndarray, west: int, south: int, size: int, width: float, thickness: float, kept: set, tunnel: bool = False) -> bytes | None:
    """本格橋面模型。頂面與路面節點同高，兩側有護欄。跨格處斷面相同。tunnel 為真時改做隧道洞壁。"""
    half = width / 2 + 0.5
    outer = half + CURB
    shape = np.array([(-outer, -thickness), (outer, -thickness), (outer, PARAPET), (half, PARAPET), (half, 0), (-half, 0), (-half, PARAPET), (-outer, PARAPET)])
    caps = [((-outer, -thickness), (outer, 0)), ((half, 0), (outer, PARAPET)), ((-outer, 0), (-half, PARAPET))]
    sides = list(zip(shape, np.roll(shape, -1, axis=0)))
    if tunnel:  # 外框向外、內壁向內
        top = CLEAR + ROOF
        shape = np.array([(-outer, -thickness), (outer, -thickness), (outer, top), (-outer, top)])
        inner = np.array([(-half, 0), (-half, CLEAR), (half, CLEAR), (half, 0)])
        sides = [*zip(shape, np.roll(shape, -1, axis=0)), *zip(inner, np.roll(inner, -1, axis=0))]
        caps = [((-outer, -thickness), (outer, 0)), ((-outer, CLEAR), (outer, top)), ((-outer, 0), (-half, CLEAR)), ((half, 0), (outer, CLEAR))]
    points, normals, uvs, faces, base, parts = [], [], [], [], 0, []

    def close():
        """收成一塊。索引為 16 位元，頂點太多時分成多塊。"""
        nonlocal points, normals, uvs, faces, base
        joined = [np.concatenate(x).astype("<f4") for x in (points, normals, uvs)]
        parts.append(glb.Part("M_Tunnel_Concrete" if tunnel else "M_Bridge_Concrete", CONCRETE, *joined, np.concatenate(faces).astype("<u2"), 0.9))
        points, normals, uvs, faces, base = [], [], [], [], 0

    for run, ends in chains(net, 2 if tunnel else 1):
        p = net.points[run]
        s = road._cumulative(p)
        d = np.gradient(p, s, axis=0) if len(p) > 2 else np.repeat(p[1:] - p[:1], 2, axis=0)
        d /= np.hypot(*d.T)[:, None]
        right = np.stack([d[:, 1], -d[:, 0]], axis=1)
        middle = (p[:-1] + p[1:]) / 2 - [west, south]
        mine = ((middle > 0) & (middle < size)).all(axis=1) & np.array([a in kept and b in kept for a, b in zip(run, run[1:])])
        for value, a, b in _runs(mine.astype(int)):
            if not value:
                continue
            k = np.arange(a, b + 1)

            def spot(x, up):
                en = p[k] + x * right[k] - [west, south]
                return np.stack([en[:, 0], z[run][k] + up, -en[:, 1]], axis=1)

            def put(xyz, normal, index, uv):
                nonlocal base
                need(len(xyz) <= LARGEST, "單一橋面頂點數超過 16 位元索引")
                if base + len(xyz) > LARGEST:
                    close()
                tri = np.array(index).reshape(-1, 3)
                face = np.cross(xyz[tri[:, 1]] - xyz[tri[:, 0]], xyz[tri[:, 2]] - xyz[tri[:, 0]])
                flip = (face * normal[tri[:, 0]]).sum(axis=1) < 0
                tri[flip] = tri[flip][:, ::-1]
                points.append(xyz)
                normals.append(normal)
                uvs.append(uv)
                faces.append(tri.ravel() + base)
                base += len(xyz)

            n, i = len(k), np.arange(len(k) - 1)
            strip = np.stack([i, i + n, i + 1, i + 1, i + n, i + n + 1], axis=1)
            for (x0, z0), (x1, z1) in sides:
                long = math.hypot(x1 - x0, z1 - z0)
                nx, nz = (z1 - z0) / long, -(x1 - x0) / long
                normal = np.stack([nx * right[k, 0], np.full(n, nz), -nx * right[k, 1]], axis=1)
                uv = np.concatenate([np.stack([np.full(n, v), s[k]], axis=1) for v in (0, long)])
                put(np.concatenate([spot(x0, z0), spot(x1, z1)]), np.concatenate([normal, normal]), strip, uv)
            for at, sign, real in ((0, -1, a == 0 and ends[0]), (n - 1, 1, b == len(p) - 1 and ends[1])):
                if real:
                    for (x0, z0), (x1, z1) in caps:
                        xyz = np.array([spot(x, h)[at] for x, h in ((x0, z0), (x1, z0), (x1, z1), (x0, z1))])
                        normal = np.tile([sign * d[k[at], 0], 0, -sign * d[k[at], 1]], (4, 1))
                        put(xyz, normal, [0, 1, 2, 0, 2, 3], np.array([(x0, z0), (x1, z0), (x1, z1), (x0, z1)], float))
    if not points:
        return None
    close()
    return glb.pack("tunnel" if tunnel else "bridge", parts)


def left_out(source: Source, traced: list[tuple[Path, list[int]]]) -> list[dict]:
    """接在路線上、但沒有納入的同編號岔路。"""
    used = {k for _, nodes in traced for k in nodes}
    rest = [pair for pair in source.arcs if not {pair, pair[::-1]} & {q for _, n in traced for q in zip(n, n[1:])}]
    if not rest:
        return []
    size = len(source.places)
    inner = [(a, b) for a, b in rest if a not in used and b not in used]
    a, b = np.array(inner or np.zeros((0, 2), int)).T
    _, label = connected_components(coo_matrix((np.ones(len(a)), (a, b)), shape=(size, size)), directed=False)
    groups = {}
    for x, y in rest:
        key = label[x] if x not in used else label[y] if y not in used else (x, y)
        groups.setdefault(key, []).append((x, y))
    out = []
    for pairs in groups.values():
        joints = sorted({k for pair in pairs for k in pair} & used)
        length = sum(source.arcs[pair][0] for pair in pairs)
        out.append({"at_en": [source.places[k].round(1).tolist() for k in joints], "length_m": round(length, 1)})
    return sorted(out, key=lambda x: (x["at_en"], x["length_m"]))
