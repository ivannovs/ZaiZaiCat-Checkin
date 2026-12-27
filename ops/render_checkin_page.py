#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""生成 190 自托管的签到状态展示页 /checkin.html。

只展示状态数据（账号名、域、今日是否签到、连签、到期日、任务心跳），
不输出 uid、token、哈希或任何配置路径。
每次 WorkBuddy 签到或令牌守卫执行后自动刷新。
"""
import base64
import datetime
import html
import json
import argparse
import os
import sys
from pathlib import Path

BASE = Path("/root/workbuddy_checkin")
sys.path.insert(0, str(BASE))
from script.workbuddy.api import WorkBuddyAPI

TOKEN_FILE = BASE / "config" / "token.json"
OUT_FILE = Path("/usr/share/nginx/html/checkin.html")
TZ = datetime.timezone(datetime.timedelta(hours=8))

HEARTBEATS = [
    ("WorkBuddy 签到", BASE / "logs" / "checkin.log"),
    ("令牌守卫", BASE / "logs" / "workbuddy_token_guard.log"),
    ("Agent Router", BASE / "logs" / "agentrouter.log"),
    ("Trae CN", BASE / "logs" / "trae_checkin.log"),
    ("WPS", BASE / "logs" / "wps_checkin.log"),
]


def jwt_exp(token):
    try:
        seg = token.split(".")[1]
        seg += "=" * (-len(seg) % 4)
        return datetime.datetime.fromtimestamp(
            json.loads(base64.urlsafe_b64decode(seg))["exp"], TZ
        )
    except Exception:
        return None


def fmt(dt, with_time=True):
    if dt is None:
        return "未知"
    return dt.strftime("%Y-%m-%d %H:%M" if with_time else "%Y-%m-%d")


def esc(s):
    return html.escape(str(s), quote=True)


def mask_middle(s):
    """保留首尾字符，中间以 * 替代（用于 GitHub Pages 公开脱敏页）"""
    s = str(s or '')
    if len(s) <= 1:
        return '*'
    if len(s) == 2:
        return s[0] + '*'
    return s[0] + '*' * (len(s) - 2) + s[-1]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--mask', action='store_true', help='账号名与域脱敏，用于公开页面')
    ap.add_argument('--out', default=str(OUT_FILE), help='输出 HTML 路径')
    args = ap.parse_args()
    out_file = Path(args.out)
    now = datetime.datetime.now(TZ)
    cfg = json.loads(TOKEN_FILE.read_text(encoding="utf-8"))
    accounts = cfg.get("workbuddy", {}).get("accounts", [])

    rows = []
    checked = 0
    earliest_exp = None
    for acc in accounts:
        name = acc.get("account_name") or "未命名"
        domain = acc.get("domain") or ""
        if args.mask:
            name = mask_middle(name)
            domain = mask_middle(domain)
        a_exp = jwt_exp(acc.get("access_token", ""))
        r_exp = jwt_exp(acc.get("refresh_token", ""))
        days_left = (a_exp - now).total_seconds() / 86400 if a_exp else -999
        if a_exp and (earliest_exp is None or a_exp < earliest_exp):
            earliest_exp = a_exp

        api = WorkBuddyAPI(
            acc.get("access_token", ""),
            acc.get("refresh_token", ""),
            uid=acc.get("uid"),
            domain=domain,
        )
        st = api.get_checkin_status()
        if st.get("success") and st.get("today_checked_in"):
            checked += 1
            badge = '<span class="badge ok">今日已签</span>'
            note = "正常"
        elif st.get("success"):
            badge = '<span class="badge warn">待签到</span>'
            note = "状态正常，等待签到"
        else:
            badge = '<span class="badge bad">异常</span>'
            note = "令牌失效或接口异常，需重登更新"

        streak = st.get("streak_days", 0) if st.get("success") else 0
        credit = st.get("daily_credit", 0) if st.get("success") else 0
        exp_cls = "exp-soon" if days_left <= 3 else ("exp-mid" if days_left <= 7 else "")
        exp_text = f"{fmt(a_exp)} <small>(剩 {days_left:.1f} 天)</small>" if a_exp else "未知"
        rows.append(
            "<tr>"
            f"<td class='name'>{esc(name)}</td>"
            f"<td class='mono'>{esc(domain)}</td>"
            f"<td>{badge}</td>"
            f"<td class='num'>{streak}</td>"
            f"<td class='num'>{credit}</td>"
            f"<td class='{exp_cls}'>{exp_text}</td>"
            f"<td class='mono'>{fmt(r_exp, False) if r_exp else '未知'}</td>"
            f"<td>{esc(note)}</td>"
            "</tr>"
        )

    hb_rows = []
    for label, path in HEARTBEATS:
        if path.exists():
            mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime, TZ)
            age_h = (now - mtime).total_seconds() / 3600
            age = f"{age_h:.1f} 小时前" if age_h < 48 else f"{age_h/24:.1f} 天前"
            fresh = "ok" if age_h <= 26 else "warn"
            hb_rows.append(
                f"<tr><td>{esc(label)}</td><td class='mono'>{fmt(mtime)}</td>"
                f"<td class='{fresh}'>{age}</td></tr>"
            )
        else:
            hb_rows.append(f"<tr><td>{esc(label)}</td><td class='mono'>—</td><td class='warn'>暂无日志</td></tr>")

    earliest_str = fmt(earliest_exp, False) if earliest_exp else "未知"
    earliest_days = (earliest_exp - now).total_seconds() / 86400 if earliest_exp else 0
    alert_cls = "danger" if earliest_days <= 3 else ""

    doc = f"""<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1">
