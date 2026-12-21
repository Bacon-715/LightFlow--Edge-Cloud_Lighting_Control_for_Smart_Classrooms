"""Deterministic plans in metres. Only the standard library is needed for planning."""

from dataclasses import asdict, dataclass
import hashlib
import json
import math
from pathlib import Path

MAX = 64
ROOT = Path(__file__).resolve().parents[1]
RESULTS = (
    ROOT.parents[1] / "Results"
    if ROOT.parent.name == "Code" and ROOT.parents[1].name == "V1.4"
    else ROOT / "runs" / "spatial"
)
STANDARD = ROOT / "config" / "rooms" / "standard.json"
QUAD = ((0, 1), (1, 1), (1, 0), (0, 0))


def number(x, name, lo, hi, integer=False):
    if type(x) not in ((int,) if integer else (float, int)) or not lo <= x <= hi:
        raise ValueError(f"{name}应在 {lo} 到 {hi} 之间" + ("，取整数" if integer else ""))
    return x


def validate_quad(values):
    if (
        not isinstance(values, (tuple, list))
        or len(values) != 4
        or any(not isinstance(p, (list, tuple)) or len(p) != 2 for p in values)
    ):
        raise ValueError("需要按教室左前、右前、右后、左后顺序提供四个归一化角点")
    q = tuple(tuple(float(number(v, "标定坐标", 0, 1)) for v in p) for p in values)
    cross = []
    for i in range(4):
        a, b, c = q[i - 2], q[i - 1], q[i]
        cross.append((b[0] - a[0]) * (c[1] - b[1]) - (c[0] - b[0]) * (b[1] - a[1]))
    if min(cross) < 1e-5 and max(cross) > -1e-5:
        raise ValueError("标定四边形必须凸、无交叉，且不可退化")
    return q


def dist2(p, q):
    return (p[0] - q[0]) ** 2 + (p[1] - q[1]) ** 2


def regular(width, depth, count, columns):
    if columns is None:

        def cost(c):
            r = math.ceil(count / c)
            return (abs(math.log((width / c) / (depth / r))) + 1.7 * (r * c - count) / count, c)

        columns = min(range(1, count + 1), key=cost)
    rows = math.ceil(count / columns)
    points = []
    for j in range(rows):
        n = min(columns, count - len(points))
        for i in range(n):
            points.append(((i + 0.5) * width / n, (j + 0.5) * depth / rows))
    return points, columns


def adjacency(cells, points):
    """Only positive-length Voronoi edges count, not touching corners."""
    edges = [set() for _ in cells]
    if len(points) < 2:
        return edges
    for i, poly in enumerate(cells):
        for a, b in zip(poly, poly[1:] + poly[:1]):
            if dist2(a, b) <= 1e-16:
                continue
            mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2)
            j = min((j for j in range(len(points)) if j != i), key=lambda k: dist2(mid, points[k]))
            if all(
                math.isclose(dist2(p, points[i]), dist2(p, points[j]), rel_tol=1e-10, abs_tol=1e-10)
                for p in (a, b)
            ):
                edges[i].add(j)
                edges[j].add(i)
    return edges


def components(edges, labels):
    """Count connected components for each zone or circuit."""
    remaining = set(range(len(labels)))
    counts = [0] * max(labels)
    while remaining:
        i = remaining.pop()
        counts[labels[i] - 1] += 1
        stack = [i]
        while stack:
            for k in edges[stack.pop()] & remaining:
                if labels[k] == labels[i]:
                    remaining.remove(k)
                    stack.append(k)
    return counts


