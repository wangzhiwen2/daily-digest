#!/usr/bin/env python3
"""数据源连通性探测 + 关键标的快照。

在 GitHub Actions 境外 runner 上执行，实测境内数据源可达性，
既能作为自检任务，也为后续能否迁移日报任务提供真实依据。
输出 JSON: {"title":..., "lines":[...]}
"""
import json
import time
import urllib.request
import urllib.error

TARGETS = [
    ("腾讯行情-上证指数", "https://qt.gtimg.cn/q=sh000001", "gbk"),
    ("腾讯日K-ETF", "https://web.ifzq.gtimg.cn/appstock/app/fqkline/get?param=sh513100,day,,,5,qfq", "utf-8"),
    ("东财-基金净值", "https://fundgz.1234567.com.cn/js/000001.js", "utf-8"),
]


def probe(name, url, encoding):
    t0 = time.time()
    try:
        req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0", "Referer": "https://finance.qq.com/"})
        with urllib.request.urlopen(req, timeout=15) as resp:
            raw = resp.read(400)
            text = raw.decode(encoding, "ignore")
            ms = int((time.time() - t0) * 1000)
            sample = " ".join(text.split())[:90]
            return f"✅ {name} · {ms}ms · {sample}"
    except Exception as e:
        ms = int((time.time() - t0) * 1000)
        return f"❌ {name} · {ms}ms · {type(e).__name__}: {str(e)[:60]}"


def main():
    lines = [probe(n, u, e) for n, u, e in TARGETS]
    print(json.dumps({"title": "数据源连通性自检", "lines": lines}, ensure_ascii=False))


if __name__ == "__main__":
    main()