<title>190 自动签到状态</title>
<style>
:root{{--bg:#f6f7fb;--card:#fff;--ink:#1f2430;--muted:#6b7280;--line:#e5e7eb;--ok:#0f9d58;--warn:#d97706;--bad:#dc2626}}
*{{box-sizing:border-box}}
body{{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 -apple-system,BlinkMacSystemFont,"Segoe UI","Microsoft YaHei",sans-serif}}
.wrap{{max-width:1100px;margin:0 auto;padding:28px 18px 48px}}
h1{{font-size:24px;margin:0 0 4px}}
.sub{{color:var(--muted);font-size:13px;margin-bottom:20px}}
.cards{{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:14px;margin-bottom:22px}}
.card{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:16px 18px}}
.card .k{{color:var(--muted);font-size:12px}}
.card .v{{font-size:26px;font-weight:650;margin-top:4px}}
.card .v small{{font-size:13px;font-weight:400;color:var(--muted)}}
.danger .v{{color:var(--bad)}}
section{{background:var(--card);border:1px solid var(--line);border-radius:10px;padding:18px 20px;margin-bottom:18px;overflow-x:auto}}
h2{{font-size:16px;margin:0 0 12px}}
table{{width:100%;border-collapse:collapse;font-size:14px;white-space:nowrap}}
th,td{{padding:10px 12px;text-align:left;border-bottom:1px solid var(--line)}}
th{{color:var(--muted);font-weight:600;font-size:12px;background:#fafbfc}}
tr:last-child td{{border-bottom:0}}
.name{{font-weight:600}}
.num{{text-align:right;font-variant-numeric:tabular-nums}}
.mono{{font-family:ui-monospace,Consolas,monospace;font-size:12px;color:var(--muted)}}
.badge{{display:inline-block;padding:2px 9px;border-radius:999px;font-size:12px;font-weight:600}}
.badge.ok{{background:#e6f7ee;color:var(--ok)}}
.badge.warn{{background:#fef3e2;color:var(--warn)}}
.badge.bad{{background:#fdeaea;color:var(--bad)}}
.exp-soon{{color:var(--bad);font-weight:600}}
.exp-mid{{color:var(--warn)}}
.ok{{color:var(--ok)}}
.warn{{color:var(--warn)}}
small{{color:var(--muted)}}
footer{{color:var(--muted);font-size:12px;margin-top:16px}}
</style></head><body><div class="wrap">
<h1>190 自动签到状态</h1>
<div class="sub">WorkBuddy 三账号 · 最后刷新 {fmt(now)} (UTC+8)</div>
<div class="cards">
  <div class="card"><div class="k">账号总数</div><div class="v">{len(accounts)}</div></div>
  <div class="card"><div class="k">今日已签</div><div class="v">{checked} <small>/ {len(accounts)}</small></div></div>
  <div class="card{' danger' if earliest_days <= 3 else ''}"><div class="k">最早 access 到期</div><div class="v" style="font-size:19px">{earliest_str} <small>(剩 {earliest_days:.1f} 天)</small></div></div>
</div>
<section><h2>WorkBuddy 账号</h2>
<table><thead><tr><th>账号</th><th>域</th><th>今日状态</th><th>连签天数</th><th>每日积分</th><th>access 到期</th><th>refresh 到期</th><th>说明</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="8">暂无账号</td></tr>'}</tbody></table></section>
<section><h2>任务心跳（最近运行）</h2>
<table><thead><tr><th>任务</th><th>最近运行</th><th>距今</th></tr></thead>
<tbody>{''.join(hb_rows)}</tbody></table></section>
<footer>仅展示运行状态，不含任何令牌或凭据；每次签到与令牌守卫执行后自动刷新。</footer>
</div></body></html>
"""
    out_file.parent.mkdir(parents=True, exist_ok=True)
    tmp = out_file.with_suffix(".html.tmp")
    tmp.write_text(doc, encoding="utf-8")
    os.replace(tmp, out_file)
    os.chmod(out_file, 0o644)
    print(f"rendered {out_file} (mask={args.mask}): {checked}/{len(accounts)} checked, earliest exp {earliest_str}")


if __name__ == "__main__":
    main()
