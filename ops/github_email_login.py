#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub 密码登录 + 邮箱设备验证码（单次发码、不重复触发）。

start:  登录 -> 请求邮箱发码（只发一次）-> 保存会话与 authenticity_token，退出等待验证码
verify: 用保存的 token 直接提交 --otp（不再 GET 页面，避免重发码导致旧码作废）
成功即写回 config/token.json 的 agentrouter.github_session。
"""
import argparse
import html as H
import json
import os
import pickle
import re
import sys
from pathlib import Path

import requests

BASE = Path('/root/workbuddy_checkin')
TOKEN_FILE = BASE / 'config' / 'token.json'
STATE = BASE / 'logs' / 'github_login_state.pkl'
PROXY = 'socks5h://127.0.0.1:10808'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')


def new_session():
    s = requests.Session()
    s.proxies.update({'http': PROXY, 'https': PROXY})
    s.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml',
                      'Accept-Language': 'en-US,en;q=0.9'})
    return s


def finish(s):
    us = s.cookies.get('user_session')
    if not us:
        print('no user_session cookie'); return 1
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    cfg['agentrouter']['accounts'][0]['github_session'] = us
    TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(TOKEN_FILE, 0o600)
    if STATE.exists():
        STATE.unlink()
    print('OK github_session updated len=%d' % len(us), flush=True)
    return 0


def start(username, password):
    s = new_session()
    r = s.get('https://github.com/login', timeout=25)
    m = re.search(r'name="authenticity_token"[^>]*value="([^"]+)"', r.text)
    if not m:
        print('no authenticity_token'); return 1
    r = s.post('https://github.com/session',
               data={'authenticity_token': H.unescape(m.group(1)), 'login': username,
                     'password': password, 'commit': 'Sign in', 'return_to': 'https://github.com/'},
               headers={'Referer': 'https://github.com/login'}, timeout=25)
    print('after /session:', r.url[:120], flush=True)
    if 'verified-device' in r.url:
        r = s.get('https://github.com/sessions/two-factor/mobile_metrics?auto=true&reason=verified_devices_prompt',
                  timeout=25)
        print('email page:', r.url[:120], flush=True)
        txt = re.sub(r'<script[\s\S]*?</script>', '', r.text)
        txt = re.sub(r'<[^>]+>', ' ', txt); txt = re.sub(r'\s+', ' ', txt)
        mm = re.search(r'expire at ([^.<]+)', txt)
        print('code expire:', mm.group(1) if mm else '?', flush=True)
        m = re.search(r'name="authenticity_token"[^>]*value="([^"]+)"', r.text)
        if not m:
            print('no token on verify page'); return 1
        with open(STATE, 'wb') as f:
            pickle.dump({'session': s, 'token': H.unescape(m.group(1))}, f)
        os.chmod(STATE, 0o600)
        print('STATE_SAVED waiting for --otp', flush=True)
        return 0
    print('no device verify needed', flush=True)
    return finish(s)


def verify(otp):
    if not STATE.exists():
        print('no pending state; run start first'); return 1
    st = pickle.load(open(STATE, 'rb'))
    s, token = st['session'], st['token']
    r = s.post('https://github.com/sessions/verified-device',
               data={'authenticity_token': token, 'otp': otp},
               headers={'Referer': 'https://github.com/sessions/verified-device'}, timeout=25)
    print('verify url:', r.url[:120], flush=True)
    if 'verified-device' in r.url:
        txt = re.sub(r'<script[\s\S]*?</script>', '', r.text)
        txt = re.sub(r'<[^>]+>', ' ', txt); txt = re.sub(r'\s+', ' ', txt)
        print('still on verify page:', txt[:160], flush=True)
        return 1
    return finish(s)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--username', default='ivannovs')
    ap.add_argument('--otp', default='')
    ap.add_argument('--start', action='store_true')
    args = ap.parse_args()
    if args.start:
        pw = os.environ.get('GITHUB_PASSWORD', '')
        if not pw:
            raise SystemExit('need GITHUB_PASSWORD env')
        return start(args.username, pw)
    if args.otp:
        return verify(args.otp)
    ap.print_help()
    return 1


if __name__ == '__main__':
    sys.exit(main())
