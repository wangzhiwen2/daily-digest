#!/usr/bin/env python3
"""趋势跟随版技术位（2026-12-03 重构）。

核心逻辑（依据 Van Tharp R 倍数 / LeBeau 吊灯止损 / 海龟止损）：
- 1R = 初始风险 = 入场价 - 初始止损。初始止损用结构位(摆动低点下方0.5ATR)或波动率止损(1.5-2ATR)。
- 止盈不设固定目标价，改用吊灯移动止损(22日高点 - 3×ATR22)，只上不下，让利润奔跑，
  吃到趋势股少数大单的右尾（趋势策略胜率本就30-45%，靠大盈亏比赚钱）。
- 不做虚假的胜率回测：形态捕手不提供历史胜率，用代理信号回测误差极大，
  只给客观价位 + 明确标注「期望值需交易者自行判断」。

三类模板：
- bull(底部反转/W底/强趋势/趋势回踩)：进场区间 + 初始止损(1R) + 吊灯跟踪止损
- range(震荡整理)：均值回归，用固定目标——箱体下沿进/上沿止盈/破下沿止损
- bear(M头/顶部反转)：无做多进场位，仅给反压与破位离场位

所有价位为技术结构测算，非买卖建议。
"""
import json
import urllib.request

FQ_URL = "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={secid},day,,,120,qfq"
SINA_URL = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
            "CN_MarketData.getKLineData?symbol={secid}&scale=240&ma=no&datalen=120")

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
    """腾讯前复权日K，返回 [date,open,close,high,low,vol]。"""
    for a in range(retries + 1):
        try:
            req = urllib.request.Request(FQ_URL.format(secid=sid), headers={"User-Agent": "Mozilla/5.0"})
            d = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("utf-8", "ignore"))
            node = d["data"][sid]
            bars = node.get("qfqday") or node.get("day")
            if bars and len(bars) >= 25:
                return bars
        except Exception:
            pass
    return None


def _fetch_sina(sid, retries=1):
    """新浪日K（不复权兜底），转成统一结构。"""
    for a in range(retries + 1):
        try:
            req = urllib.request.Request(SINA_URL.format(secid=sid), headers={"User-Agent": "Mozilla/5.0"})
            arr = json.loads(urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore"))
            bars = [[x["day"], x["open"], x["close"], x["high"], x["low"], x.get("volume", "0")]
                    for x in arr]
            if len(bars) >= 25:
                return bars
        except Exception:
            pass
    return None


def fetch_kline(sid):
    return _fetch_fq(sid) or _fetch_sina(sid)


def _atr(highs, lows, closes, n):
    trs = []
    for i in range(1, len(closes)):
        trs.append(max(highs[i] - lows[i], abs(highs[i] - closes[i - 1]),
                       abs(lows[i] - closes[i - 1])))
    seg = trs[-n:] if len(trs) >= n else trs
    return sum(seg) / len(seg) if seg else closes[-1] * 0.02


def compute(bars, kind):
    closes = [float(b[2]) for b in bars]
    highs = [float(b[3]) for b in bars]
    lows = [float(b[4]) for b in bars]
    C = closes[-1]

    if kind == "bull":
        atr14 = _atr(highs, lows, closes, 14)
        atr22 = _atr(highs, lows, closes, 22)
        # 初始止损：结构位(近20日低点下方0.5ATR) 与 波动止损(1.8ATR) 取较近者，clamp 3%~8%
        n20 = min(20, len(closes))
        swing_low = min(lows[-n20:])
        struct_stop = swing_low - 0.5 * atr14
        vol_stop = C - 1.8 * atr14
        stop = max(struct_stop, vol_stop)          # 取较近(较高)者做初始风险边界
        stop = min(stop, C * 0.97)                 # 至少留3%空间，防噪音扫损
        stop = max(stop, C * 0.92)                 # 最多8%风险，超则放弃(下方空间过大=结构弱)
        R = C - stop                               # 1R
        sp = R / C * 100
        # 进场：现价上方不追，给回踩到 MA10~现价 的区间
        ma10 = sum(closes[-10:]) / 10
        entry_lo = max(min(ma10, C * 0.99), stop * 1.005)  # 下沿不破止损
        # 吊灯跟踪止损：22日最高 - 3×ATR22，只上不下（棘轮）
        hh22 = max(highs[-22:])
        chandelier = hh22 - 3 * atr22
        chandelier = min(chandelier, C * 0.995)    # 当前必须低于现价
        entry_lo = max(entry_lo, chandelier)       # 进场下沿不低于吊灯位
        return (f"进{entry_lo:.2f}-{C:.2f} 止损{stop:.2f}(1R -{sp:.1f}%) "
                f"吊灯跟踪{chandelier:.2f}(-{(C-chandelier)/C*100:.1f}%)")

    if kind == "range":
        n20 = min(20, len(closes))
        low20, high20 = min(lows[-n20:]), max(highs[-n20:])
        atr14 = _atr(highs, lows, closes, 14)
        stop = low20 - 0.5 * atr14
        R = C - stop
        if R <= 0 or R > C * 0.10:
            return f"无进场位（震荡箱体下沿{C:.2f}距现价过远，风险超10%）"
        return (f"箱体{low20:.2f}-{high20:.2f} 进{low20:.2f}附近 "
                f"止损{stop:.2f}(1R -{R/C*100:.1f}%) 目标{high20:.2f}(+{(high20/low20-1)*100:.1f}%)")

    if kind == "bear":
        n20 = min(20, len(closes))
        low20, high20 = min(lows[-n20:]), max(highs[-n20:])
        return (f"无进场位（顶部风险形态，仅参考：反压{high20:.2f} / "
                f"破位离场{low20:.2f} {(low20/C-1)*100:+.1f}%）")
    return ""


def levels_for(code, template_id):
    kind = KIND_MAP.get(template_id, "bull")
    bars = fetch_kline(secid(code))
    if not bars:
        return ""
    return compute(bars, kind)
