#!/usr/bin/env python3
"""技术参考位计算：基于腾讯前复权日K，为形态候选标的测算进场/止损/止盈参考位。

三类逻辑：
- bull（看多延续/反转/回踩）：进场=MA20~现价区间，止损=ATR clamp 3%~8%，止盈=近60日高点或2:1盈亏比
- range（震荡整理）：箱体下沿进场、上沿止盈、破下沿止损
- bear（M头/顶部反转，风险提示）：反抽压力位 + 破位离场位（不给做多进场）

所有价位均为技术结构测算，非买卖建议。
"""
import json
import urllib.request

KLINE_TPL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={secid},day,,,60,qfq"

# 模板 -> 价位类型
KIND_MAP = {
    "bottom_reversal": "bull",
    "w_bottom": "bull",
    "strong_trend": "bull",
    "trend_pullback": "bull",
    "range_consolidation": "range",
    "top_reversal": "bear",
}


def secid(code):
    """6位股票代码 -> 腾讯 secid。"""
    code = str(code).strip()
    if code.startswith(("6", "9")):
        return "sh" + code
    if code.startswith(("0", "3")):
        return "sz" + code
    if code.startswith(("4", "8")):
        return "bj" + code
    return "sh" + code


def fetch_kline(sid, retries=2):
    url = KLINE_TPL.format(secid=sid)
    for attempt in range(retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read().decode())
            node = d["data"][sid]
            bars = node.get("qfqday") or node.get("day")
            if bars and len(bars) >= 25:
                return bars
        except Exception:
            if attempt < retries:
                continue
        if attempt < retries:
            continue
    return None


def compute(bars, kind):
    closes = [float(b[2]) for b in bars]
    highs = [float(b[3]) for b in bars]
    lows = [float(b[4]) for b in bars]
    C = closes[-1]
    trs = [max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
               abs(lows[i] - closes[i - 1])) for i in range(1, len(bars))]
    atr = sum(trs[-14:]) / min(14, len(trs)) if trs else C * 0.02
    n20 = min(20, len(closes))
    ma20 = sum(closes[-n20:]) / n20
    low20 = min(lows[-n20:])
    high20 = max(highs[-n20:])
    high60 = max(highs)

    if kind == "bull":
        sp = max(0.03, min(0.08, 2 * atr / C))
        stop = C * (1 - sp)
        # 进场区间下沿：MA20 与现价-5% 取较高者，避免强势股回踩区间过宽（如-37%）
        entry_lo = max(min(ma20, C * 0.985), C * 0.95)
        target = high60 if high60 > C * 1.04 else C * (1 + 2 * sp)
        return (f"进{entry_lo:.2f}-{C:.2f} 止{stop:.2f}({-sp*100:.1f}%) "
                f"盈{target:.2f}({(target/C-1)*100:+.1f}%)")
    if kind == "range":
        return (f"箱体{low20:.2f}-{high20:.2f} 进{low20:.2f}附近 "
                f"止{low20*0.97:.2f} 盈{high20:.2f}")
    if kind == "bear":
        return (f"反压{high20:.2f} 破位离场{low20:.2f}({(low20/C-1)*100:+.1f}%)")
    return ""


def levels_for(code, template_id):
    """返回该标的的技术参考位字符串；失败返回空串。"""
    kind = KIND_MAP.get(template_id, "bull")
    bars = fetch_kline(secid(code))
    if not bars:
        return ""
    return compute(bars, kind)
