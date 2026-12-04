#!/usr/bin/env python3
"""ETF 四策略入场信号 · GitHub Actions 自包含任务。

输出 JSON {"skip": bool, "title":..., "lines":[...]} 供 runner.py 汇总推送。
境外 runner 上运行：新浪日K源 + 腾讯行情源互为兜底。
"""
import json
import sys
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

TZ_CN = timezone(timedelta(hours=8))

STRATEGIES = [
    {"code": "518880", "name": "黄金ETF", "type": "ma_cross", "fast": 5, "slow": 30,
     "signal": "MA5上穿MA30（趋势启动）"},
    {"code": "512800", "name": "银行ETF", "type": "dev", "window": 20, "thr": 0.02,
     "signal": "首次跌破MA20 -2%"},
    {"code": "159851", "name": "金融科技ETF", "type": "dev", "window": 20, "thr": 0.10,
     "signal": "首次跌破MA20 -10%"},
    {"code": "515120", "name": "创新药ETF", "type": "dev", "window": 60, "thr": 0.08,
     "signal": "首次跌破MA60 -8%"},
]
# 数据源：(code, 新浪symbol, 腾讯symbol)
SOURCES = {
    "518880": ("sh518880", "sh518880"),
    "512800": ("sh512800", "sh512800"),
    "159851": ("sz159851", "sz159851"),
    "515120": ("sh515120", "sh515120"),
}


def _get(url, encoding="utf-8", timeout=25):
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"})
    with urllib.request.urlopen(req, timeout=timeout) as r:
        return r.read().decode(encoding, "ignore")


def fetch_sina(sym):
    url = ("https://money.finance.sina.com.cn/quotes_service/api/json_v2.php/"
           f"CN_MarketData.getKLineData?symbol={sym}&scale=240&ma=no&datalen=300")
    raw = json.loads(_get(url))
    if not isinstance(raw, list) or len(raw) < 100:
        raise ValueError(f"sina bad data len={len(raw) if isinstance(raw,list) else '?'}")
    return [{"day": x["day"], "close": float(x["close"])} for x in raw]


def fetch_tencent(sym):
    """腾讯日K兜底：https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh512800,day,,,320,qfq"""
    url = f"https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param={sym},day,,,320,qfq"
    j = json.loads(_get(url))
    node = j["data"][sym]
    klines = node.get("qfqday") or node.get("day") or []
    if len(klines) < 100:
        raise ValueError(f"tencent bad data len={len(klines)}")
    return [{"day": x[0], "close": float(x[2])} for x in klines]


def fetch_closes(code):
    sym_sina, sym_tx = SOURCES[code]
    for fn, arg, tag in [(fetch_sina, sym_sina, "sina"), (fetch_tencent, sym_tx, "tencent")]:
        try:
            data = fn(arg)
            return data, tag
        except Exception as e:
            print(f"[{code}] {tag} failed: {str(e)[:80]}", file=sys.stderr)
    raise RuntimeError(f"all sources failed for {code}")


def is_trading_day():
    today = datetime.now(TZ_CN).strftime("%Y%m%d")
    try:
        raw = _get("https://qt.gtimg.cn/q=sh000001", encoding="gbk", timeout=15)
        parts = raw.split('"')[1].split("~")
        stamp = parts[30][:8] if len(parts) > 30 else ""
        return (stamp == today), f"行情时间戳 {stamp}"
    except Exception as e:
        return True, f"行情源异常({type(e).__name__})，保守继续"


def sma(vals, n):
    if len(vals) < n:
        return None
    return sum(vals[-n:]) / n


def check(cfg, closes):
    """closes: list of float, 最新在末尾。返回 (hit, detail)。"""
    if cfg["type"] == "ma_cross":
        if len(closes) < cfg["slow"] + 1:
            return False, ""
        f_now, f_prev = sma(closes, cfg["fast"]), sma(closes[:-1], cfg["fast"])
        s_now, s_prev = sma(closes, cfg["slow"]), sma(closes[:-1], cfg["slow"])
        if f_now is None or f_prev is None or s_now is None or s_prev is None:
            return False, ""
        hit = (f_now > s_now) and (f_prev <= s_prev)
        return hit, f"MA{cfg['fast']}={f_now:.3f} 上穿 MA{cfg['slow']}={s_now:.3f}"
    else:
        n = cfg["window"]
        if len(closes) < n + 1:
            return False, ""
        ma_now = sma(closes, n)
        ma_prev = sma(closes[:-1], n)
        dev_now = closes[-1] / ma_now - 1
        dev_prev = closes[-2] / ma_prev - 1
        thr = -cfg["thr"]
        hit = (dev_now < thr) and (dev_prev >= thr)
        return hit, f"收盘{closes[-1]:.3f} 偏离MA{n} {dev_now:+.1%}（阈值{thr:+.0%}）"


def main():
    now = datetime.now(TZ_CN)
    today = now.strftime("%Y-%m-%d")
    dow = now.weekday()
    lines = []
    any_signal = False

    trading, reason = is_trading_day()
    if dow >= 5:
        print(json.dumps({"skip": True, "title": "ETF信号", "lines": ["周末休市"]}, ensure_ascii=False))
        return

    for cfg in STRATEGIES:
        try:
            data, tag = fetch_closes(cfg["code"])
            closes = [x["close"] for x in data]
            last_day = data[-1]["day"]
            hit, detail = check(cfg, closes)
            if hit:
                any_signal = True
                lines.append(f"【入场】{cfg['name']}（{cfg['code']}）{cfg['signal']}\n"
                             f"  {detail}\n  现价 {closes[-1]:.3f}  数据日 {last_day}  源 {tag}")
            else:
                lines.append(f"{cfg['name']}（{cfg['code']}）：无信号（数据日 {last_day}，现价 {closes[-1]:.3f}）")
        except Exception as e:
            lines.append(f"⚠️ {cfg['name']}（{cfg['code']}）数据获取失败：{str(e)[:100]}")

    if not any_signal:
        # 无信号不推送，避免每日打扰
        print(json.dumps({"skip": True, "title": "ETF信号", "lines": lines}, ensure_ascii=False))
        return

    header = f"ETF 入场信号 · {today}（{reason}）"
    result = {"skip": False, "title": "ETF入场信号", "lines": [header] + lines}
    print(json.dumps(result, ensure_ascii=False))


if __name__ == "__main__":
    main()
