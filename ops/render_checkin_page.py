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
import re
import sys
from pathlib import Path

BASE = Path("/root/workbuddy_checkin")
sys.path.insert(0, str(BASE))
from script.workbuddy.api import WorkBuddyAPI
from script.trae.api import (
    TraeWebAPI, login_refresh, DEFAULT_USER_AGENT as TRAE_UA,
    _get_session as trae_session,
)
from script.wps.api import WPSAPI

TOKEN_FILE = BASE / "config" / "token.json"
OUT_FILE = Path("/usr/share/nginx/html/checkin.html")
RENEW_STATE = BASE / "logs" / "renew_state.json"
TZ = datetime.timezone(datetime.timedelta(hours=8))

HEARTBEATS = [
    ("WorkBuddy 签到", BASE / "logs" / "checkin.log"),
    ("Agent Router", BASE / "logs" / "agentrouter.log"),
    ("Trae CN", BASE / "logs" / "trae_checkin.log"),
    ("WPS", BASE / "logs" / "wps_checkin.log"),
    ("WPS 灵犀", BASE / "logs" / "wpslingxi.log"),
    ("令牌守卫", BASE / "logs" / "workbuddy_token_guard.log"),
    ("v2rayN 夜间优选", BASE / "logs" / "v2rayn_best_node.log"),
    ("v2rayN 交易日历启停", BASE / "logs" / "v2rayn_session_switch.log"),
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


def fmt_points(val):
    if val is None:
        return '—'
    return f"{val:,.2f}".rstrip('0').rstrip('.') + ' <small>pt</small>'


def trae_credit_balance(acc):
    """查询 Trae CN 当前可用积分余额（失败返回 None，不编造数值）"""
    try:
        sessionid = str(acc.get('sessionid') or '').strip()
        if sessionid:
            lr = login_refresh(sessionid)
            if not lr['success']:
                return None
            session = lr['session']
        else:
            session = str(acc.get('session') or '').strip()
        if session:
            web = TraeWebAPI(session)
            if not web._fetch_jwt()['success']:
                return None
            jwt = web._jwt
        else:
            jwt = str(acc.get('access_token') or '').strip()
        if not jwt:
            return None
        headers = {
            'Authorization': f'Cloud-IDE-JWT {jwt}',
            'Content-Type': 'application/json',
            'User-Agent': TRAE_UA,
            'Accept': 'application/json, text/plain, */*',
        }
        r = trae_session().post(
            'https://api.trae.cn/trae/api/v2/pay/ide_user_ent_usage',
            headers=headers, json={'require_usage': True, 'req_source': 1}, timeout=20,
        )
        if r.status_code != 200:
            return None
        body = r.json()
        val = body.get('total_balance')
        if val is None:
            us = body.get('usage_summary') or {}
            if 'total_amount' in us and 'consumed_amount' in us:
                val = float(us['total_amount']) - float(us['consumed_amount'])
        return float(val) if val is not None else None
    except Exception:
        return None


def wps_credit_balance(acc):
    """查询 WPS 当前积分余额（失败返回 None）"""
    try:
        cookies = str(acc.get('cookies') or '').strip()
        if not cookies:
            return None
        info = WPSAPI(cookies, acc.get('user_agent')).get_user_info()
        if not info.get('success'):
            return None
        val = info.get('points')
        return float(val) if val is not None else None
    except Exception:
        return None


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

    try:
        gh_state = json.loads((BASE / "logs" / "agentrouter_github_state.json").read_text(encoding="utf-8"))
    except Exception:
        gh_state = {}

    try:
        gh_mobile = json.loads((BASE / "logs" / "github_mobile_state.json").read_text(encoding="utf-8"))
    except Exception:
        gh_mobile = {}

    try:
        cf_usage = json.loads((BASE / "logs" / "cloudflare_usage.json").read_text(encoding="utf-8"))
    except Exception:
        cf_usage = {}

    renew = {}
    try:
        renew = json.loads(RENEW_STATE.read_text(encoding='utf-8'))
    except Exception:
        renew = {}
    renew_pending = renew.get('status') in ('starting', 'waiting_scan', 'selected')

    rows = []
    checked = 0
    earliest_exp = None
    for idx, acc in enumerate(accounts):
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
        bal = api.get_credit_balance()
        pts_text = fmt_points(bal.get('total_credits') if bal.get('success') else None)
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
        if renew_pending and renew.get('account') == idx:
            exp_text += ' <span class="badge warn">待扫码续期</span>' 
        rows.append(
            "<tr>"
            f"<td class='name'>{esc(name)}</td>"
            f"<td class='mono'>{esc(domain)}</td>"
            f"<td>{badge}</td>"
            f"<td class='num'>{streak}</td>"
            f"<td class='num'>{credit}</td>"
            f"<td class='num'>{pts_text}</td>"
            f"<td class='{exp_cls}'>{exp_text}</td>"
            f"<td class='mono'>{fmt(r_exp, False) if r_exp else '未知'}</td>"
            f"<td>{esc(note)}</td>"
            "</tr>"
        )

    known_names = [a.get("account_name") or "" for a in accounts] + ["小1万"]

    def clean_summary(text):
        text = re.sub(r'https?://\S+', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        if args.mask:
            for n in known_names:
                if n:
                    text = text.replace(n, mask_middle(n))
        return text[:150]

    def summarize(label, path):
        """从日志尾部提取最近一条结果摘要与状态等级"""
        if not path.exists():
            return "warn", "暂无日志"
        try:
            lines = path.read_text(encoding='utf-8', errors='replace').splitlines()[-80:]
        except Exception:
            return "warn", "日志读取失败"
        text = "\n".join(lines)
        if label == "WorkBuddy 签到":
            m = list(re.finditer(r'签到成功: (\d+)', text))
            d = list(re.finditer(r'今日已签: (\d+)', text))
            f = list(re.finditer(r'签到失败: (\d+)', text))
            if m:
                ok_n, done_n, fail_n = m[-1].group(1), d[-1].group(1) if d else '?', f[-1].group(1) if f else '?'
                cls = "bad" if fail_n not in ('?', '0') else "ok"
                return cls, f"签到成功 {ok_n} / 今日已签 {done_n} / 失败 {fail_n}"
        if label == "Agent Router":
            hits = [l for l in lines if ('✅' in l or '❌' in l or '余额' in l) and '推送' not in l]
            if hits:
                l = hits[-1]
                return ("bad" if '❌' in l or '失败' in l else "ok"), clean_summary(l.split(' - ', 2)[-1] if l.count(' - ') >= 2 else l)
        if label == "Trae CN":
            m = list(re.finditer(r'签到成功: (\d+)', text))
            d = list(re.finditer(r'今日已签: (\d+)', text))
            f = list(re.finditer(r'签到失败: (\d+)', text))
            if m:
                fail_n = f[-1].group(1) if f else '?'
                return ("bad" if fail_n not in ('?', '0') else "ok"), f"签到成功 {m[-1].group(1)} / 今日已签 {d[-1].group(1) if d else '?'} / 失败 {fail_n}"
        if label == "WPS":
            hits = [l for l in lines if '签到成功' in l or '失败' in l or '任务中心' in l]
            if hits:
                l = hits[-1]
                return ("bad" if '失败' in l else "ok"), clean_summary(l.split('|', 2)[-1].strip())
        if label == "令牌守卫":
            if 'alert sent' in text:
                return "warn", "探活或到期预警已推送，请检查账号"
            if 'all tokens healthy' in text:
                return "ok", "全部令牌探活正常，无到期预警"
        if label == "v2rayN 夜间优选":
            hits = [l for l in lines if '可用节点=' in l or '切换并重启完成' in l]
            if hits:
                return "ok", clean_summary(hits[-1])
        if label == "v2rayN 交易日历启停":
            hits = [l for l in lines if 'action=' in l or '->' in l]
            if hits:
                return "ok", clean_summary(hits[-1])
        return "ok", "运行正常"

    hb_rows = []
    for label, path in HEARTBEATS:
        if path.exists():
            mtime = datetime.datetime.fromtimestamp(path.stat().st_mtime, TZ)
            age_h = (now - mtime).total_seconds() / 3600
            age = f"{age_h:.1f} 小时前" if age_h < 48 else f"{age_h/24:.1f} 天前"
            fresh = "ok" if age_h <= 26 else "warn"
            s_cls, summary = summarize(label, path)
            hb_rows.append(
                f"<tr><td>{esc(label)}</td><td class='mono'>{fmt(mtime)}</td>"
                f"<td class='{fresh}'>{age}</td><td class='{s_cls}'>{esc(summary)}</td></tr>"
            )
        else:
            hb_rows.append(f"<tr><td>{esc(label)}</td><td class='mono'>—</td><td class='warn'>暂无日志</td><td class='warn'>未运行</td></tr>")

    def mask_text(text):
        text = re.sub(r'https?://\S+', '', text)
        text = re.sub(r'\s+', ' ', text).strip()
        if args.mask:
            for n in all_names:
                if n:
                    text = text.replace(n, mask_middle(n))
            text = re.sub(r'#(\d+)', lambda m: '#' + mask_middle(m.group(1)), text)
        return text[:140]

    def mod_lines(path):
        try:
            return path.read_text(encoding='utf-8', errors='replace').splitlines()[-200:]
        except Exception:
            return []

    all_names = list(known_names)
    for mod in ('agentrouter', 'trae', 'wps'):
        for a in cfg.get(mod, {}).get('accounts', []):
            n = a.get('account_name') or ''
            if n and n not in all_names:
                all_names.append(n)

    def mod_mtime(path):
        return datetime.datetime.fromtimestamp(path.stat().st_mtime, TZ) if path.exists() else None

    def badge_ok(txt='成功'):
        return f'<span class="badge ok">{esc(txt)}</span>'

    def badge_bad(txt='失败'):
        return f'<span class="badge bad">{esc(txt)}</span>'

    def badge_warn(txt='待签'):
        return f'<span class="badge warn">{esc(txt)}</span>'

    # ---- Agent Router 详情（余额优先取每 10 分钟刷新的实时值） ----
    ar_lines = mod_lines(BASE / 'logs' / 'agentrouter.log')
    try:
        ar_bal = json.loads((BASE / 'logs' / 'agentrouter_balance.json').read_text(encoding='utf-8'))
    except Exception:
        ar_bal = {}
    ar_rows = []
    for acc in cfg.get('agentrouter', {}).get('accounts', []):
        name = acc.get('account_name') or '未命名'
        hits = [l for l in ar_lines if name in l and ('✅' in l or '❌' in l) and '推送' not in l]
        hit = hits[-1] if hits else ''
        bal = re.search(r'余额\s*\$([\d.]+)', hit)
        ok = ('✅' in hit or '已签到' in hit)
        badge = badge_ok('已签到') if ok else (badge_bad('失败') if hit else badge_warn('无记录'))
        note = mask_text(hit.split(' - ', 2)[-1] if hit else '今日暂无运行记录')
        live_bal = ar_bal.get('quota_usd')
        bal_html = ''
        if live_bal is not None and (ar_bal.get('account_name') in (name, '') or not ar_bal.get('account_name')):
            bal_html = f'${live_bal:.2f}'
            if ar_bal.get('status') == 'ok' and ar_bal.get('updated_at'):
                bal_html += f"<br><small>实时 {ar_bal['updated_at'][5:16]}</small>"
            elif ar_bal.get('status') == 'stale':
                bal_html += '<br><small>会话待刷新</small>'
        else:
            bal_html = esc(f'${bal.group(1)}' if bal else '—')
        t = mod_mtime(BASE / 'logs' / 'agentrouter.log')
        if bal_html.startswith('$'):
            note = re.sub(r'（[^）]*余额[^）]*）', '', note).strip()
        grp = ar_bal.get('group') or ''
        if grp:
            note = note + f"｜分组 {grp}"
        if gh_state:
            if gh_state.get('ok'):
                note = note + f"｜GitHub 会话正常（探活 {gh_state.get('checked_at','')[5:16]}）"
            else:
                note = note + "｜GitHub 会话失效，需续期"
                badge = badge_bad('GitHub 失效')
        ar_rows.append(
            f"<tr><td class='name'>{esc(mask_middle(name) if args.mask else name)}</td>"
            f"<td>{badge}</td><td class='num'>{bal_html}</td>"
            f"<td class='mono'>{fmt(t)}</td><td>{esc(note)}</td></tr>"
        )

    # ---- Trae CN 详情 ----
    trae_lines = mod_lines(BASE / 'logs' / 'trae_checkin.log')
    trae_rows = []
    for acc in cfg.get('trae', {}).get('accounts', []):
        name = acc.get('account_name') or '未命名'
        details = [l for l in trae_lines if '详细结果:' in l]
        hits = [l for l in trae_lines if name in l and ('✅ 成功' in l or '❌ 失败' in l)]
        hit = hits[-1] if hits else ''
        retries = [l for l in trae_lines if name in l and '换随机设备重试' in l]
        retry_n = re.search(r'\((\d+)/(\d+)\)', retries[-1]) if retries else None
        ok = '✅ 成功' in hit
        badge = badge_ok('签到成功') if ok else (badge_bad('失败') if hit else badge_warn('无记录'))
        note = mask_text(hit.split(' - ', 2)[-1].replace('INFO - ', '') if hit else '今日暂无运行记录')
        if retry_n:
            note = f"风控重试 {retry_n.group(1)}/{retry_n.group(2)} 次；" + note
        t = mod_mtime(BASE / 'logs' / 'trae_checkin.log')
        trae_pts = fmt_points(trae_credit_balance(acc))
        trae_rows.append(
            f"<tr><td class='name'>{esc(mask_middle(name) if args.mask else name)}</td>"
            f"<td class='mono'>网页会话</td><td>{badge}</td><td class='num'>{trae_pts}</td>"
            f"<td class='mono'>{fmt(t)}</td><td>{esc(note)}</td></tr>"
        )

    # ---- WPS 详情 ----
    lingxi_lines = mod_lines(BASE / 'logs' / 'wpslingxi.log')
    lingxi_by_name = {}
    for l in lingxi_lines:
        m = re.match(r'\s*[✅❌]\s*(\S+)\s*·\s*(.*)', l)
        if m:
            lingxi_by_name[m.group(1)] = (l, m.group(2))
    wps_lines = mod_lines(BASE / 'logs' / 'wps_checkin.log')
    wps_rows = []
    for acc in cfg.get('wps', {}).get('accounts', []):
        name = acc.get('account_name') or '未命名'
        uid = str(acc.get('user_id') or '—')
        # 取该账号最近一段日志
        idx = max([i for i, l in enumerate(wps_lines) if name in l and '账号：' in l] or [-1])
        block = wps_lines[idx: idx + 60] if idx >= 0 else []
        sign = [l for l in block if '🔐 签到' in l]
        pts = [l for l in block if '💎 积分' in l]
        checkin = [l for l in block if '📅 打卡签到' in l]
        trial = [l for l in block if '🎁 会员试用' in l]
        lottery = [l for l in block if '🎰 天天抽奖' in l]
        sign_ok = bool(sign and '✅' in sign[-1])
        sign_badge = badge_ok('签到成功') if sign_ok else (badge_bad('失败') if sign else badge_warn('无记录'))
        dc_ok = bool(checkin and '✅' in checkin[-1])
        dc_badge = badge_ok('打卡成功') if dc_ok else (badge_bad('失败') if checkin else badge_warn('无记录'))
        pt = re.search(r'(\d+)\s*pt', pts[-1]) if pts else None
        parts = []
        for l in (checkin[-1:] + trial[-1:] + lottery[-1:]):
            parts.append(mask_text(l.split('→', 1)[-1].strip() if '→' in l else l.split('|', 2)[-1].strip()))
        note = '；'.join(parts)[:160] or '今日暂无运行记录'
        t = mod_mtime(BASE / 'logs' / 'wps_checkin.log')
        lx_hit = lingxi_by_name.get(name)
        if lx_hit:
            lx_line, lx_detail = lx_hit
            lx_ok = '✅' in lx_line
            lx_badge = badge_ok('灵犀已签') if lx_ok else badge_bad('灵犀失败')
            cr = re.search(r'credit=(\d+)', lx_detail)
            lx_txt = ('智点 +' + cr.group(1)) if cr else ''
        else:
            lx_badge = badge_warn('灵犀无记录')
            lx_txt = ''
        wps_live = wps_credit_balance(acc)
        wps_pts = fmt_points(wps_live) if wps_live is not None else esc(pt.group(1) + ' pt' if pt else '—')
        wps_rows.append(
            f"<tr><td class='name'>{esc(mask_middle(name) if args.mask else name)}</td>"
            f"<td class='mono'>{esc(mask_middle(uid) if args.mask and uid != '—' else uid)}</td>"
            f"<td>{sign_badge}</td><td>{dc_badge}</td><td>{lx_badge}</td>"
            f"<td class='num'>{wps_pts}</td>"
            f"<td class='mono'>{fmt(t)}</td><td>{esc(note)}{('｜' + esc(lx_txt)) if lx_txt else ''}</td></tr>"
        )

    gh_mobile_pending = gh_mobile.get('status') == 'waiting_confirm' and gh_mobile.get('digits')
    if gh_mobile_pending and not args.mask:
        gh_banner = ("<section class='renew'><h2>🔄 GitHub 会话续期：请在 GitHub Mobile App 输入数字 "
                     + esc(gh_mobile.get('digits')) + "</h2>"
                     "<p>打开 GitHub Mobile App 的登录确认请求，输入上面的两位数字并批准，后台会自动完成续期。"
                     "（发起时间 " + esc(str(gh_mobile.get('ts') or '')) + "）</p></section>")
    elif gh_mobile_pending:
        gh_banner = "<section class='renew'><h2>🔄 GitHub 会话续期待确认</h2><p>请在 190 内网页完成 GitHub Mobile 确认。</p></section>"
    else:
        gh_banner = ""

    if renew_pending:
        if args.mask:
            renew_banner = "<section class=\'renew\'><h2>🔄 待扫码续期</h2><p>有账号需要续期，二维码仅在 190 内网展示。</p></section>"
        else:
            rname = esc(renew.get('account_name') or '未知账号')
            rreason = esc(renew.get('reason') or '登录态需更新')
            renew_banner = (
                "<section class=\'renew\'><h2>🔄 请扫码续期：" + rname + "</h2>"
                "<p>原因：" + rreason + "；请打开 <a href=\"/checkin_qr.png\" target=\"_blank\">登录二维码</a>"
                " 用对应微信扫码，后台会自动完成续期（二维码每 90 秒自动刷新）。</p></section>"
            )
    else:
        renew_banner = ""

    # ---- Cloudflare Workers AI 余量与模型 ----
    cf_models = [
        ("cf-gemma-4-26b", "@cf/google/gemma-4-26b-a4b-it", "免费", "9,091 / 27,273", "256K 上下文，综合均衡"),
        ("cf-qwen3.8-27b", "@cf/qwen/qwen3.8-27b", "免费", "实测约 6.9/次", "中文/推理强，262K 上下文"),
        ("cf-qwen2.5-coder-32b", "@cf/qwen/qwen2.5-coder-32b-instruct", "免费", "—", "代码专用 32B"),
        ("cf-llama-3.3-70b", "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "免费", "26,668 / 204,805", "70B 大模型，耗neurons高"),
        ("cf-llama-4-scout", "@cf/meta/llama-4-scout-17b-16e-instruct", "免费", "—", "多模态 17B MoE"),
        ("cf-glm-4.7-flash", "@cf/zai-org/glm-4.7-flash", "免费", "—", "GLM 快速版"),
        ("cf-gpt-oss-120b", "@cf/openai/gpt-oss-120b", "免费", "—", "开源 120B"),
        ("cf-mistral-small-3.1", "@cf/mistralai/mistral-small-3.1-24b-instruct", "免费", "31,876 / 50,488", "欧洲开源 24B"),
        ("@cf/meta/llama-3.2-1b-instruct", "Llama 3.2 1B", "免费", "2,457 / 18,252", "超轻量，最省额度"),
        ("@cf/meta/llama-3.1-8b-instruct-fp8-fast", "Llama 3.1 8B Fast", "免费", "4,119 / 34,868", "轻量快速"),
        ("@cf/deepseek-ai/deepseek-v4.1-flash-1017", "DeepSeek V4.1 Flash", "需付费档", "27,273 / 109,091", "前沿模型需 Workers Paid"),
        ("anthropic/claude-sonnet-4.5 等", "Claude/GPT/Gemini 系", "需付费档", "按官方价", "272 款目录中含付费模型"),
    ]
    cf_account_file = BASE / 'config' / 'cloudflare_account.txt'
    cf_account_id = cf_account_file.read_text(encoding='utf-8').strip() if cf_account_file.exists() else '未知'
    cf_account_name = "Syg0168@gmail.com's Account（Syg0168@gmail.com）"
    cf_used = float(cf_usage.get('neurons') or 0)
    cf_daily = float(cf_usage.get('daily') or 10000)
    cf_remain = max(0.0, cf_daily - cf_used)
    cf_pct = min(100.0, cf_used / cf_daily * 100) if cf_daily else 0
    cf_rows = "".join(
        f"<tr><td class='mono'>{esc(mid)}</td><td>{esc(desc)}</td>"
        f"<td>{badge_ok('免费') if tier == '免费' else badge_warn(tier)}</td>"
        f"<td class='mono'>{esc(price)}</td><td>{esc(note)}</td></tr>"
        for mid, _, tier, price, note in [(a, b, c, d, e) for (a, b, c, d, e) in cf_models]
        for desc in [next((x[1] for x in cf_models if x[0] == mid), '')]
    )
    cf_section = f"""<section><h2>Cloudflare Workers AI · 额度与模型</h2>
<p style="margin:0 0 10px">免费档每天 <b>10,000 Neurons</b>（UTC 00:00 / 北京时间 08:00 重置，无需签到、无需绑卡）；
用完返回 429 / 4006，等到次日重置即可，<b>不强制充值</b>；若需继续用可升级 Workers Paid（超出部分 $0.011 / 1,000 Neurons）。</p>
<div style="background:#eef2f7;border-radius:8px;padding:10px 14px;margin-bottom:12px">
<b>今日已用 {cf_used:.1f} / {cf_daily:.0f} Neurons</b> ｜ 剩余 <b>{cf_remain:.1f}</b>（{100-cf_pct:.1f}%）｜
调用 {cf_usage.get('calls', 0)} 次 ｜ 更新 {esc(str(cf_usage.get('updated_at') or '—'))}
<div style="height:9px;background:#dbe3ee;border-radius:5px;margin-top:8px">
<div style="height:9px;width:{cf_pct:.1f}%;background:{'#dc2626' if cf_pct>85 else '#0f9d58'};border-radius:5px"></div></div>
<small>归属 Cloudflare 账户：<b>{esc(cf_account_name)}</b> ｜ Account ID：<code class='mono'>{esc(cf_account_id)}</code>（与 qq123.online 所在的 28750834@qq.com 账户独立）。<br>数据来自 Cloudflare GraphQL Analytics（全账户官方统计，含直连与转发）；每 10 分钟刷新，UTC 00:00 重置。</small>
</div>
<table><thead><tr><th>模型 ID / 客户端名</th><th>说明</th><th>档位</th><th>Neurons/百万 token（输入/输出）</th><th>备注</th></tr></thead>
<tbody>{cf_rows}</tbody></table>
<p style="margin:10px 0 0"><small>客户端（WorkBuddy / WorkBuddy Code）已配置 8 个 <code>cf-</code> 前缀模型，走本地 127.0.0.1:18766 转发；完整目录共 272 款（104 款文本生成），前沿模型需 Workers Paid 或 AI Gateway 预付费。</small></p>
</section>
"""

    detail_sections = f"""<section><h2>Agent Router 账号</h2>
<table><thead><tr><th>账号</th><th>今日状态</th><th>余额</th><th>最近运行</th><th>说明</th></tr></thead>
<tbody>{''.join(ar_rows) or '<tr><td colspan="5">暂无账号</td></tr>'}</tbody></table></section>
<section><h2>Trae CN 账号</h2>
<table><thead><tr><th>账号</th><th>模式</th><th>今日状态</th><th>当前积分</th><th>最近运行</th><th>说明</th></tr></thead>
<tbody>{''.join(trae_rows) or '<tr><td colspan="6">暂无账号</td></tr>'}</tbody></table></section>
<section><h2>WPS 账号</h2>
<table><thead><tr><th>账号</th><th>UID</th><th>任务中心</th><th>天天领福利</th><th>灵犀</th><th>当前积分</th><th>最近运行</th><th>说明</th></tr></thead>
<tbody>{''.join(wps_rows) or '<tr><td colspan="8">暂无账号</td></tr>'}</tbody></table></section>
"""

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
.renew{{background:#fff8e6;border-color:#f5c76b}}
.renew h2{{color:#b45309}}
.renew a{{color:#b45309;font-weight:600}}
footer{{color:var(--muted);font-size:12px;margin-top:16px}}
</style></head><body><div class="wrap">
<h1>190 自动签到状态</h1>
<div class="sub">WorkBuddy 三账号 · 最后刷新 {fmt(now)} (UTC+8)</div>
<div class="cards">
  <div class="card"><div class="k">账号总数</div><div class="v">{len(accounts)}</div></div>
  <div class="card"><div class="k">今日已签</div><div class="v">{checked} <small>/ {len(accounts)}</small></div></div>
  <div class="card{' danger' if earliest_days <= 3 else ''}"><div class="k">最早 access 到期</div><div class="v" style="font-size:19px">{earliest_str} <small>(剩 {earliest_days:.1f} 天)</small></div></div>
</div>
{renew_banner}
{gh_banner}
{cf_section}
<section><h2>WorkBuddy 账号</h2>
<table><thead><tr><th>账号</th><th>域</th><th>今日状态</th><th>连签天数</th><th>每日积分</th><th>当前积分</th><th>access 到期</th><th>refresh 到期</th><th>说明</th></tr></thead>
<tbody>{''.join(rows) or '<tr><td colspan="9">暂无账号</td></tr>'}</tbody></table></section>
{detail_sections}
<section><h2>其他签到任务（最近运行）</h2>
<table><thead><tr><th>任务</th><th>最近运行</th><th>距今</th><th>结果摘要</th></tr></thead>
<tbody>{''.join(hb_rows)}</tbody></table></section>
<footer>每 10 分钟自动巡检一次：检查 3 个 WorkBuddy 账号登录态并滑动续期，同时刷新本页与 GitHub Pages。<br>令牌守卫：每天 20:30 探活各账号并在 access 到期前 3 天推企业微信预警。<br>
仅展示运行状态，不含任何令牌或凭据；每次签到与令牌守卫执行后自动刷新。</footer>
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
