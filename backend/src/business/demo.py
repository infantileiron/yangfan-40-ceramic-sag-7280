from math import log1p
from random import Random


def historical_quantile(p, shift):
    if p < 0.8:
        return 0.42 + 1.58 * (p / 0.8) + shift
    return 2.0 - 0.92 * log1p(-(p - 0.8) / 0.2) + shift


def fixture_rows():
    """新旧挂具同窑道同烧次的试烧托盘。

    D-02 有 3 个成对烧次（结论可发布，新挂具超线明显减少）；
    D-05 只有 1 个成对烧次（证据不足）。每条记录 20 个穴位、整托一个烧次。
    """
    rng = Random(70331)
    rows = []
    plan = [
        # lane, batch, fixture, exceed_count over 4.0 mm among 20 pockets
        ("D-02", "F-B01", "旧挂具", 6), ("D-02", "F-B01", "新挂具", 2),
        ("D-02", "F-B02", "旧挂具", 5), ("D-02", "F-B02", "新挂具", 1),
        ("D-02", "F-B03", "旧挂具", 7), ("D-02", "F-B03", "新挂具", 2),
        ("D-05", "F-B11", "旧挂具", 4), ("D-05", "F-B11", "新挂具", 3),
    ]
    for lane, batch, fixture, exceed in plan:
        tray = f"{lane}-{fixture}-{batch}"
        sags = [round(rng.uniform(4.6, 6.4), 4) for _ in range(exceed)]
        sags += [round(rng.uniform(0.6, 3.6), 4) for _ in range(20 - exceed)]
        rng.shuffle(sags)
        for pocket, sag in enumerate(sags, start=1):
            rows.append({
                "sample_id": f"{tray}-{pocket:02}", "lane": lane, "tray": tray,
                "pocket": pocket, "stage": "待复验", "sag_mm": sag,
                "fixture": fixture, "firing_batch": batch,
            })
    return rows


def demo_rows():
    rng = Random(401129)
    rows = []
    for lane in ("D-02", "D-05"):
        for stage, prefix, n in (("历史拟合", "F", 320), ("独立校验", "C", 160)):
            offset = 0.85 if lane == "D-05" and stage == "独立校验" else 0.0
            indexed = [historical_quantile((index + 0.5) / n, offset) for index in range(n)]
            rng.shuffle(indexed)
            for index, value in enumerate(indexed):
                tray = f"{lane}-{prefix}{index // 20 + 1:02}"
                pocket = index % 20 + 1
                rows.append({
                    "sample_id": f"{tray}-{pocket:02}", "lane": lane, "tray": tray,
                    "pocket": pocket, "stage": stage, "sag_mm": round(value, 4),
                    "fixture": None, "firing_batch": None,
                })
    pending = [
        ("D-02", "SW-T201", "SW-201-01", 1, 6.7), ("D-02", "SW-T201", "SW-201-02", 2, 1.42),
        ("D-02", "SW-T202", "SW-202-01", 1, 4.1), ("D-02", "SW-T202", "SW-202-02", 2, 1.87),
        ("D-02", "SW-T203", "SW-203-01", 1, 2.66), ("D-05", "SW-T501", "SW-501-01", 1, 5.9),
        ("D-05", "SW-T501", "SW-501-02", 2, 1.54),
    ]
    rows.extend({
        "sample_id": sample, "lane": lane, "tray": tray, "pocket": pocket,
        "stage": "待复验", "sag_mm": sag, "fixture": None, "firing_batch": None,
    } for lane, tray, sample, pocket, sag in pending)
    rows.extend(fixture_rows())
    return rows
