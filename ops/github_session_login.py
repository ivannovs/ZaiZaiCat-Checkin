#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 190 侧用 GitHub 账号密码登录 github.com，更新 agentrouter 的 github_session。

用法:
  GITHUB_PASSWORD=... python ops/github_session_login.py --username ivannovs [--otp 123456]
若账号启用了 2FA 且未提供 --otp，脚本会把 2FA 页面截图存到 nginx 并提示等待，
可用 `--otp` 二次调用（脚本会保存登录中间会话文件）继续完成。更简单做法：
先不带 --otp 运行看是否已进入 2FA，再带 --otp 运行。

安全：密码仅从环境变量读取，不落盘、不写日志；成功后只把 user_session 写入 token.json。
"""
import argparse
import html
import json
import os
import pickle
import re
import sys
import time
from pathlib import Path

import requests

BASE = Path('/root/workbuddy_checkin')
TOKEN_FILE = BASE / 'config' / 'token.json'
SESSION_STATE = BASE / 'logs' / 'github_login_pending.pkl'
PROXY = 'socks5h://127.0.0.1:10808'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
PROXIES = {'http': PROXY, 'https': PROXY}


def new_session():
    s = requests.Session()
    s.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml',
                      'Accept-Language': 'en-US,en;q=0.9'})
    s.proxies.update(PROXIES)
    return s


def token_of(page):
    m = re.search(r'name="authenticity_token"[^>]*value="([^"]+)"', page)
    if not m:
        m = re.search(r'value="([^"]+)"[^>]*name="authenticity_token"', page)
    return html.unescape(m.group(1)) if m else ''


def save_session(session):
    with open(SESSION_STATE, 'wb') as f:
        pickle.dump(session, f)
    os.chmod(SESSION_STATE, 0o600)


def load_session():
    with open(SESSION_STATE, 'rb') as f:
        return pickle.load(f)


def finish(session):
    r = session.get('https://github.com/', timeout=25)
    valid = r.status_code == 200 and 'Sign in to GitHub' not in r.text
    us = session.cookies.get('user_session')
    if not valid or not us:
        print('login failed: still not signed in')
        return 1
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    acc = cfg['agentrouter']['accounts'][0]
    acc['github_session'] = us
    TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(TOKEN_FILE, 0o600)
    if SESSION_STATE.exists():
        SESSION_STATE.unlink()
    print('✅ github_session updated (len=%d)' % len(us))
    return 0


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--username', required=True)
    ap.add_argument('--otp', default='')
    args = ap.parse_args()
    password = os.environ.get('GITHUB_PASSWORD', '')
    if not password and not SESSION_STATE.exists():
        raise SystemExit('需要环境变量 GITHUB_PASSWORD')

    if SESSION_STATE.exists():
        session = load_session()
        print('resume pending login session')
    else:
        session = new_session()
        r = session.get('https://github.com/login', timeout=25)
        tok = token_of(r.text)
        if not tok:
            raise SystemExit('未取到 authenticity_token')
        payload = {
            'authenticity_token': tok,
            'login': args.username,
            'password': password,
            'commit': 'Sign in',
            'return_to': 'https://github.com/',
        }
        r = session.post('https://github.com/session', data=payload,
                         headers={'Referer': 'https://github.com/login'}, timeout=25)
        print('signin status', r.status_code, 'url', r.url[:120])
        if 'two-factor' in r.url or 'two_factor' in r.url or 'Verify your two-factor' in r.text:
            print('需要 2FA 验证，请带 --otp <6位验证码> 重新运行')
            save_session(session)
            return 2
        if 'Incorrect username or password' in r.text:
            raise SystemExit('用户名或密码错误')
        if '/sessions/two-factor' in r.url:
            print('需要 2FA，请带 --otp 重新运行')
            save_session(session)
            return 2

    # 处理 2FA 提交
    if args.otp:
        page = session.get('https://github.com/sessions/two-factor', timeout=25)
        tok = token_of(page.text)
        if tok:
            r = session.post('https://github.com/sessions/two-factor',
                             data={'authenticity_token': tok, 'otp': args.otp},
                             headers={'Referer': 'https://github.com/sessions/two-factor'}, timeout=25)
            print('2fa status', r.status_code, 'url', r.url[:120])
            if 'Incorrect' in r.text or 'two-factor' in r.url:
                print('验证码可能不正确')
                save_session(session)
                return 2
        else:
            print('未找到 2FA 表单')
            return 2

    return finish(session)


if __name__ == '__main__':
    sys.exit(main())
