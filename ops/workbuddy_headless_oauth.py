#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""在 190 侧用独立 Chrome 指纹完成 WorkBuddy OAuth 登录，令牌直接落 190。

与本机 Windows 桌面端使用不同的浏览器指纹（login-device-nonce），
因此本机日常登录对公账号不会撤销这里签发的会话。

用法: python ops/workbuddy_headless_oauth.py --account 0 [--timeout 600]
"""
import argparse, base64, datetime, json, os, shutil, subprocess, sys, time
from pathlib import Path
import requests
import asyncio
from pyppeteer import connect

BASE = Path('/root/workbuddy_checkin')
TOKEN_FILE = BASE / 'config' / 'token.json'
CHROME_PROFILE = BASE / 'chrome_profile'
QR_PNG = Path('/usr/share/nginx/html/checkin_qr.png')
RENEW_STATE = BASE / 'logs' / 'renew_state.json'
QR_URL = 'https://home.qq123.online:10443/checkin_qr.png'
API = 'https://www.codebuddy.cn'
UA = ('Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 '
      '(KHTML, like Gecko) Chrome/106.0.0.0 Safari/537.36')


def write_state(status, **extra):
    RENEW_STATE.parent.mkdir(parents=True, exist_ok=True)
    data = {'status': status, 'qr_url': QR_URL,
            'ts': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')}
    data.update(extra)
    RENEW_STATE.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')


def claims(t):
    s = t.split('.')[1]; s += '=' * (-len(s) % 4)
    return json.loads(base64.urlsafe_b64decode(s))


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--account', type=int, required=True)
    ap.add_argument('--timeout', type=int, default=600)
    args = ap.parse_args()

    cfg = json.loads(TOKEN_FILE.read_text(encoding='utf-8'))
    acc = cfg['workbuddy']['accounts'][args.account]
    expected_uid = acc.get('uid', '')
    name = acc.get('account_name', f'acct{args.account}')

    h = {'X-No-Authorization':'true','X-No-User-Id':'true',
         'X-No-Enterprise-Id':'true','X-No-Department-Info':'true',
         'User-Agent':UA,'Content-Type':'application/json'}
    def new_state():
        r = requests.post(f'{API}/v2/plugin/auth/state?platform=ide', headers=h, json={}, timeout=30).json()
        if r.get('code') != 0:
            raise SystemExit(f'auth/state 失败: {r}')
        st = r['data']['state']
        u = r['data'].get('authUrl') or f'{API}/login?platform=ide&state={st}'
        return st, u
    state, url = new_state()
    print(f'[{args.account}] {name} state={state}', flush=True)
    write_state('waiting_scan', account=args.account, account_name=name)

    CHROME_PROFILE.mkdir(parents=True, exist_ok=True)
    subprocess.run(["pkill", "-f", "remote-debugging-port=9223"], capture_output=True)
    time.sleep(1)
    if CHROME_PROFILE.exists():
        shutil.rmtree(CHROME_PROFILE, ignore_errors=True)
    chrome = subprocess.Popen([
        '/usr/bin/google-chrome', '--headless', '--no-sandbox', '--disable-dev-shm-usage',
        '--disable-gpu', '--window-size=1000,900', '--remote-debugging-port=9223',
        f'--user-data-dir={CHROME_PROFILE}', f'--user-agent={UA}', 'about:blank'
    ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    drv = None
    try:
        for _ in range(30):
            try:
                drv = asyncio.get_event_loop().run_until_complete(connect({'browserURL': 'http://127.0.0.1:9223'}))
                break
            except Exception:
                time.sleep(0.5)
        if drv is None:
            raise SystemExit('Chrome CDP 连接失败')
        loop = asyncio.get_event_loop()
        pages = loop.run_until_complete(drv.pages())
        page = next((p for p in pages if p.url == 'about:blank'), None) or loop.run_until_complete(drv.newPage())
        asyncio.get_event_loop().run_until_complete(page.setViewport({'width': 1000, 'height': 900}))
        asyncio.get_event_loop().run_until_complete(page.goto(url, {'waitUntil': 'domcontentloaded', 'timeout': 30000}))
        for _ in range(20):
            body0 = asyncio.get_event_loop().run_until_complete(page.evaluate('document.body.innerText')) or ''
            if '微信扫码登录' in body0 or '选择登录账号' in body0:
                break
            time.sleep(1)
        time.sleep(1)
        asyncio.get_event_loop().run_until_complete(page.screenshot({'path': str(QR_PNG)}))
        os.chmod(QR_PNG, 0o644)
        title = asyncio.get_event_loop().run_until_complete(page.title())
        print('QR saved:', QR_PNG, 'title=', title, flush=True)
        print('请用【%s】微信扫码：%s' % (name, QR_URL), flush=True)

        deadline = time.time() + args.timeout
        last_refresh = time.time()
        selected = False
        js_select = """(target) => {
            const walk = (root, depth) => {
                if (depth > 12) return null;
                for (const e of root.querySelectorAll('*')) {
                    const cls = (e.className || '').toString();
                    const txt = (e.textContent || '').trim();
                    if (cls.includes('oneid-list-selector-item__name') && txt === target) {
                        const item = e.closest('.oneid-list-selector-item') || e.parentElement;
                        item.click();
                        return 'oneid:' + target;
                    }
                    if (e.shadowRoot) {
                        const r = walk(e.shadowRoot, depth + 1);
                        if (r) return r;
                    }
                }
                return null;
            };
            const r = walk(document, 0);
            if (r) return r;
            const other = (() => {
              const w = (root, d) => {
                if (d > 12) return null;
                for (const e of root.querySelectorAll('*')) {
                  if ((e.textContent||'').trim() === '登录其它账号') { e.click(); return 'switch-account'; }
                  if (e.shadowRoot) { const x = w(e.shadowRoot, d+1); if (x) return x; }
                }
                return null;
              };
              return w(document, 0);
            })();
            return other || '';
        }"""
        while time.time() < deadline:
            try:
                body = loop.run_until_complete(page.evaluate('document.body.innerText')) or ''
                if not selected and '微信扫码登录' not in body and len(body.strip()) > 4:
                    target = name if name in body else ''
                    clicked = loop.run_until_complete(page.evaluate(js_select, target))
                    if not clicked:
                        loop.run_until_complete(page.screenshot({'path': str(QR_PNG)}))
                    if clicked:
                        selected = True
                        write_state('selected', account=args.account, account_name=name)
                        print('auto-selected:', clicked, 'body=', body[:260].replace('\n', ' '), flush=True)
                        loop.run_until_complete(page.screenshot({'path': str(QR_PNG)}))
                        os.chmod(QR_PNG, 0o644)
                        time.sleep(2)
            except Exception as e:
                print('page inspect err', e, flush=True)
            # 仅在二维码页刷新，避免覆盖扫码后的账号选择页
            if not selected and '微信扫码登录' in body and time.time() - last_refresh > 90:
                state, url = new_state()
                loop.run_until_complete(page.goto(url, {'waitUntil': 'domcontentloaded', 'timeout': 30000}))
                for _ in range(15):
                    b2 = loop.run_until_complete(page.evaluate('document.body.innerText')) or ''
                    if '微信扫码登录' in b2:
                        break
                    time.sleep(1)
                time.sleep(1)
                loop.run_until_complete(page.screenshot({'path': str(QR_PNG)}))
                os.chmod(QR_PNG, 0o644)
                last_refresh = time.time()
                print('QR refreshed, state=', state, flush=True)
            try:
                t = requests.get(f'{API}/v2/plugin/auth/token?state={state}', headers=h, timeout=20).json()
                if t.get('code') in (0, 200) and t.get('data', {}).get('accessToken'):
                    data = t['data']
                    access, refresh = data['accessToken'], data.get('refreshToken') or ''
                    c = claims(access)
                    uid = c.get('sub') or ''
                    if expected_uid and uid != expected_uid:
                        raise SystemExit(f'uid 不匹配: 期望 {expected_uid}, 实际 {uid}')
                    acc.update({'access_token': access, 'refresh_token': refresh,
                                'uid': uid or expected_uid,
                                'domain': data.get('domain') or 'www.codebuddy.cn'})
                    TOKEN_FILE.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding='utf-8')
                    os.chmod(TOKEN_FILE, 0o600)
                    write_state('done', account=args.account, account_name=name)
                    print(f'✅ [{args.account}] {name} 已更新 | device_id={c.get("device_id")} | sid={c.get("sid")} | iss={c.get("iss")}', flush=True)
                    return
            except SystemExit:
                raise
            except Exception as e:
                print('poll err', e, flush=True)
            time.sleep(3)
        write_state('timeout', account=args.account, account_name=name)
        print('等待扫码超时', flush=True)
    finally:
        if drv:
            try: asyncio.get_event_loop().run_until_complete(drv.close())
            except Exception: pass
        chrome.terminate()
        try: chrome.wait(timeout=5)
        except Exception: chrome.kill()

if __name__ == '__main__':
    main()
