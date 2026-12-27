#!/root/anaconda3/bin/python
# -*- coding: utf-8 -*-
"""v2rayN 交易日限时限：仅交易日 09:00 停、15:30 启；周末/法定节假日全天开启。"""
import argparse, os, subprocess, sys
from datetime import date

ROOT = '/root/sto_trans_2026'
sys.path.insert(0, ROOT)
SVC = 'v2rayn-xray'


def is_trade_day():
    try:
        from datahub.calendar import TradeCalendar
        from datahub.db import DBPool
        from core.config import load_config
        full = load_config(os.path.join(ROOT, 'config'))
        cal = TradeCalendar(DBPool(full).get('market'))
        return bool(cal.is_trade_day_safe(date.today()))
    except Exception as e:
        print('calendar check failed, fallback to weekday:', e)
        return date.today().weekday() < 5


def svc_active():
    return subprocess.run(['systemctl','is-active',SVC], capture_output=True, text=True).stdout.strip() == 'active'


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--action', choices=['stop','start'], required=True)
    args = ap.parse_args()
    td = is_trade_day()
    print('today=%s trade_day=%s action=%s' % (date.today(), td, args.action))
    if args.action == 'stop':
        if td:
            subprocess.run(['systemctl','stop',SVC], check=False)
            print('trading day -> stopped')
        else:
            if not svc_active():
                subprocess.run(['systemctl','start',SVC], check=False)
                print('non-trading day -> started (keep all day)')
            else:
                print('non-trading day -> keep running')
    else:
        subprocess.run(['systemctl','start',SVC], check=False)
        print('start -> active=%s' % svc_active())


if __name__ == '__main__':
    main()