#!/usr/bin/env python3
"""从 stdin 读任务 JSON，skip=true 不推送；有信号则 FtysPush 推送微信。"""
import json, os, sys, urllib.request, urllib.error

token = os.environ.get("FTYS_TOKEN", "")
raw = sys.stdin.read().strip()
try:
    data = json.loads(raw)
except Exception as e:
    print(f"bad json: {e}; raw={raw[:200]}")
    sys.exit(0)

if data.get("skip"):
    print("SKIP: 本次不推送（无信号 / 非交易日）")
    for ln in data.get("lines", []):
        print("  ", ln)
    sys.exit(0)

if not token:
    print("WARN: FTYS_TOKEN 未配置，仅打印结果")
    print(json.dumps(data, ensure_ascii=False, indent=2))
    sys.exit(0)

title = data.get("title", "ETF信号")
content = "\n".join(data.get("lines", []))
payload = json.dumps({"title": title, "content": content}, ensure_ascii=False).encode("utf-8")
req = urllib.request.Request(
    "https://ppp.ftys.top/backend/messages/send", data=payload, method="POST")
req.add_header("Authorization", token)
req.add_header("Content-Type", "application/json")
try:
    with urllib.request.urlopen(req, timeout=30) as resp:
        result = resp.read().decode("utf-8", "ignore")[:300]
        print(f"PUSHED title={title} status={resp.status} resp={result}")
except urllib.error.HTTPError as e:
    print(f"PUSH FAILED HTTP {e.code}: {e.read().decode('utf-8','ignore')[:200]}")
except Exception as e:
    print(f"PUSH FAILED: {str(e)[:200]}")
