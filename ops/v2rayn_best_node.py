#!/root/anaconda3/bin/python
# -*- coding: utf-8 -*-
"""夜间刷新 cfnew 订阅、测速并切换访问 GitHub 最快的节点（盘中不执行）"""
import base64, json, os, shutil, sqlite3, subprocess, time
from datetime import datetime
from urllib.parse import urlparse, parse_qs, unquote

LOG = '/root/workbuddy_checkin/logs/v2rayn_best_node.log'
CFG = '/opt/v2rayN/binConfigs/config.json'
DB = '/opt/v2rayN/guiConfigs/guiNDB.db'
XRAY = '/opt/v2rayN/bin/xray/xray'

def log(msg):
    line = '[%s] %s' % (datetime.now().strftime('%Y-%m-%d %H:%M:%S'), msg)
    print(line, flush=True)
    with open(LOG, 'a', encoding='utf-8') as f:
        f.write(line + '\n')

def build_outbound(link):
    u = urlparse(link); q = parse_qs(u.query)
    g = lambda k, d='': (q.get(k) or [d])[0]
    addr, port = u.hostname, int(u.port or 443)
    proto, security, net, sni = u.scheme, g('security','tls'), g('type','tcp'), g('sni', addr)
    stream = {'network': net, 'security': security}
    if security == 'tls':
        ts = {'serverName': sni}
        if g('fp'): ts['fingerprint'] = g('fp')
        alpn = [x for x in g('alpn','').split(',') if x]
        if alpn: ts['alpn'] = alpn
        stream['tlsSettings'] = ts
    elif security == 'reality':
        stream['realitySettings'] = {'serverName': sni, 'publicKey': g('pbk'), 'shortId': g('sid'), 'fingerprint': g('fp','chrome')}
    if net == 'ws':
        host = g('host', sni)
        stream['wsSettings'] = {'path': g('path','/'), 'host': host, 'headers': {'Host': host}}
    elif net == 'xhttp':
        stream['xhttpSettings'] = {'path': g('path','/'), 'host': g('host', sni), 'mode': g('mode','stream-one')}
    elif net == 'grpc':
        stream['grpcSettings'] = {'serviceName': g('serviceName','')}
    elif net == 'h2':
        stream['httpSettings'] = {'path': g('path','/'), 'host': [g('host', sni)]}
    if proto == 'vless':
        out = {'tag':'proxy','protocol':'vless','settings':{'vnext':[{'address':addr,'port':port,'users':[{'id':unquote(u.username),'encryption':g('encryption','none'),'flow':g('flow','')}]}]},'streamSettings':stream}
    else:
        out = {'tag':'proxy','protocol':'trojan','settings':{'servers':[{'address':addr,'port':port,'password':unquote(u.username),'flow':g('flow','')}]},'streamSettings':stream}
    return out, unquote(u.fragment or ('%s:%d'%(addr,port)))

def main():
    now = datetime.now()
    if 9 <= now.hour < 16:
        log('盘中时间窗口，跳过（不动 v2rayn）')
        return
    c = sqlite3.connect('file:%s?mode=ro' % DB, uri=True)
    url = c.execute('select Url from SubItem where Enabled=1').fetchone()[0]
    c.close()
    s = subprocess.run(['curl','-sS','-m','15',url], capture_output=True, text=True).stdout.strip()
    if not s:
        log('订阅拉取失败')
        return
    dec = base64.b64decode(s + '='*(-len(s)%4)).decode('utf-8', errors='replace')
    links = [l.strip() for l in dec.splitlines() if l.strip().startswith(('vless://','trojan://'))]
    log('订阅节点数=%d' % len(links))
    best = None
    ok_cnt = 0
    for i, link in enumerate(links):
        try:
            out, name = build_outbound(link)
        except Exception:
            continue
        port = 11100 + i
        tcf = '/tmp/xray_bench_%d.json' % port
        with open(tcf, 'w') as f:
            json.dump({'log':{'loglevel':'error'},
                       'inbounds':[{'port':port,'listen':'127.0.0.1','protocol':'socks','settings':{'udp':False}}],
                       'outbounds':[out,{'tag':'direct','protocol':'freedom'}]}, f)
        p = subprocess.Popen([XRAY,'run','-c',tcf], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.3)
            t0 = time.time()
            r = subprocess.run(['curl','-sS','-m','6','-x','socks5h://127.0.0.1:%d'%port,
                                '-o','/dev/null','-w','%{http_code}',
                                'https://github.com/login/oauth/authorize'], capture_output=True, text=True)
            dt = round(time.time()-t0, 2)
            code = r.stdout.strip() or 'ERR'
            if code.startswith('2') or code.startswith('3'):
                ok_cnt += 1
                if best is None or dt < best[0]:
                    best = (dt, name, out, i)
        finally:
            p.terminate()
            try: p.wait(timeout=2)
            except Exception: p.kill()
            try: os.unlink(tcf)
            except Exception: pass
    log('可用节点=%d，最快=%s (#%d) %.2fs' % (ok_cnt, best[1], best[3], best[0]) if best else '无可用节点')
    if not best:
        return
    shutil.copy2(CFG, CFG + '.bak')
    d = json.load(open(CFG, encoding='utf-8'))
    outs = d.get('outbounds', [])
    for idx, o in enumerate(outs):
        if o.get('tag') == 'proxy':
            outs[idx] = best[2]
            break
    with open(CFG, 'w', encoding='utf-8') as f:
        json.dump(d, f, ensure_ascii=False, indent=2)
    os.chmod(CFG, 0o600)
    subprocess.run(['chown','shuyg:shuyg',CFG], check=False)
    svc = subprocess.run(['systemctl','is-active','v2rayn-xray'], capture_output=True, text=True).stdout.strip()
    if svc == 'active':
        subprocess.run(['systemctl','restart','v2rayn-xray'], check=False)
        time.sleep(1)
        r = subprocess.run(['curl','-sS','-m','10','-x','socks5h://127.0.0.1:10808',
                            '-o','/dev/null','-w','%{http_code} %{time_total}',
                            'https://github.com/login/oauth/authorize'], capture_output=True, text=True)
        log('切换并重启完成，10808 验证=%s' % r.stdout.strip())
    else:
        log('已写入配置，服务当前未运行（盘中/手动停止），未启动')

if __name__ == '__main__':
    main()