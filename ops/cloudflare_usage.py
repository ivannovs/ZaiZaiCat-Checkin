#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""通过 Cloudflare GraphQL Analytics 读取今日 Workers AI 官方 Neurons 用量。

写入 logs/cloudflare_usage.json（与转发上报同一结构），供 checkin.html 展示余量。
官方统计覆盖所有调用（含直连），优先于本地转发上报；失败时保留已有文件。
"""
import datetime
import json
import os
import sys
from pathlib import Path

import requests

BASE = Path('/root/workbuddy_checkin')
TOKEN_FILE = BASE / 'config' / 'cloudflare_token.txt'
ACCOUNT_FILE = BASE / 'config' / 'cloudflare_account.txt'
OUT = BASE / 'logs' / 'cloudflare_usage.json'
DAILY = 10000
QUERY = """query { viewer { accounts(filter:{accountTag:"%s"}) {
 aiInferenceAdaptiveGroups(limit:100, filter:{datetime_geq:"%s"}) {
 count sum { totalNeurons } dimensions { modelId } } } } }"""


def main():
    if not TOKEN_FILE.exists() or not ACCOUNT_FILE.exists():
        print('missing cloudflare credentials')
        return 1
    tok = TOKEN_FILE.read_text(encoding='utf-8').strip()
    acc = ACCOUNT_FILE.read_text(encoding='utf-8').strip()
    since = datetime.datetime.utcnow().strftime('%Y-%m-%dT00:00:00Z')
    try:
        r = requests.post('https://api.cloudflare.com/client/v4/graphql',
                          headers={'Authorization': 'Bearer ' + tok, 'Content-Type': 'application/json'},
                          json={'query': QUERY % (acc, since)}, timeout=30)
        j = r.json()
        if j.get('errors'):
            print('graphql error:', str(j['errors'])[:200])
            return 1
        groups = (((j.get('data') or {}).get('viewer') or {}).get('accounts') or [{}])[0].get('aiInferenceAdaptiveGroups') or []
    except Exception as exc:
        print('query failed:', exc)
        return 1

    total = 0.0
    calls = 0
    by_model = {}
    for g in groups:
        n = float(((g.get('sum') or {}).get('totalNeurons')) or 0)
        c = int(g.get('count') or 0)
        m = ((g.get('dimensions') or {}).get('modelId')) or 'unknown'
        total += n
        calls += c
        by_model[m] = round(float(by_model.get(m, 0)) + n, 4)

    data = {
        'date': datetime.datetime.utcnow().strftime('%Y-%m-%d'),
        'source': 'cloudflare_graphql',
        'neurons': round(total, 4),
        'calls': calls,
        'by_model': by_model,
        'daily': DAILY,
        'remaining': round(max(0.0, DAILY - total), 4),
        'updated_at': datetime.datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
    }
    OUT.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding='utf-8')
    os.chmod(OUT, 0o600)
    print('Cloudflare official usage: %.2f / %d Neurons, %d calls, remaining %.2f' % (total, DAILY, calls, data['remaining']))
    return 0


if __name__ == '__main__':
    sys.exit(main())
