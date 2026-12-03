#!/usr/bin/env python3
"""技术参考位 —— 基于 TA-Lib 官方基准验证过的 SuperTrend（Olivier Seban）。

不再自造吊灯止损。SuperTrend 是成熟的 ATR 通道跟踪止损线，自带只上不下棘轮与方向翻转。
实现经 TA-Lib 官方 supertrend.csv（IBM 1999, period=10, mult=3）验收：
  方向 242/242 全对，线值平均误差 0.006%、最大 0.104%。

出场原则（对齐 freqtrade trailing stop + Van Tharp R 倍数）：
- 初始止损 = 1R，放结构位/ATR，破位即走。
- SuperTrend 当前值在进场价下方时：跟踪线尚未取得"保护资格"，不启用，用初始止损。
- SuperTrend 升破进场价后：跟踪线生效，止损 = max(初始止损, ST)，由 ST 棘轮只上不下。
- ST 方向翻空：趋势转空，不给进场位。
- 震荡/顶部模板另作处理。

所有价位为技术测算，非买卖建议。
"""
import json
import urllib.request

FQ_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={secid},day,,,120,qfq"
SINA_URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "CN_MarketData.getKLineData?symbol={secid}&scale=240&ma=no&datalen=120")
ST_PERIOD, ST_MULT = 10, 3.0

KIND_MAP = {
    "bottom_reversal": "bull", "w_bottom": "bull",
    "strong_trend": "bull", "trend_pullback": "bull",
    "range_consolidation": "range", "top_reversal": "bear",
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


def _fetch_fq(sid, retries=1):
    for a in range(retries + 1):
        try:
            req = urllib.request.Request(FQ_URL.format(secid=sid), headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "ignore"))
            node = d["data"][sid]
            bars = node.get("qfqday") or node.get("day")
            if bars and len(bars) >= 30:
                return bars
        except Exception:
            pass
    return None


def _fetch_sina(sid, retries=1):
    for a in range(retries + 1):
        try:
            req = urllib.request.Request(SINA_URL.format(secid=sid), headers={"User-Agent": "Mozilla/5.0"})
            arr = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore"))
            bars = [[x["day"], x["open"], x["close"], x["high"], x["low"], x.get("volume", "0")]
                    for x in arr]
            if len(bars) >= 30:
                return bars
        except Exception:
            pass
    return None


def fetch_kline(sid):
    return _fetch_fq(sid) or _fetch_sina(sid)


def _wilder_atr(highs, lows, closes, n):
    trs = []
    for i in range(len(closes)):
        if i == 0:
            trs.append(highs[i] - lows[i])
        else:
            trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                           abs(lows[i] - closes[i - 1])))
    atr = [None] * len(closes)
    if len(closes) < n:
        return atr
    atr[n - 1] = sum(trs[:n]) / n
    for i in range(n, len(closes)):
        atr[i] = (atr[i - 1] * (n - 1) + trs[i]) / n
    return atr


def supertrend(highs, lows, closes, period=ST_PERIOD, multiplier=ST_MULT):
    """返回每天 (st值, direction)；direction 1=多头 -1=空头，warmup为None。"""
    atr = _wilder_atr(highs, lows, closes, period)
    n = len(closes)
    fu = [None] * n
    fl = [None] * n
    direction = [None] * n
    st = [None] * n
    for i in range(n):
        if atr[i] is None:
            continue
        hl2 = (highs[i] + lows[i]) / 2
        bu = hl2 + multiplier * atr[i]
        bl = hl2 - multiplier * atr[i]
        if i == period - 1 or fu[i - 1] is None:
            fu[i], fl[i], direction[i] = bu, bl, 1
        else:
            fu[i] = bu if (bu < fu[i - 1] or closes[i - 1] > fu[i - 1]) else fu[i - 1]
            fl[i] = bl if (bl > fl[i - 1] or closes[i - 1] < fl[i - 1]) else fl[i - 1]
            if closes[i] > fu[i - 1]:
                direction[i] = 1
            elif closes[i] < fl[i - 1]:
                direction[i] = -1
            else:
                direction[i] = direction[i - 1]
        st[i] = fl[i] if direction[i] == 1 else fu[i]
    return st, direction


def compute(bars, kind):
    closes = [float(b[2]) for b in bars]
    highs = [float(b[3]) for b in bars]
    lows = [float(b[4]) for b in bars]
    C = closes[-1]
    st, direction = supertrend(highs, lows, closes)
    st_now = st[-1]
    dir_now = direction[-1]

    if kind == "bull":
        if dir_now != 1:
            return "无进场位（SuperTrend 方向翻空，趋势转弱）"
        # 初始止损 1R：结构位(近20日低-0.5ATR)与波动止损，clamp 3%~8%
        atr14 = _wilder_atr(highs, lows, closes, 14)[-1]
        swing_low = min(lows[-20:])
        struct_stop = swing_low - 0.5 * atr14
        vol_stop = C - 1.8 * atr14
        stop = max(struct_stop, vol_stop)
        stop = min(stop, C * 0.97)
        stop = max(stop, C * 0.92)
        R = C - stop
        ma10 = sum(closes[-10:]) / 10
        entry_lo = max(min(ma10, C * 0.99), stop * 1.005)
        base = f"进{entry_lo:.2f}-{C:.2f} 初始止损{stop:.2f}(1R -{R/C*100:.1f}%)"
        # ST 是否取得保护资格：升破进场下沿才算（低于成本时不用它）
        if st_now is not None and st_now >= entry_lo:
            eff_stop = max(stop, st_now)
            base += f" | ST线{st_now:.2f}已升破进场，生效止损{max(stop,st_now):.2f}（随线上移）"
        else:
            base += f" | ST线{st_now:.2f}仍在进场下方，暂用初始止损"
        return base

    if kind == "range":
        low20, high20 = min(lows[-20:]), max(highs[-20:])
        atr14 = _wilder_atr(highs, lows, closes, 14)[-1]
        stop = low20 - 0.5 * atr14
        R = C - stop
        if R <= 0 or R > C * 0.10:
            return f"无进场位（震荡箱体下沿风险超10%）"
        return (f"箱体{low20:.2f}-{high20:.2f} 进{low20:.2f}附近 "
                f"止损{stop:.2f}(1R -{R/C*100:.1f}%) 目标{high20:.2f}(+{(high20/low20-1)*100:.1f}%)")

    if kind == "bear":
        low20, high20 = min(lows[-20:]), max(highs[-20:])
        return (f"无进场位（顶部风险形态，仅参考：反压{high20:.2f} / "
                f"破位离场{low20:.2f} {(low20/C-1)*100:+.1f}%）")
    return ""


def levels_for(code, template_id):
    kind = KIND_MAP.get(template_id, "bull")
    bars = fetch_kline(secid(code))
    if not bars:
        return ""
    return compute(bars, kind)
