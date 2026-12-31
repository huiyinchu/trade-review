# -*- coding: utf-8 -*-
"""命令行: python cli.py 交割单.csv --out 报告.html"""
import argparse
import datetime
import os
import sys

from jinja2 import Environment, FileSystemLoader
from trade_review import analyze_file

HERE = os.path.dirname(os.path.abspath(__file__))


def main():
    ap = argparse.ArgumentParser(description='A股短线交割单复盘评审')
    ap.add_argument('file', help='同花顺/东方财富/通达信 交割单 csv/xlsx')
    ap.add_argument('--out', default='交易复盘评审.html')
    a = ap.parse_args()
    result = analyze_file(a.file)
    if not result:
        sys.exit('%s: 未解析出成交记录' % a.file)
    env = Environment(loader=FileSystemLoader(os.path.join(HERE, 'templates')))
    tpl = env.get_template('report.html')
    html = tpl.render(r=result, now=datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))
    open(a.out, 'w', encoding='utf-8').write(html)
    agg = result['agg'].get('total') or {}
    print('%s → %d回合 %d未平仓 | 胜率%.0f%% 均值%+.2f%%' % (
        result['range'], agg.get('n', 0), len([i for i in result['rounds'] if i['type'] == 'open']),
        agg.get('rate', 0), agg.get('avg', 0)))
    print('报告:', os.path.abspath(a.out))


if __name__ == '__main__':
    main()
