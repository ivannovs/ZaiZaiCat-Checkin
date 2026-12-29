#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动把 190 上 /root/workbuddy_checkin 的程序改动提交并同步到 GitHub。"""
import datetime
import subprocess
import sys
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')


def run(args, timeout=40):
    try:
        return subprocess.run(args, cwd=str(BASE), capture_output=True, text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        # 直连 GitHub 有时会挂住；转为失败返回，让调用方继续走代理回退
        return subprocess.CompletedProcess(args, 124, '', f'timeout after {timeout}s')


def main():
    st = run(['git', 'status', '--porcelain'])
    if st.returncode != 0:
        print('git status failed:', st.stderr.strip())
        return 1
    if not st.stdout.strip():
        return 0
    print('pending changes:')
    print(st.stdout.strip())
    a = run(['git', 'add', '-A'])
    if a.returncode != 0:
        print('git add failed:', a.stderr.strip())
        return 1
    d = run(['git', 'diff', '--cached', '--quiet'])
    if d.returncode == 0:
        return 0
    ts = datetime.datetime.now().strftime('%Y-%m-%d %H:%M')
    c = run(['git', 'commit', '-m', f'auto-sync: {ts}'])
    print((c.stdout or c.stderr).strip())
    if c.returncode != 0:
        return 1
    attempts = [
        ('direct', ['git', 'push', 'origin', 'main'], 40),
        ('proxy', ['git', '-c', 'http.proxy=socks5h://127.0.0.1:10808', 'push', 'origin', 'main'], 120),
    ]
    for label, cmd, t in attempts:
        p = run(cmd, timeout=t)
        print(f'push[{label}] rc={p.returncode}', (p.stdout or p.stderr).strip()[:300])
        if p.returncode == 0:
            return 0
    print('push failed both direct and proxy')
    return 1


if __name__ == '__main__':
    sys.exit(main())
