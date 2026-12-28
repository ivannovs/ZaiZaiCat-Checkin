#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""巡检 Agent Router 最近签到结果：出现登录态无效/失败时推企业微信，3 天内去重。

由每 10 分钟的 renew_daemon 调用；只读日志，不发起登录。
"""
import datetime
import json
import sys
from pathlib import Path

BASE = Path('/root/workbuddy_checkin')
sys.path.insert(0, str(BASE))
from notification import send_notification

LOG = BASE / 'logs' / 'agentrouter.log'
STATE = BASE / 'logs' / 'agentrouter_alert_state.json'
DEDUP_HOURS = 72


def main():
    if not LOG.exists():
        return 0
    lines = LOG.read_text(encoding='utf-8', errors='replace').splitlines()[-40:]
    fail_line = ''
    for l in reversed(lines):
        if '❌' in l or '登录态无效' in l or '已过期' in l:
            fail_line = l
            break
        if '✅' in l and '已签到' in l:
            break
    if not fail_line:
        # 清理旧状态
        if STATE.exists():
            STATE.unlink()
        return 0
    now = datetime.datetime.now()
    last = None
    try:
        last = json.loads(STATE.read_text(encoding='utf-8')).get('ts')
    except Exception:
        pass
    if last:
        try:
            if (now - datetime.datetime.fromisoformat(last)).total_seconds() < DEDUP_HOURS * 3600:
                return 0
        except Exception:
            pass
    msg = fail_line.split(' - ')[-1][:200]
    send_notification(title='Agent Router 签到失败预警',
                      content='检测到 Agent Router 登录失败：' + msg +
                              '\n需更新 config/token.json 的 agentrouter.github_session（在 190 侧登录 GitHub 获取 user_session）。')
    STATE.write_text(json.dumps({'ts': now.isoformat(), 'msg': msg}, ensure_ascii=False), encoding='utf-8')
    print('alert sent:', msg)
    return 0


if __name__ == '__main__':
    sys.exit(main())
