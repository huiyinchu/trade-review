# -*- coding: utf-8 -*-
"""A股短线交割单复盘评审 — 一行代码完成 上传文件 → 逐笔评审 → 汇总。

用法(库):
    from trade_review import analyze_file
    result = analyze_file('交割单.xlsx')
    result['agg'], result['rounds'], result['range']

用法(命令行):
    python cli.py 交割单.csv --out 报告.html

用法(Web):
    python app.py   → http://127.0.0.1:5010
"""
from .parser import parse_fills
from .pairing import pair_rounds
from .context import MarketContext
from .engine import review_all, aggregate, build_curve
from .chart import curve_svg, round_chart_svg
from .export import to_payload

__version__ = '0.2.0'


def analyze_file(path, d1=None, d2=None):
    fills, source = parse_fills(path)
    if not fills:
        return None
    rounds, opens = pair_rounds(fills)
    dates = sorted({f['date'] for f in fills})
    d1 = d1 or dates[0]
    d2 = d2 or dates[-1]
    ctx = MarketContext()
    items = review_all(rounds, opens, ctx)
    agg = aggregate(items)
    curve = build_curve(items)
    for it in items:
        try:
            it['chart_svg'] = round_chart_svg(it['round'], it['meta'], ctx)
        except Exception:
            it['chart_svg'] = ''
    payload = to_payload({'range': None, 'agg': agg, 'rounds': items})
    days = sorted({f['date'] for f in fills})
    range_str = '%s-%s-%s ~ %s-%s-%s · 成交%d笔 · 平仓%d回合 · 未平仓%d' % (
        days[0][:4], days[0][4:6], days[0][6:],
        days[-1][:4], days[-1][4:6], days[-1][6:],
        len(fills), len(rounds), len(opens))
    payload['range'] = range_str
    import json as _json
    return {'rounds': items, 'agg': agg, 'range': range_str, 'source': source,
            'curve': curve, 'curve_svg': curve_svg(curve),
            'export_json': _json.dumps(payload, ensure_ascii=False),
            'coverage': {'zt_days_ok': ctx.ok_zt, 'zt_days_fail': sorted(set(ctx.fail_days))}}
