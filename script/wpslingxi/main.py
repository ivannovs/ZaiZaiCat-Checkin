#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
new Env('WPS灵犀签到');
cron: 40 8 * * *

WPS 灵犀每日签到包装脚本：
- 从 config/token.json 的 wps.accounts 读取 Cookie（复用现有 WPS 账号，无需重复抓包）
- 调用 script/wpslingxi/wpslingxi_daily.py 完成签到/成长计划领取/余额回读
- 结果写 logs/wpslingxi.log 并复用项目通知通道推送
"""
import json
import os
import subprocess
import sys
import time
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')
sys.path.insert(0, str(BASE))
TOKEN_FILE = BASE / 'config' / 'token.json'
SCRIPT = BASE / 'script' / 'wpslingxi' / 'wpslingxi_daily.py'
LOG = BASE / 'logs' / 'wpslingxi.log'
RESULT_JSONL = BASE / 'logs' / 'wpslingxi_results.jsonl'


def accounts_cookie():
    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    accs = cfg.get('wps', {}).get('accounts', [])
    parts = []
    for a in accs:
        name = a.get('account_name') or 'WPS'
        c = (a.get('cookies') or '').strip()
        if c:
            parts.append(f'{name}|{c}')
    return parts


def main():
    cookies = accounts_cookie()
    if not cookies:
        print('未找到 WPS 账号 Cookie')
        return 1
    env = os.environ.copy()
    env['WPSLINGXI_COOKIES'] = '\n'.join(cookies)
    env['WPSLINGXI_NOTIFY'] = '0'
    env['WPSLINGXI_JSONL'] = str(RESULT_JSONL)
    r = subprocess.run([sys.executable, str(SCRIPT)], cwd=str(BASE), env=env,
                       capture_output=True, text=True, timeout=600)
    out = (r.stdout or '') + (r.stderr or '')
    ts = time.strftime('%Y-%m-%d %H:%M:%S')
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(f'===== {ts} =====\n' + out.strip() + '\n')

    # 解析结果行（脚本输出形如：✅ WPS-1 · claimed · ...；结果: 1/1 成功）
    summary_lines = [l.strip() for l in out.splitlines() if l.strip().startswith('✅') or l.strip().startswith('❌')]
    ok = r.returncode == 0
    try:
        from notification import send_notification
        send_notification(
            title='WPS 灵犀签到结果',
            content='\n'.join(summary_lines[:10]) or out.strip()[-500:],
        )
    except Exception as exc:
        print('通知发送失败:', exc)
    print('\n'.join(summary_lines[:10]) or out.strip()[-300:])
    return 0 if ok else 1


if __name__ == '__main__':
    sys.exit(main())
