#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""接收本机 Cloudflare 转发的每次调用 Neurons，累计当日用量并写 logs/cloudflare_usage.json。"""
import datetime, json, os
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

OUT = '/root/workbuddy_checkin/logs/cloudflare_usage.json'
DAILY = 10000


def today_utc():
    return datetime.datetime.utcnow().strftime('%Y-%m-%d')


def load():
    try:
        d = json.load(open(OUT, encoding='utf-8'))
        if d.get('date') == today_utc():
            return d
    except Exception:
        pass
    return {'date': today_utc(), 'neurons': 0.0, 'calls': 0, 'by_model': {}, 'updated_at': ''}


class H(BaseHTTPRequestHandler):
    def do_POST(self):
        try:
            n = int(self.headers.get('Content-Length') or '0')
            body = json.loads(self.rfile.read(n).decode('utf-8'))
            neurons = float(body.get('neurons') or 0.0)
            model = str(body.get('model') or '')
            d = load()
            # 官方 GraphQL 数据优先：此时只记 relay 旁路计数，不覆盖官方统计
            if d.get('source') == 'cloudflare_graphql':
                d['relay_neurons'] = round(float(d.get('relay_neurons') or 0) + neurons, 4)
                d['relay_calls'] = int(d.get('relay_calls') or 0) + 1
            else:
                d['neurons'] = round(d['neurons'] + neurons, 4)
                d['calls'] = int(d.get('calls') or 0) + 1
                by = d.setdefault('by_model', {})
                by[model] = round(float(by.get(model) or 0) + neurons, 4)
                d['updated_at'] = datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S')
                d['daily'] = DAILY
                d['remaining'] = round(max(0.0, DAILY - d['neurons']), 4)
            with open(OUT, 'w', encoding='utf-8') as f:
                json.dump(d, f, ensure_ascii=False, indent=2)
            os.chmod(OUT, 0o600)
            self.send_response(200)
            self.send_header('Content-Type', 'application/json')
            self.end_headers()
            self.wfile.write(json.dumps({'ok': True, 'remaining': d['remaining']}).encode())
        except Exception as e:
            self.send_response(400)
            self.end_headers()
            self.wfile.write(json.dumps({'error': str(e)}).encode())

    def log_message(self, *a):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', 18767), H).serve_forever()
