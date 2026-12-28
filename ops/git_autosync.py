#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""自动把 190 上 /root/workbuddy_checkin 的程序改动提交并同步到 GitHub。

- 仅跟踪 git 已纳入且未被 .gitignore 忽略的文件；token.json / notification.json /
  logs / chrome_profile 等私有敏感文件永不上传。
- 每 10 分钟由 cron 调用；无改动时零操作；直连优先，失败回退 10808 代理。
"""
import datetime
import subprocess
import sys
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')


def run(args):
    return subprocess.run(args, cwd=str(BASE), capture_output=True, text=True, timeout=180)


def main():
    st = run(['git', 'status', '--porcelain'])
    if st.returncode != 0:
        print('git status failed:', st.stderr.strip())
        return 1
    if not st.stdout.strip():
        return 0
    print('pending changes:/n' + st.stdout.strip())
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
    for label, cmd in [
        ('direct', ['git', '-c', 'http.proxy=', 'push', 'origin', 'main']),
        ('proxy', ['git', '-c', 'http.proxy=socks5h://127.0.0.1:10808', 'push', 'origin', 'main']),
    ]:
        p = run(cmd)
        print(f'push[{label}] rc={p.returncode}', (p.stdout or p.stderr).strip()[:300])
        if p.returncode == 0:
            return 0
    print('push failed both direct and proxy')
    return 1


if __name__ == '__main__':
    sys.exit(main())
