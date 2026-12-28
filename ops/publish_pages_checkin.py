#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成脱敏 checkin.html 并提交推送到 GitHub Pages 仓库。

每次 WorkBuddy 签到或令牌守卫执行后调用；仅在内容有变化时 commit & push。
推送走仓库配置的 socks5h://127.0.0.1:10808（v2rayN 夜间通道）。
任何失败仅记录日志，不影响签到主流程。
"""
import datetime
import subprocess
import sys
from pathlib import Path

BASE = Path("/root/workbuddy_checkin")
PAGE = BASE / "checkin.html"


def run(cmd):
    return subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, timeout=120)


def main():
    r = run([sys.executable, str(BASE / "ops" / "render_checkin_page.py"),
             "--mask", "--out", str(PAGE)])
    print(r.stdout.strip())
    if r.returncode != 0:
        print("render failed:", r.stderr.strip())
        return 1

    run(["git", "add", "checkin.html"])
    diff = run(["git", "diff", "--cached", "--quiet"])
    if diff.returncode == 0:
        print("checkin.html unchanged, skip push")
        return 0

    ts = datetime.datetime.now().strftime("%Y-%m-%d %H:%M")
    c = run(["git", "commit", "-m", f"chore: update checkin status {ts}"])
    print(c.stdout.strip() or c.stderr.strip())
    if c.returncode != 0:
        return 1

    # 盘中优先直连 GitHub（已实测可达）；失败再走夜间 v2rayN 10808 代理
    attempts = [
        ("direct", ["git", "-c", "http.proxy=", "-c", "https.proxy=", "push", "origin", "main"]),
        ("proxy",  ["git", "-c", "http.proxy=socks5h://127.0.0.1:10808", "push", "origin", "main"]),
    ]
    for label, cmd in attempts:
        p = run(cmd)
        print(f"push[{label}] rc={p.returncode}", (p.stdout.strip() or p.stderr.strip())[:300])
        if p.returncode == 0:
            print("pages checkin.html published")
            return 0
    print("push failed both direct and proxy; will retry after market close")
    return 1


if __name__ == "__main__":
    sys.exit(main())
