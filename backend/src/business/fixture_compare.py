"""新旧挂具试烧托盘的成对高挠度比较。

按窑道、烧次配对新旧挂具的试烧托盘，估计测点超过指定高挠度线的概率差
（旧挂具 − 新挂具，正值表示换新挂具后严重下垂减少）。每个成对烧次权重相同，
配对不足的窑道标为证据不足，不做外推。
"""
from collections import defaultdict
from math import isfinite, sqrt

from scipy.stats import t

OLD_FIXTURE = "旧挂具"
NEW_FIXTURE = "新挂具"
FIXTURES = (OLD_FIXTURE, NEW_FIXTURE)

# 至少需要的成对烧次数；不足则该窑道证据不足。
MIN_PAIRS = 2
# 与尾部校验 Wilson 区间口径一致的双侧置信水平（90%）。
CONFIDENCE = 0.90
INSUFFICIENT = "证据不足"
CONCLUDED = "结论可发布"


def _round6(value):
    return round(float(value), 6)


def paired_differences(rows, sag_line):
    """把同一窑道、同一烧次的新旧挂具托盘配对，返回逐对差值。

    每对差值 = 旧挂具超线率 − 新挂具超线率；成对烧次等权。
    缺少任一挂具的烧次不计入配对，只在 unpaired_batches 中登记。
    """
    grouped = defaultdict(lambda: defaultdict(list))
    for row in rows:
        grouped[row["firing_batch"]][row["fixture"]].append(float(row["sag_mm"]))

    pairs = []
    unpaired = []
    for batch in sorted(grouped):
        trays = grouped[batch]
        if OLD_FIXTURE not in trays or NEW_FIXTURE not in trays:
            unpaired.append(batch)
            continue
        old_sags, new_sags = trays[OLD_FIXTURE], trays[NEW_FIXTURE]
        old_rate = sum(sag > sag_line for sag in old_sags) / len(old_sags)
        new_rate = sum(sag > sag_line for sag in new_sags) / len(new_sags)
        pairs.append({
            "firing_batch": batch,
            "old_tray_points": len(old_sags),
            "new_tray_points": len(new_sags),
            "old_exceed_rate": _round6(old_rate),
            "new_exceed_rate": _round6(new_rate),
            "difference": _round6(old_rate - new_rate),
        })
    pairs.sort(key=lambda item: item["firing_batch"])
    return pairs, unpaired


def paired_t_interval(differences, confidence=CONFIDENCE):
    """成对烧次差值的等权均值与 t 区间（按烧次配对，不假设两总体独立）。"""
    count = len(differences)
    mean = sum(differences) / count
    if count == 1:
        return mean, None, None
    variance = sum((value - mean) ** 2 for value in differences) / (count - 1)
    standard_error = sqrt(variance / count)
    if standard_error == 0.0:
        return mean, mean, mean
    critical = t.ppf((1 + confidence) / 2, df=count - 1)
    margin = critical * standard_error
    lower = max(-1.0, mean - margin)
    upper = min(1.0, mean + margin)
    return mean, lower, upper


def compare_lane(lane_id, rows, sag_line):
    """单个窑道的成对比较结论；配对不足时只给诊断，不估计概率差。"""
    pairs, unpaired = paired_differences(rows, sag_line)
    result = {
        "lane": lane_id,
        "status": CONCLUDED,
        "paired_batches": len(pairs),
        "unpaired_batches": unpaired,
        "pairs": pairs,
        "sag_line_mm": sag_line,
    }
    if len(pairs) < MIN_PAIRS:
        result.update({
            "status": INSUFFICIENT,
            "probability_difference": None,
            "confidence_level": CONFIDENCE,
            "interval_lower": None,
            "interval_upper": None,
            "diagnostic": (
                f"仅 {len(pairs)} 个同窑道同烧次的新旧挂具配对，少于 {MIN_PAIRS} 对，证据不足。"
            ),
        })
        return result

    differences = [item["difference"] for item in pairs]
    mean, lower, upper = paired_t_interval(differences)
    for value in (mean, lower, upper):
        if not isfinite(value):
            raise ValueError(f"{lane_id} 的区间计算出现非有限数值，请核对挠度数据。")
    result.update({
        "probability_difference": _round6(mean),
        "confidence_level": CONFIDENCE,
        "interval_lower": _round6(lower),
        "interval_upper": _round6(upper),
        "diagnostic": (
            f"按 {len(pairs)} 个成对烧次等权估计，旧挂具超线率比新挂具高 "
            f"{_round6(mean):.4f}（正值表示严重下垂减少）。"
        ),
    })
    return result


def group_lanes(rows):
    lanes = defaultdict(list)
    for row in rows:
        lanes[row["lane"]].append(row)
    return dict(sorted(lanes.items()))


def compare_fixtures(rows, sag_line):
    """全量快照上的窑道级成对比较，返回可整体发布的结果。"""
    lanes = group_lanes(rows)
    if not lanes:
        raise ValueError("缺少新旧挂具试烧记录，无法配对。")
    lane_results = [compare_lane(lane_id, lane_rows, sag_line) for lane_id, lane_rows in lanes.items()]
    concluded = [item for item in lane_results if item["status"] == CONCLUDED]
    insufficient = [item for item in lane_results if item["status"] == INSUFFICIENT]
    return {
        "summary": (
            f"{len(concluded)} 个窑道给出新旧挂具超线概率差，"
            f"{len(insufficient)} 个窑道配对不足、证据不足。"
        ),
        "sag_line_mm": sag_line,
        "confidence_level": CONFIDENCE,
        "min_pairs": MIN_PAIRS,
        "lane_results": lane_results,
        "metrics": [
            {"label": "参与比较窑道", "value": len(lane_results)},
            {"label": "结论可发布窑道", "value": len(concluded)},
            {"label": "证据不足窑道", "value": len(insufficient)},
        ],
        "notes": [
            "概率差为旧挂具超线率减新挂具超线率，正值表示换新挂具后严重下垂减少。",
            "配对单位是同窑道、同烧次的新旧挂具试烧托盘，每个成对烧次权重相同。",
            f"区间为成对烧次差值的 {int(CONFIDENCE * 100)}% t 区间；"
            f"配对少于 {MIN_PAIRS} 对的窑道只标记证据不足，不做外推。",
            "结果以提交计算时的数据快照为准；重算未全部完成前继续沿用上一份完整结果。",
        ],
    }
