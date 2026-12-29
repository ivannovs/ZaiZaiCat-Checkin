#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""探测 GitHub user_session 是否仍有效，结果写 logs/agentrouter_github_state.json。

直连优先、10808 SOCKS 代理兜底（盘中 v2rayN 按交易日历停用，不能把代理不可达误判为会话失效）。
只有 GitHub 明确返回登录页/401 才判定 ok=false 并触发续期。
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


def write(ok, detail):
    OUT.write_text(json.dumps({'ok': ok, 'detail': detail,
                               'checked_at': time.strftime('%Y-%m-%d %H:%M:%S')},
                              ensure_ascii=False, indent=2), encoding='utf-8')


def main():
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    us = ((cfg.get('agentrouter', {}).get('accounts') or [{}])[0].get('github_session') or '').strip()
    if not us:
        write(False, 'missing')
        print('github_session INVALID: missing')
        return 1
    cookies = {'user_session': us, 'logged_in': 'yes', '__Host-user_session_same_site': us}
    auth_failed = False
    errors = []
    for label, proxies in [('direct', None), ('proxy', {'http': PROXY, 'https': PROXY})]:
        s = requests.Session()
        s.headers.update({'User-Agent': UA})
        if proxies:
            s.proxies.update(proxies)
        try:
            r = s.get('https://github.com/', cookies=cookies, timeout=20)
            if r.status_code == 200 and 'Sign in to GitHub' not in r.text:
                write(True, 'ok (' + label + ')')
                print('github_session OK via', label)
                return 0
            auth_failed = True
            write(False, 'session expired (' + label + ', http=' + str(r.status_code) + ')')
            print('github_session INVALID via', label, 'http', r.status_code)
            return 1
        except Exception as exc:
            errors.append(label + ': ' + str(exc)[:120])
    write(True, 'network_unreachable (' + '; '.join(errors) + ')')
    print('github_session UNKNOWN (network):', '; '.join(errors)[:180])
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
