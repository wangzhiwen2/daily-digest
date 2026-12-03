#!/usr/bin/env python3
"""交易日形态雷达 · 形态捕手6模板扫描。

在 GitHub Actions 境外 runner 上运行：
1. 交易日判断：拉腾讯行情上证指数，用其时间戳判断当天是否交易日；非交易日输出 skip=true，runner 不推送。
2. 调用托管形态捕手 MCP，串行扫 6 个标准雷达模板（A股/日线/120BAR/Top5）。
3. 输出 JSON {"skip": bool, "title":..., "lines":[...], "scan_date":...}。

自包含：内置精简 MCP 客户端，不依赖仓库外的任何文件。
"""
import json
import os
import sys
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

MCP_URL = "https://kkk.quant789.com/mcp"
PROTOCOL_VERSION = "2024-11-05"
TZ_CN = timezone(timedelta(hours=8))

# 6 个标准模板：(query, 展示名)
TEMPLATES = [
    ("找底部反转的股票", "底部反转"),
    ("找 W 底右侧抬升的 A 股", "W底/双底"),
    ("找强趋势延续的股票", "强趋势延续"),
    ("找趋势回踩的股票", "趋势回踩"),
    ("找震荡整理的股票", "震荡整理"),
    ("找 M 头顶部反转的股票", "M头/顶部反转"),
]


# ---------- 交易日判断 ----------
def is_trading_day():
    """用上证指数行情时间戳判断当天是否交易日。返回 (bool, 说明)。"""
    today = datetime.now(TZ_CN).strftime("%Y%m%d")
    try:
        req = urllib.request.Request(
            "https://qt.gtimg.cn/q=sh000001",
            headers={"User-Agent": "Mozilla/5.0"},
        )
        raw = urllib.request.urlopen(req, timeout=15).read().decode("gbk", "ignore")
        parts = raw.split('"')[1].split("~")
        # 腾讯行情第 31 段(index 30)是行情时间 YYYYMMDDHHMMSS
        stamp = parts[30][:8] if len(parts) > 30 else ""
        if stamp == today:
            return True, f"交易日（行情时间戳 {stamp}）"
        return False, f"非交易日或未更新（行情时间戳 {stamp} ≠ 今天 {today}）"
    except Exception as e:
        # 行情源异常时不误杀：保守返回 True，让扫描继续，靠形态捕手数据日兜底
        return True, f"行情源异常({type(e).__name__})，保守继续扫描"


# ---------- 精简 MCP 客户端 ----------
def _post(payload, session_id=""):
    data = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    headers = {
        "Accept": "application/json, text/event-stream",
        "Content-Type": "application/json",
        "User-Agent": "xingtai-radar/1.0",
    }
    if session_id:
        headers["mcp-session-id"] = session_id
    req = urllib.request.Request(MCP_URL, data=data, headers=headers, method="POST")
    with urllib.request.urlopen(req, timeout=90) as resp:
        text = resp.read().decode("utf-8", "replace")
        sid = resp.headers.get("mcp-session-id", "")
    stripped = text.strip()
    if stripped.startswith("{"):
        msg = json.loads(stripped)
    else:
        data_lines = [ln[5:].strip() for ln in stripped.splitlines() if ln.startswith("data:")]
        msg = json.loads("\n".join(data_lines)) if data_lines else None
    return msg, sid


def _extract(msg):
    if not msg:
        return None
    if "error" in msg:
        raise RuntimeError(str(msg["error"].get("message"))[:120])
    result = msg.get("result")
    if isinstance(result, dict):
        structured = result.get("structuredContent")
        if isinstance(structured, dict) and "result" in structured:
            if result.get("isError"):
                raise RuntimeError(json.dumps(structured["result"], ensure_ascii=False)[:120])
            return structured["result"]
        content = result.get("content") or []
        if content and isinstance(content[0], dict):
            text = content[0].get("text", "")
            if text:
                try:
                    return json.loads(text)
                except json.JSONDecodeError:
                    return text
    return result


