#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""GitHub 会话失效时，在 190 侧发起 GitHub Mobile 设备确认，并把确认数字挂到 checkin.html。

流程:
  1) 用配置中的 GitHub 账号密码登录 github.com（密码来自环境变量 GITHUB_PASSWORD，
     或 config/github_login.json 中的 username/password）。
  2) GitHub 进入设备确认页，页面显示两位数字（如 19），把该数字写入
     logs/github_mobile_state.json，供 checkin.html 展示。
  3) 后台轮询页面：用户在 GitHub Mobile App 输入该数字确认后，页面跳转即登录成功，
     立刻把 user_session 写回 config/token.json 并清理状态。

注意: 不要反复 GET 页面/重发，否则会让请求作废；这里只进一次页面，之后只在
      同一 URL 上轮询（GitHub 页面本身用 auto=true 自动完成）。
"""
import html as H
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
STATE_FILE = BASE / 'logs' / 'github_mobile_state.json'
PENDING = BASE / 'logs' / 'github_mobile_pending.pkl'
LOGIN_CFG = BASE / 'config' / 'github_login.json'
PROXY = 'socks5h://127.0.0.1:10808'
UA = ('Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36')
URL = 'https://github.com/sessions/verified-device/mobile?auto=true'


def write_state(**kw):
    kw.setdefault('ts', time.strftime('%Y-%m-%d %H:%M:%S'))
    STATE_FILE.write_text(json.dumps(kw, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(STATE_FILE, 0o600)


def creds():
    user = os.environ.get('GITHUB_USER', '')
    pw = os.environ.get('GITHUB_PASSWORD', '')
    if (not user or not pw) and LOGIN_CFG.exists():
        c = json.loads(LOGIN_CFG.read_text(encoding='utf-8'))
        user = user or c.get('username', '')
        pw = pw or c.get('password', '')
    return user, pw


def new_session():
    s = requests.Session()
    s.proxies.update({'http': PROXY, 'https': PROXY})
    s.headers.update({'User-Agent': UA, 'Accept': 'text/html,application/xhtml+xml',
                      'Accept-Language': 'en-US,en;q=0.9'})
    return s


def finish(s):
    us = s.cookies.get('user_session')
    if not us:
        return False
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    cfg['agentrouter']['accounts'][0]['github_session'] = us
    TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(TOKEN_FILE, 0o600)
    write_state(status='done', digits='')
    for f in (PENDING,):
        if f.exists():
            f.unlink()
    print('github_session updated', flush=True)
    return True


def main():
    timeout = int(sys.argv[1]) if len(sys.argv) > 1 else 300
    user, pw = creds()
    if not user or not pw:
        write_state(status='need_credentials', digits='')
        print('缺少 GitHub 账号密码（config/github_login.json 或 GITHUB_USER/GITHUB_PASSWORD）')
        return 1
    s = new_session()
    r = s.get('https://github.com/login', timeout=25)
    m = re.search(r'name="authenticity_token"[^>]*value="([^"]+)"', r.text)
    if not m:
        write_state(status='failed', digits='', reason='login page parse failed')
        return 1
    payload = {'authenticity_token': H.unescape(m.group(1)), 'login': user,
               'password': pw, 'commit': 'Sign in', 'return_to': 'https://github.com/'}
    try:
        r = s.post('https://github.com/session', data=payload,
                   headers={'Referer': 'https://github.com/login'}, timeout=25)
    except Exception:
        s.proxies.update({'http': PROXY, 'https': PROXY})
        r = s.post('https://github.com/session', data=payload,
                   headers={'Referer': 'https://github.com/login'}, timeout=25)
    if 'verified-device' not in r.url:
        if finish(s):
            return 0
        write_state(status='failed', digits='', reason='login rejected')
        return 1

    # 取两位确认数字（仅此一次页面加载）
    digits = ''
    m = re.search(r'Enter the digits shown below[\s\S]{0,300}?(\d{1,2})', r.text)
    if m:
        digits = m.group(1)
    if not digits:
        txt = re.sub(r'<[^>]+>', '|', re.sub(r'<script[\s\S]*?</script>', '', r.text))
        parts = [x.strip() for x in txt.split('|')]
        for i, v in enumerate(parts):
            if 'digits shown below' in v:
                for q in parts[i:i + 8]:
                    if re.fullmatch(r'\d{1,2}', q):
                        digits = q
                        break
                break
    with open(PENDING, 'wb') as f:
        pickle.dump(s, f)
    os.chmod(PENDING, 0o600)
    write_state(status='waiting_confirm', digits=digits, account='ivannovs')
    print('digits=%s waiting confirm' % digits, flush=True)

    deadline = time.time() + timeout
    while time.time() < deadline:
        r = s.get(URL, timeout=25)
        if 'verified-device' not in r.url and s.cookies.get('user_session'):
            return 0 if finish(s) else 1
        txt = re.sub(r'<[^>]+>', ' ', re.sub(r'<script[\s\S]*?</script>', '', r.text))
        txt = re.sub(r'\s+', ' ', txt)
        if 'timed out' in txt or 'could not verify' in txt:
            write_state(status='expired', digits='')
            print('expired', flush=True)
            return 2
        time.sleep(4)
    write_state(status='timeout', digits='')
    print('timeout', flush=True)
    return 2


if __name__ == '__main__':
    sys.exit(main())
