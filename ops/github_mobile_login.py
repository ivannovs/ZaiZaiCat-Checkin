#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub 密码登录 + GitHub Mobile 设备确认（一次性）。

流程: /login -> /session -> /sessions/verified-device/mobile (显示两位数字)
      -> 用户在 GitHub Mobile App 输入该数字批准 -> 轮询页面直到登录成功
      -> 立即把 user_session 写回 config/token.json 的 agentrouter 账号。
"""
import html as H
import json
import os
import re
import sys
import time
from pathlib import Path

import requests

TOKEN_FILE = Path('/root/workbuddy_checkin/config/token.json')
STATE = Path('/root/workbuddy_checkin/logs/github_login_pending.pkl')
PROXY = 'socks5h://127.0.0.1:10808'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')


def session():
    s = requests.Session()
    s.proxies.update({'http': PROXY, 'https': PROXY})
    s.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml',
                      'Accept-Language': 'en-US,en;q=0.9'})
    return s


def main():
    username = 'ivannovs'
    password = os.environ.get('GITHUB_PASSWORD', '')
    s = session()
    r = s.get('https://github.com/login', timeout=25)
    tok = re.search(r'name="authenticity_token"[^>]*value="([^"]+)"', r.text)
    if not tok:
        print('no authenticity_token'); return 1
    tok = H.unescape(tok.group(1))
    r = s.post('https://github.com/session',
               data={'authenticity_token': tok, 'login': username, 'password': password,
                     'commit': 'Sign in', 'return_to': 'https://github.com/'},
               headers={'Referer': 'https://github.com/login'}, timeout=25)
    print('after /session url:', r.url[:130], flush=True)
    import pickle
    with open(STATE, 'wb') as f:
        pickle.dump(s, f)
    os.chmod(STATE, 0o600)

    if 'verified-device' not in r.url:
        print('no device verify needed', flush=True)
        return finish(s)

    # 取页面上的两位数字
    digits = ''
    for _ in range(5):
        if 'verified-device/mobile' in r.url:
            m = re.search(r'Enter the digits shown below[\s\S]{0,400}?>\s*(\d{1,2})\s*<', r.text)
            if not m:
                txt = re.sub(r'<script[\s\S]*?</script>', '', r.text)
                txt = re.sub(r'<[^>]+>', '|', txt)
                parts = [x.strip() for x in txt.split('|')]
                for i, p in enumerate(parts):
                    if 'digits shown below' in p:
                        for q in parts[i:i + 6]:
                            if re.fullmatch(r'\d{1,2}', q):
                                digits = q; break
                        break
            else:
                digits = m.group(1)
            if digits:
                break
        r = s.get(r.url, timeout=25)
        time.sleep(2)
    print('MOBILE_DIGITS=%s' % (digits or '?'), flush=True)
    print('请在 GitHub Mobile App 批准并输入上面的数字', flush=True)

    deadline = time.time() + 200
    while time.time() < deadline:
        r = s.get('https://github.com/sessions/verified-device/mobile?auto=true', timeout=25)
        if 'verified-device' not in r.url and s.cookies.get('user_session'):
            print('verified', flush=True)
            return finish(s)
        txt = re.sub(r'<script[\s\S]*?</script>', '', r.text)
        txt = re.sub(r'<[^>]+>', ' ', txt); txt = re.sub(r'\s+', ' ', txt)
        if 'Verification request timed out' in txt or 'could not verify your device' in txt:
            print('TIMED_OUT', flush=True)
            break
        time.sleep(3)
    print('not verified in time', flush=True)
    return 2


def finish(s):
    us = s.cookies.get('user_session')
    if not us:
        print('no user_session cookie')
        return 1
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    cfg['agentrouter']['accounts'][0]['github_session'] = us
    TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(TOKEN_FILE, 0o600)
    print('✅ github_session updated len=%d' % len(us), flush=True)
    if STATE.exists():
        STATE.unlink()
    return 0


if __name__ == '__main__':
    sys.exit(main())