def merge(points, groups, target, edges=None):
    """Ward merging, optionally constrained to neighbours. Circuits are indivisible."""

    def stats(g):
        total = math.fsum if edges is not None else sum
        return len(g), tuple(total(points[j][k] for j in g) / len(g) for k in (0, 1))

    def order(g):
        return min(g) if edges is None else min((points[i][1], points[i][0]) for i in g)

    groups = list(groups)
    while len(groups) > target:
        centers = list(map(stats, groups))
        keys = list(map(order, groups))
        if edges is not None:
            neighbors = [set().union(*(edges[i] for i in g)) for g in groups]

        def weight(pair):
            i, j = pair
            a, x = centers[i]
            b, y = centers[j]
            tie = (keys[i], keys[j]) if edges is None else sorted((keys[i], keys[j]))
            return (round(a * b * dist2(x, y) / (a + b), 10), *tie)

        pair = min(
            (
                (i, j)
                for i in range(len(groups))
                for j in range(i + 1, len(groups))
                if edges is None or not neighbors[i].isdisjoint(groups[j])
            ),
            key=weight,
            default=None,
        )
        if pair is None:
            raise ValueError("未找到有效共享边，请复核灯位和分区数")
        a, b = pair
        groups[a] = sorted(groups[a] + groups[b])
        del groups[b]
    return sorted(groups, key=order)


def cell(site, points, width, depth):
    """Intersect the room rectangle with each perpendicular-bisector half-plane."""
    poly = [(0.0, 0.0), (width, 0.0), (width, depth), (0.0, depth)]
    for other in points:
        if site == other:
            continue

        def value(p):
            return dist2(p, site) - dist2(p, other)

        clipped = []
        for a, b in zip(poly, poly[1:] + poly[:1]):
            u, v = value(a), value(b)
            if u <= 0:
                clipped.append(a)
            if (u < 0 < v) or (v < 0 < u):
                t = u / (u - v)
                clipped.append((a[0] + t * (b[0] - a[0]), a[1] + t * (b[1] - a[1])))
        poly = clipped
    return tuple(poly)


def area(poly):
    return abs(sum(a[0] * b[1] - a[1] * b[0] for a, b in zip(poly, poly[1:] + poly[:1]))) / 2


def column_count(points, width):
    starts = []
    for x, _ in sorted(points):
        if not starts or x - starts[-1] > min(0.50, width * 0.06):
            starts.append(x)
    return len(starts)


@dataclass(frozen=True)
class Layout:
    config: dict
    width: float
    depth: float
    points: tuple
    pins: tuple
    zones: tuple
    mapping: tuple
    cells: tuple
    sizes: tuple
    quad: tuple
    anchor: str
    limits: dict
    explicit: bool
    fingerprint: str

    @property
    def n(self):
        return len(self.sizes)

    @property
    def channels(self):
        return len(self.mapping)

    def locate(self, x, y):
        if not (
            math.isfinite(x) and math.isfinite(y) and 0 <= x <= self.width and 0 <= y <= self.depth
        ):
            return None
        spatial_order = self.config.get("mode") == "connected"
        nearest = min(
            range(len(self.points)),
            key=lambda i: (
                round(dist2((x, y), self.points[i]), 9),
                self.points[i][::-1] if spatial_order else i,
            ),
        )
        return self.zones[nearest]

    def describe(self):
        edges = adjacency(self.cells, self.points)
        topology = dict(
            zone_parts=components(edges, self.zones), circuit_parts=components(edges, self.pins)
        )
        return dict(asdict(self), n=self.n, channels=self.channels, topology=topology)

    def check_board(self, capacity):
        if self.channels > capacity:
            raise ValueError(
                f"配置需要 {self.channels} 路独立输出，设备只有 {capacity} 路。请核对回路或使用模拟器"
            )
        if not self.explicit or "quad" not in self.config:
            raise ValueError("实板控制需要明确的灯位、回路编号和相机标定四角，请先导出核实过的布局")


