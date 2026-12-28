#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""轻量刷新 Agent Router 余额（复用签到保存的会话 Cookie，不重新登录）。

由每 10 分钟的巡检调用；读取 config/agentrouter_session.json 中的 Cookie 与 new-api-user，
请求 /api/user/self 更新余额，写回 logs/agentrouter_balance.json 供 checkin.html 展示。
会话失效时保留旧值并标注 stale，等待每日 20:40 签到重新登录刷新。
"""
import json
import os
import sys
import time
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')
sys.path.insert(0, str(BASE / 'script' / 'agentrouter'))
from api import AgentRouterAPI

TOKEN_FILE = BASE / 'config' / 'token.json'
SESSION_FILE = BASE / 'config' / 'agentrouter_session.json'
BALANCE_FILE = BASE / 'logs' / 'agentrouter_balance.json'


def main():
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    accounts = cfg.get('agentrouter', {}).get('accounts', [])
    if not accounts:
        print('no agentrouter account')
        return 0
    acc = accounts[0]
    if not SESSION_FILE.exists():
        print('no saved session yet (wait for 20:40 checkin)')
        return 0
    state = json.loads(SESSION_FILE.read_text(encoding='utf-8'))
    api = AgentRouterAPI(base_url=acc.get('base_url') or '',
                         github_session=acc.get('github_session') or '',
                         user_id=str(acc.get('user_id') or state.get('user_id') or ''),
                         proxy='', verify=None)
    session = api._new_session()
    session.cookies.update(state.get('cookies') or {})
    info = api.get_user_self(session)
    now = time.strftime('%Y-%m-%d %H:%M:%S')
    if info.get('success'):
        user = info.get('user') or {}
        quota_usd = api.quota_to_usd(user.get('quota'))
        out = {
            'account_name': acc.get('account_name') or '',
            'display_name': user.get('display_name') or user.get('username') or state.get('display_name') or '',
            'quota_usd': quota_usd,
            'used_usd': api.quota_to_usd(user.get('used_quota')),
            'group': user.get('group') or '',
            'status': 'ok',
            'updated_at': now,
        }
        # 同步回签到会话文件，保留原 cookies
        state['quota_usd'] = quota_usd
        state['updated_at'] = now
        SESSION_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding='utf-8')
        os.chmod(SESSION_FILE, 0o600)
        print(f'balance ok: ${quota_usd} group={out["group"]} updated={now}')
    else:
        out = {
            'account_name': acc.get('account_name') or '',
            'display_name': state.get('display_name') or '',
            'quota_usd': state.get('quota_usd'),
            'status': 'stale',
            'error': info.get('error') or '查询失败',
            'updated_at': state.get('updated_at') or now,
            'checked_at': now,
        }
        print(f'balance stale: {out["error"]} (last ${state.get("quota_usd")})')
    BALANCE_FILE.write_text(json.dumps(out, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(BALANCE_FILE, 0o600)
    return 0


if __name__ == '__main__':
    sys.exit(main())
