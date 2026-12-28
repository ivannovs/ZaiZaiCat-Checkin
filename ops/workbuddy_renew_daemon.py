#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 令牌到期自愈守护：到期前在 checkin.html 挂登录二维码，用户扫码后自动续期。

判定需要续期的条件（任一满足）：
- 状态查询返回 401/令牌失效；
- refresh 链刷新失败（会顺手回写成功刷新的新令牌）；
- access_token 剩余 <= 3 天。

每次 cron 只处理一个待续期账号，生成二维码后等待扫码（二维码在二维码页每 90 秒自动刷新，
扫码进入账号选择页后冻结并自动点选对应个人账号）；成功后自动跑一次签到、刷新状态页并推 GitHub Pages。
"""
import base64
import datetime
import json
import os
import subprocess
import sys
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')
sys.path.insert(0, str(BASE / 'script'))
from workbuddy.api import WorkBuddyAPI

TOKEN_FILE = BASE / 'config' / 'token.json'
STATE_FILE = BASE / 'logs' / 'renew_state.json'
QR_PNG = Path('/usr/share/nginx/html/checkin_qr.png')
PY_EXE = sys.executable


def claims(t):
    s = t.split('.')[1]; s += '=' * (-len(s) % 4)
    return json.loads(base64.urlsafe_b64decode(s))


def days_left(t):
    try:
        return (datetime.datetime.fromtimestamp(claims(t)['exp']) - datetime.datetime.now()).total_seconds() / 86400
    except Exception:
        return -999


def run(cmd, timeout=1800):
    return subprocess.run(cmd, cwd=str(BASE), capture_output=True, text=True, timeout=timeout)


def ensure_github_mobile_renew():
    """GitHub 会话失效时在后台发起 GitHub Mobile 确认；已在等待则不重复发起。"""
    state_file = BASE / 'logs' / 'github_mobile_state.json'
    try:
        st = json.loads(state_file.read_text(encoding='utf-8'))
    except Exception:
        st = {}
    if st.get('status') == 'waiting_confirm':
        print('github mobile confirm already pending, skip new request', flush=True)
        return
    subprocess.Popen([PY_EXE, str(BASE / 'ops' / 'github_mobile_renew.py'), '600'],
                     cwd=str(BASE), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True)
    print('github mobile renew started in background', flush=True)


def main():
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    accounts = cfg['workbuddy']['accounts']
    pending = []
    for idx, acc in enumerate(accounts):
        api = WorkBuddyAPI(acc['access_token'], acc.get('refresh_token'), uid=acc.get('uid'), domain=acc.get('domain'))
        # 主动刷新一次：成功即顺延令牌，失败说明 refresh 链已不可用
        ref = api.refresh_access_token()
        if ref['success']:
            acc['access_token'] = api.access_token
            acc['refresh_token'] = api.refresh_token
            acc['domain'] = api.domain
            TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
            os.chmod(TOKEN_FILE, 0o600)
        st = api.get_checkin_status()
        if (not ref['success']) or (not st['success']) or days_left(acc['access_token']) <= 3:
            pending.append((idx, acc.get('account_name') or f'acct{idx}',
                            'refresh失败' if not ref['success'] else ('状态401' if not st['success'] else 'access<=3天')))
            print(f'needs renewal: [{idx}] {acc.get("account_name")} ({pending[-1][2]})')
        else:
            print(f'healthy: [{idx}] {acc.get("account_name")} (access剩{days_left(acc["access_token"]):.1f}天)')

    if not pending:
        if STATE_FILE.exists():
            STATE_FILE.unlink()
        if QR_PNG.exists():
            QR_PNG.unlink()
        print('all healthy, no renewal needed')
        # 巡检完成：探测 GitHub 会话、检查 Agent Router 签到失败告警、刷新余额，再刷新状态页与 GitHub Pages
        gh = run([PY_EXE, str(BASE / 'ops' / 'agentrouter_github_probe.py')], timeout=90)
        run([PY_EXE, str(BASE / 'ops' / 'cloudflare_usage.py')], timeout=60)
        print('github probe:', (gh.stdout or gh.stderr).strip()[:160], flush=True)
        if gh.returncode != 0:
            ensure_github_mobile_renew()
        run([PY_EXE, str(BASE / 'ops' / 'agentrouter_alert_guard.py')], timeout=60)
        run([PY_EXE, str(BASE / 'ops' / 'agentrouter_balance.py')], timeout=120)
        run([PY_EXE, str(BASE / 'ops' / 'render_checkin_page.py')], timeout=120)
        run([PY_EXE, str(BASE / 'ops' / 'publish_pages_checkin.py')], timeout=240)
        print('dashboard refreshed', flush=True)
        return 0

    idx, name, reason = pending[0]
    print(f'starting QR renewal for [{idx}] {name}, reason={reason}', flush=True)
    STATE_FILE.write_text(json.dumps({'status': 'starting', 'account': idx, 'account_name': name,
                                      'reason': reason, 'ts': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')},
                                     ensure_ascii=False, indent=2), encoding='utf-8')
    r = run([PY_EXE, str(BASE / 'ops' / 'workbuddy_headless_oauth.py'),
             '--account', str(idx), '--timeout', '900'], timeout=960)
    print((r.stdout or r.stderr).strip()[-1000:], flush=True)
    if r.returncode == 0:
        run([PY_EXE, str(BASE / 'script' / 'workbuddy' / 'main.py')], timeout=180)
        run([PY_EXE, str(BASE / 'ops' / 'agentrouter_github_probe.py')], timeout=90)
        run([PY_EXE, str(BASE / 'ops' / 'cloudflare_usage.py')], timeout=60)
        run([PY_EXE, str(BASE / 'ops' / 'agentrouter_alert_guard.py')], timeout=60)
        run([PY_EXE, str(BASE / 'ops' / 'agentrouter_balance.py')], timeout=120)
        run([PY_EXE, str(BASE / 'ops' / 'render_checkin_page.py')], timeout=120)
        run([PY_EXE, str(BASE / 'ops' / 'publish_pages_checkin.py')], timeout=180)
        print('renewal completed and page published', flush=True)
    return r.returncode


if __name__ == '__main__':
    sys.exit(main())
