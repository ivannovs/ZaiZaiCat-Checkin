#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测 GitHub user_session 是否仍有效，并把结果写入 logs/agentrouter_github_state.json。

供每 10 分钟巡检调用；失效/即将失效时返回非零，供页面与告警使用。
GitHub user_session 的有效期由 GitHub 决定（通常约 14 天），这里用真实请求探活，
不猜时间。
"""
import json
import time
from pathlib import Path

import requests

BASE = Path('/root/workbuddy_checkin')
TOKEN_FILE = BASE / 'config' / 'token.json'
OUT = BASE / 'logs' / 'agentrouter_github_state.json'
PROXY = 'socks5h://127.0.0.1:10808'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')


def main():
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    us = (cfg.get('agentrouter', {}).get('accounts') or [{}])[0].get('github_session') or ''
    ok = False
    detail = ''
    if us:
        s = requests.Session()
        s.proxies.update({'http': PROXY, 'https': PROXY})
        s.headers.update({'User-Agent': UA})
        cookies = {'user_session': us, 'logged_in': 'yes', '__Host-user_session_same_site': us}
        try:
            r = s.get('https://github.com/', cookies=cookies, timeout=25)
            ok = r.status_code == 200 and 'Sign in to GitHub' not in r.text
            detail = 'ok' if ok else 'signin_page'
        except Exception as exc:
            detail = 'error: %s' % exc
    else:
        detail = 'missing'
    state = {'ok': ok, 'detail': detail, 'checked_at': time.strftime('%Y-%m-%d %H:%M:%S')}
    OUT.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
    print('github_session', 'OK' if ok else 'INVALID', detail)
    return 0 if ok else 1


if __name__ == '__main__':
    raise SystemExit(main())