def plan(config):
    if not isinstance(config, dict):
        raise ValueError("布局必须是 JSON 对象")
    fields = {
        "name",
        "width_m",
        "depth_m",
        "seat_rows",
        "columns",
        "lamp_count",
        "lamps",
        "channels",
        "target_m2",
        "rows_per_zone",
        "max_zones",
        "mode",
        "quad",
        "anchor",
    }
    if set(config) - fields:
        raise ValueError("不认识的布局字段 " + ", ".join(sorted(set(config) - fields)))
    if "name" in config and (not isinstance(config["name"], str) or len(config["name"]) > 80):
        raise ValueError("名称应为 80 字以内的文本")
    width = float(number(config.get("width_m"), "教室宽度", 1, 200))
    depth = float(number(config.get("depth_m"), "教室进深", 1, 200))
    seats = number(config.get("seat_rows"), "座位排数", 1, 500, True)
    area_target = number(config.get("target_m2", 12), "每区参考面积", 0.25, 40000)
    group_rows = number(config.get("rows_per_zone", 2), "每区座位排数", 1, 500, True)
    maximum = number(config.get("max_zones", MAX), "分区上限", 1, MAX, True)
    mode = config.get("mode", "auto")
    if mode not in ("auto", "independent", "connected"):
        raise ValueError("分区模式应为 auto、connected 或 independent")
    anchor = config.get("anchor", "center")
    if anchor not in ("center", "bottom"):
        raise ValueError("定位点应为 center 或 bottom")
    quad = validate_quad(config.get("quad", QUAD))
    raw = config.get("lamps")
    if raw is not None and not isinstance(raw, list):
        raise ValueError("lamps 应为灯位数组")
    count = number(
        config.get("lamp_count", len(raw) if raw is not None else None), "灯具数量", 1, MAX, True
    )
    explicit = False
    if raw is None:
        c = config.get("columns")
        if c is not None:
            number(c, "灯列数", 1, count, True)
        points, cols = regular(width, depth, count, c)
    else:
        if "columns" in config:
            raise ValueError("自定义灯位时请移除自动灯列数")
        if len(raw) != count or any(not isinstance(l, list) or len(l) not in (2, 3) for l in raw):
            raise ValueError("灯具数量与坐标不一致，灯位格式为 [横坐标,纵坐标,可选回路号]")
        if len(set(map(len, raw))) != 1:
            raise ValueError("请为全部灯具填写回路号，或全部不填")
        points = [
            (float(number(p[0], "灯位 X", 0, width)), float(number(p[1], "灯位 Y", 0, depth)))
            for p in raw
        ]
        if any(dist2(p, q) < 0.0001 for i, p in enumerate(points) for q in points[:i]):
            raise ValueError("灯位间距过小或重合，请检查坐标")
        cols = column_count(points, width)
        explicit = len(raw[0]) == 3
    cells = tuple(cell(p, points, width, depth) for p in points)
    edges = adjacency(cells, points) if mode == "connected" else None
    if explicit:
        pins = [number(p[2], "回路号", 1, MAX, True) for p in raw]
        circuits = number(config.get("channels", max(pins)), "回路数", 1, count, True)
        if set(pins) != set(range(1, circuits + 1)):
            raise ValueError("回路号需从 1 开始连续编号，同回路可包含多盏灯")
    else:
        circuits = number(config.get("channels", count), "回路数", 1, count, True)
        proposed = merge(points, [[i] for i in range(count)], circuits, edges)
        pins = [0] * count
        for pin, indices in enumerate(proposed, 1):
            for i in indices:
                pins[i] = pin
    limits = dict(
        area=math.ceil(width * depth / area_target),
        seating=math.ceil(seats / group_rows) * cols,
        circuits=circuits,
        maximum=maximum,
        columns=cols,
    )
    target = min(circuits, maximum)
    if mode != "independent":
        target = min(target, limits["area"], limits["seating"])
    circuits_by_pin = [[i for i, p in enumerate(pins) if p == j] for j in range(1, circuits + 1)]
    groups = merge(points, circuits_by_pin, target, edges)
    zones = [0] * count
    mapping = [0] * circuits
    for zone, indices in enumerate(groups, 1):
        for i in indices:
            zones[i] = zone
            mapping[pins[i] - 1] = zone
    sizes = tuple(sum(area(cells[i]) for i in g) for g in groups)
    if not math.isclose(sum(sizes), width * depth, rel_tol=1e-8) or min(sizes) <= 0:
        raise ValueError("分区面积校验失败")
    encoded = json.dumps(
        config, sort_keys=True, ensure_ascii=False, allow_nan=False, separators=(",", ":")
    )
    return Layout(
        json.loads(encoded),
        width,
        depth,
        tuple(points),
        tuple(pins),
        tuple(zones),
        tuple(mapping),
        cells,
        sizes,
        quad,
        anchor,
        limits,
        explicit,
        hashlib.sha256(encoded.encode()).hexdigest(),
    )


def load_layout(path=STANDARD):
    return plan(json.loads(Path(path).read_text(encoding="utf-8-sig")))
