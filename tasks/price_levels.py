#!/usr/bin/env python3
"""技术参考位计算：基于腾讯前复权日K，为形态候选标的测算进场/止损/止盈参考位。

核心原则（2026-12-02 修正）：先定风险，再用客观技术目标验证盈亏比。
- 最低盈亏比门槛 MIN_RR = 2.0：技术上方空间必须 ≥ 2 倍风险空间，否则输出「无进场位」。
  理由：RR<1 时正期望需胜率>50%，纯技术形态达不到；RR≥2 时只需胜率>33%，才有可行性。
- 不用"公式反推目标"硬凑 2:1，目标位只认客观技术位（近60日高点/箱体上沿），
  够不上就明确说没机会，不编造盈利空间。

三类逻辑：
- bull（看多延续/反转/回踩）：止损=ATR clamp 3%~8%，目标=近60日高点；RR<2 → 无进场位
- range（震荡整理）：箱体下沿进、上沿盈、破下沿止损；RR<2 → 无进场位
- bear（M头/顶部反转，风险提示）：无做多进场位，仅给反抽压力/破位离场参考

所有价位均为技术结构测算，非买卖建议。
"""
import json
import urllib.request

KLINE_TPL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={secid},day,,,120,qfq"
MIN_RR = 2.0  # 最低盈亏比门槛

KIND_MAP = {
    "bottom_reversal": "bull",
    "w_bottom": "bull",
    "strong_trend": "bull",
    "trend_pullback": "bull",
    "range_consolidation": "range",
    "top_reversal": "bear",
}


def secid(code):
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
            pass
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
    high120 = max(highs)   # 120日高点（与形态口径一致）
    hi_bar = bars[highs.index(high120)]
    high120_date = hi_bar[0][5:] if highs else ""   # 前高日期 MM-DD
    # 前高距今天数：>60个交易日标"远期"（深套盘，短期难到，RR需打折看）
    try:
        from datetime import date
        y, m, d = map(int, hi_bar[0].split("-"))
        hi_age = (date.today() - date(y, m, d)).days
    except Exception:
        hi_age = 0
    hi_tag = "远期" if hi_age > 90 else ""

    if kind == "bull":
        sp = max(0.03, min(0.08, 2 * atr / C))   # 风险幅度
        stop = C * (1 - sp)
        risk = C - stop                           # 每股风险额
        # 目标位只用客观前高（120日高点），不硬凑波动目标：
        # 现价已在新高附近的强势股本就没有历史压力位可参考，如实判无进场位。
        target = high120
        reward = target - C
        rr = reward / risk if risk > 0 else 0
        if rr < MIN_RR:
            return (f"无进场位（上方压力仅+{reward/C*100:.1f}%，"
                    f"盈亏比{rr:.1f}:1 < {MIN_RR:.0f}:1）")
        entry_lo = max(min(ma20, C * 0.985), C * 0.95)
        return (f"进{entry_lo:.2f}-{C:.2f} 止{stop:.2f}({-sp*100:.1f}%) "
                f"盈{target:.2f}(+{reward/C*100:.1f}%·{high120_date}{hi_tag}前高) "
                f"RR{rr:.1f}:1" + ("⚠远期压力难达" if hi_tag else ""))

    if kind == "range":
        entry = low20
        stop = low20 * 0.97
        risk = entry - stop
        reward = high20 - entry
        rr = reward / risk if risk > 0 else 0
        if rr < MIN_RR:
            return f"无进场位（箱体{low20:.2f}-{high20:.2f}过窄，盈亏比{rr:.1f}:1 < {MIN_RR:.0f}:1）"
        return (f"进{entry:.2f} 止{stop:.2f}({(stop/entry-1)*100:.1f}%) "
                f"盈{high20:.2f}({(high20/entry-1)*100:+.1f}%) RR{rr:.1f}:1")

    if kind == "bear":
        return (f"无进场位（顶部风险形态，仅参考：反压{high20:.2f} / "
                f"破位离场{low20:.2f} {(low20/C-1)*100:+.1f}%）")
    return ""


def levels_for(code, template_id):
    kind = KIND_MAP.get(template_id, "bull")
    bars = fetch_kline(secid(code))
    if not bars:
        return ""
    return compute(bars, kind)
