#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""WorkBuddy 三账号令牌守卫：每日探活（401 即告警）+ access 到期前 3 天提醒。

- 只调用签到状态接口探活，不主动调 refresh（避免旋转刷新链踢掉 IDE 会话）。
- 告警按「账号 + 类型」去重，同一问题 3 天内只推一次；恢复后自动清除状态。
- 复用 /root/workbuddy_checkin/notification.py 的企业微信 + Telegram 通道。
"""
import argparse
import base64
import datetime
import json
import os
import sys
from pathlib import Path

BASE = Path("/root/workbuddy_checkin")
sys.path.insert(0, str(BASE))
from notification import send_notification
from script.workbuddy.api import WorkBuddyAPI

TOKEN_FILE = BASE / "config" / "token.json"
STATE_FILE = BASE / "logs" / "workbuddy_token_guard_state.json"
DEDUP_DAYS = 3


def jwt_exp(token):
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        return datetime.datetime.fromtimestamp(json.loads(base64.urlsafe_b64decode(seg))["exp"])
    except Exception:
        return None


def fmt(dt):
    return dt.strftime("%Y-%m-%d %H:%M") if dt else "未知"


def load_state():
    try:
        return json.loads(STATE_FILE.read_text(encoding="utf-8"))
    except Exception:
        return {}


def save_state(state):
    STATE_FILE.parent.mkdir(parents=True, exist_ok=True)
    STATE_FILE.write_text(json.dumps(state, ensure_ascii=False, indent=2), encoding="utf-8")


def should_alert(state, key, now):
    last = state.get(key)
    if not last:
        return True
    try:
        return (now - datetime.datetime.fromisoformat(last)).total_seconds() >= DEDUP_DAYS * 86400
    except Exception:
        return True


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=3, help="access 到期前多少天提醒")
    ap.add_argument("--no-probe", action="store_true", help="跳过状态接口探活")
    ap.add_argument("--force", action="store_true", help="忽略去重强制推送")
    args = ap.parse_args()

    now = datetime.datetime.now()
    cfg = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    accounts = cfg.get("workbuddy", {}).get("accounts", [])
    state = load_state()
    issues = []
    active_keys = set()
    summary = []

    for idx, acc in enumerate(accounts):
        name = acc.get("account_name") or f"account{idx}"
        a_exp = jwt_exp(acc.get("access_token", ""))
        r_exp = jwt_exp(acc.get("refresh_token", ""))
        days_left = (a_exp - now).total_seconds() / 86400 if a_exp else -999

        status_ok, status_err = True, ""
        if not args.no_probe:
            api = WorkBuddyAPI(
                acc.get("access_token", ""),
                acc.get("refresh_token", ""),
                uid=acc.get("uid"),
                domain=acc.get("domain"),
            )
            st = api.get_checkin_status()
            status_ok = bool(st.get("success"))
            status_err = st.get("error", "")

        summary.append(f"{name}: access={fmt(a_exp)} (剩{days_left:.1f}天), refresh={fmt(r_exp)}, 探活={'OK' if status_ok else status_err}")

        if days_left <= args.days:
            key = f"{idx}:expiry"
            active_keys.add(key)
            if args.force or should_alert(state, key, now):
                issues.append(f"【到期提醒】{name} access 将于 {fmt(a_exp)} 到期（剩 {days_left:.1f} 天）")
                state[key] = now.isoformat()

        if not status_ok:
            key = f"{idx}:invalid"
            active_keys.add(key)
            if args.force or should_alert(state, key, now):
                issues.append(f"【401/探活失败】{name}: {status_err}")
                state[key] = now.isoformat()

    # 已恢复的告警清除去重状态
    for k in list(state.keys()):
        if k not in active_keys:
            del state[k]
    save_state(state)

    for line in summary:
        print(line)

    if issues:
        content = (
            "WorkBuddy 自动签到令牌需要维护：\n"
            + "\n".join(issues)
            + "\n\n处置：在 IDE WorkBuddy Code 依次登录 3 个账号（每登录一个告诉我，提取 codebuddycn.info 明文态更新 190 config/token.json），"
            + "确保 06:00 / 20:00 自动签到不中断。"
        )
        send_notification(title="WorkBuddy 令牌到期/失效预警", content=content)
        print("alert sent:", len(issues))
    else:
        print("all tokens healthy, no alert")


    # 守卫执行后顺手刷新 190 自托管状态页
    try:
        import subprocess
        subprocess.run([sys.executable, str(BASE / 'ops' / 'render_checkin_page.py')],
                       check=False, timeout=60, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except Exception:
        pass
    # 同步脱敏版到 GitHub Pages
    try:
        import subprocess
        with open(str(BASE / 'logs' / 'pages_publish.log'), 'a', encoding='utf-8') as _lf:
            subprocess.run([sys.executable, str(BASE / 'ops' / 'publish_pages_checkin.py')],
                           check=False, timeout=180, stdout=_lf, stderr=subprocess.STDOUT)
    except Exception:
        pass


if __name__ == "__main__":
    main()