class McpClient:
    def __init__(self):
        self.sid = ""
        self.n = 0

    def connect(self):
        msg, sid = _post({
            "jsonrpc": "2.0", "id": 1, "method": "initialize",
            "params": {"protocolVersion": PROTOCOL_VERSION, "capabilities": {},
                       "clientInfo": {"name": "xingtai-radar", "version": "1.0"}},
        })
        if msg and "error" in msg:
            raise RuntimeError("initialize error")
        self.sid = sid
        if not self.sid:
            raise RuntimeError("no session id")
        _post({"jsonrpc": "2.0", "method": "notifications/initialized", "params": {}}, self.sid)

    def call(self, query, top_n=5):
        self.n += 1
        msg, _ = _post({
            "jsonrpc": "2.0", "id": self.n + 1, "method": "tools/call",
            "params": {"name": "find_similar_by_text", "arguments": {
                "query": query, "universe": "stock", "timeframe": "1d",
                "window_bars": 120, "top_n": top_n,
            }},
        }, self.sid)
        return _extract(msg)


# ---------- 技术参考位 ----------
try:
    from price_levels import levels_for
except ImportError:
    levels_for = None


def enrich_levels(items, template_id):
    """给候选标的附加技术参考位（并发拉K线，控制并发）。"""
    if not levels_for or not items:
        return items
    from concurrent.futures import ThreadPoolExecutor

    def work(it):
        code = it.get("symbol_code") or ""
        try:
            it["levels"] = levels_for(code, template_id)
        except Exception:
            it["levels"] = ""
        return it

    with ThreadPoolExecutor(max_workers=5) as ex:
        return list(ex.map(work, items))


# ---------- 主逻辑 ----------
def main():
    trading, reason = is_trading_day()
    _force = os.environ.get("FORCE_RUN", "").strip().lower()
    if _force in ("1", "true", "yes"):   # 手动验证用，跳过交易日判断
        trading, reason = True, "FORCE_RUN 手动验证"
    now = datetime.now(TZ_CN)
    if not trading:
        print(json.dumps({"skip": True, "title": "形态雷达",
                          "lines": [f"{now:%Y-%m-%d} 非交易日，跳过扫描。"],
                          "reason": reason}, ensure_ascii=False))
        return

    client = McpClient()
    client.connect()
    lines = []
    scan_dates = set()
    for query, label in TEMPLATES:
        try:
            data = client.call(query, top_n=5)
            if not isinstance(data, dict):
                lines.append(f"【{label}】⚠️ 返回异常")
                continue
            sd = (data.get("latest_scan_date_by_asset") or {}).get("stock", "")
            if sd:
                scan_dates.add(sd)
            items = data.get("items") or []
            if not items:
                lines.append(f"【{label}】暂无候选")
                continue
            template_id = data.get("radar_template_id") or data.get("template_id") or ""
            items = enrich_levels(items, template_id)
            rows = []
            for i, it in enumerate(items, 1):
                name = it.get("symbol_name") or ""
                code = it.get("symbol_code") or ""
                score = it.get("score")
                try:
                    score_s = f"{float(score):.1f}"
                except (TypeError, ValueError):
                    score_s = "-"
                lv = it.get("levels") or ""
                row = f"{i}. {name} {code} {score_s}分"
                if lv:
                    row += f"\n   {lv}"
                rows.append(row)
            lines.append(f"【{label}】")
            lines.extend(rows)
        except Exception as e:
            lines.append(f"【{label}】⚠️ {str(e)[:60]}")

    scan_date = max(scan_dates) if scan_dates else now.strftime("%Y-%m-%d")
    header = f"形态雷达 · {scan_date} · A股/日线/120BAR/Top5"
    body = [header, ""] + lines + [
        "",
        "出场规则：初始止损=1R(结构位/ATR,3%-8%)，破位即走。",
        "跟踪线用SuperTrend(10,3,TA-Lib验证,只上不下)：ST线低于进场价时不启用、",
        "仍用初始止损；升破进场价后才切换为max(初始,ST)并随线棘轮上移。",
        "ST方向翻空=趋势转弱，判无进场位；震荡用箱体目标；M头为风险提示。",
        "不承诺胜率与期望值(需自行判断)。技术测算，非投资建议。",
    ]
    print(json.dumps({
        "skip": False,
        "title": "交易日形态雷达",
        "scan_date": scan_date,
        "reason": reason,
        "lines": body,
    }, ensure_ascii=False))


if __name__ == "__main__":
    main()
