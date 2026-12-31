# -*- coding: utf-8 -*-
"""导出: 评审结果 → 交易日志 markdown(网页端按钮与命令行共用同一载荷)。"""


def to_payload(result):
    """→ 可JSON序列化的精简载荷(嵌入报告页, 供浏览器导出; 不含原始交割单行)。"""
    rounds = []
    for it in result['rounds']:
        r, m = it['round'], it['meta']
        rounds.append({
            'name': r.get('name'), 'code': r.get('code'),
            'type': it['type'], 'mode': m.get('mode'),
            'buy_date': r.get('buy_date'), 'buy_price': r.get('buy_price'),
            'buy_time': r.get('buy_time'),
            'sell_date': r.get('sell_date'), 'sell_price': r.get('sell_price'),
            'pnl_pct': m.get('pnl_pct'), 'env3': m.get('env3'), 'zt_n': m.get('zt_n'),
            'boards': m.get('boards'), 'pos': m.get('pos'),
            'hold': m.get('hold'), 'excess': m.get('excess'),
            'verdicts': [[lv, txt, rule] for lv, txt, rule in it['verdicts']],
            'advice': it['advice'],
        })
    return {'range': result.get('range'),
            'total': result.get('agg', {}).get('total'),
            'by_mode': result.get('agg', {}).get('by_mode'),
            'by_env': result.get('agg', {}).get('by_env'),
            'flags': result.get('agg', {}).get('flags'),
            'rounds': rounds}


def to_markdown(payload):
    md = ['# 交易复盘评审 · %s' % (payload.get('range') or ''), '']
    t = payload.get('total')
    if t:
        md += ['| 回合 | 胜率 | 均值 | 中位 | 最好 | 最差 |',
               '|---|---|---|---|---|---|',
               '| %d | %.0f%% | %+.2f%% | %+.2f%% | %+.1f%% | %+.1f%% |' % (
                   t['n'], t['rate'], t['avg'], t['mid'], t['best'], t['worst']), '']
    for r in payload.get('rounds') or []:
        head = '%s(%s) %s · %s' % (r.get('name') or '?', r.get('code'),
                                   r.get('mode') or '?',
                                   r.get('buy_date') or '?')
        if r.get('type') == 'open':
            head += ' → 未平仓'
        else:
            head += ' → %s' % (r.get('sell_date') or '?')
            if r.get('pnl_pct') is not None:
                head += ' **%+.2f%%**' % r['pnl_pct']
        md.append('## ' + head)
        env = ' · '.join(str(x) for x in (r.get('env3'), ('涨停%s只' % r['zt_n']) if r.get('zt_n') else None) if x)
        if env:
            md.append('- 环境: ' + env)
        if r.get('boards'):
            md.append('- 板位: %s%s' % (r['boards'], (' · ' + r['pos']) if r.get('pos') else ''))
        for lv, txt, rule in r.get('verdicts') or []:
            md.append('- %s %s%s' % (lv, txt, ('[%s]' % rule) if rule else ''))
        if r.get('advice'):
            md.append('> ' + r['advice'])
        md.append('')
    md.append('---')
    md.append('评审为统计倾向性参考, 不构成投资建议 · trade-review')
    return '\n'.join(md)
