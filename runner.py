#!/usr/bin/env python3
"""定时任务集中调度器 - 沙箱本地版。

按顺序执行 tasks/ 下启用的任务，汇总结果，通过 FtysPush 统一推送一次。
对应 GitHub Actions 版 workflow: daily-digest.yml
"""
import os
import sys
import json
import urllib.request
import urllib.error
from datetime import datetime, timedelta, timezone

TASKS = [
    ("xingtai_radar", "tasks/xingtai_radar.py"),  # 交易日形态雷达（非交易日自动跳过）
    # ("source_probe", "tasks/source_probe.py"),  # 数据源自检，需要时启用
]

BASE_DIR = os.path.dirname(os.path.abspath(__file__))


def run_task(name, path):
    """执行单个任务脚本，返回 (title, lines, skip)。"""
    import subprocess
    try:
        r = subprocess.run(
            [sys.executable, path],
            capture_output=True, text=True, timeout=300,
            cwd=BASE_DIR,
        )
        if r.returncode != 0:
            return name, [f"⚠️ 任务失败: {r.stderr.strip()[:200]}"], False
        data = json.loads(r.stdout.strip())
        return data.get("title", name), data.get("lines", []), bool(data.get("skip", False))
    except Exception as e:
        return name, [f"⚠️ 任务异常: {str(e)[:200]}"], False


def push(title, content, token, openid):
    url = "https://ppp.ftys.top/backend/messages/send"
    payload = json.dumps({"title": title, "content": content}).encode("utf-8")
    req = urllib.request.Request(url, data=payload, method="POST")
    req.add_header("Authorization", token)
    req.add_header("Content-Type", "application/json")
    try:
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.status, resp.read().decode("utf-8", "ignore")[:300]
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode("utf-8", "ignore")[:300]
    except Exception as e:
        return 0, str(e)


def main():
    now = datetime.now(timezone(timedelta(hours=8)))
    sections = []
    all_skipped = True
    title_final = "每日集中简报"
    for name, path in TASKS:
        title, lines, skip = run_task(name, path)
        if skip:
            print(f"[{name}] 跳过：非交易日")
            continue
        all_skipped = False
        if name == "xingtai_radar":
            title_final = title
        sections.append("\n".join(lines))

    if all_skipped:
        print("所有任务均跳过（非交易日），本次不推送。")
        return

    digest = "\n\n".join(sections)
    digest += f"\n\n—— 集中调度 {now:%Y-%m-%d %H:%M} 北京时间"

    token = os.environ.get("FTYS_TOKEN", "")
    openid = os.environ.get("FTYS_OPENID", "")
    if not token:
        print("=== DIGEST (未配置推送token，仅输出) ===\n")
        print(digest)
        return
    status, resp = push(title_final, digest, token, openid)
    print(f"推送状态: {status}\n响应: {resp}\n\n=== DIGEST ===\n{digest}")


if __name__ == "__main__":
    main()
