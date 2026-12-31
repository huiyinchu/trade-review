# -*- coding: utf-8 -*-
"""评审规则与引擎: 每个交易回合 → 入场/出场规则判定 + 汇总统计。

规则分级: ✓ 正面确认 | ✗ 台账级回避(负期望形态) | ⚠ 风险提示 | · 中性信息
全部阈值见 config.py, 可按个人口径调整。规则为统计倾向性参考, 不构成投资建议。
"""
import datetime

from . import config
from .context import MarketContext, limit_price


def classify_mode(code, price, bar):
    """策略类型: 打板/高开追/低吸/半路/未知。"""
    if not bar or not bar.get('pre_close'):
        return '未知'
    pc = bar['pre_close']
    lim = limit_price(pc, code)
    prem = (price / pc - 1) * 100
    if price >= lim - 0.005:
        return '打板'
    if prem >= config.AVOID_OPEN_PREM:
        return '高开追'
    if price <= pc * 0.995:
        return '低吸'
    return '半路'


def review_round(r, ctx: MarketContext, open_mode=False):
    """→ (verdicts, meta)。verdicts: [(level, text, rule)]"""
    v = []
    code, bd = r['code'], r['buy_date']
    sd = r.get('sell_date')
    day = ctx.day_ctx(bd)
    bar = ctx.stock_day(code, bd, bd, sd or bd)
    meta = {'mode': '未知', 'env': '', 'theme': '', 'boards': '',
            'env3': day.get('env3') or '', 'zt_n': day.get('zt_n'),
            'degraded': day.get('degraded')}
    pool = day.get('pool') or {}
    in_pool = pool.get(code)
    if in_pool:
        meta['boards'] = f"{in_pool['boards']}板" if in_pool['boards'] >= 2 else '首板'
        meta['seal_time'] = in_pool.get('seal_time') or ''
        if day.get('ind_rank'):
            rk = day['ind_rank'].get(in_pool.get('industry'))
            if rk:
                meta['theme'] = f"{in_pool['industry']}(当日行业涨停排名第{rk[0]}·{rk[1]}只)"
    if bar and bar.get('pre_close'):
        meta['buy_prem'] = round((r['buy_price'] / bar['pre_close'] - 1) * 100, 1)
    meta['mode'] = classify_mode(code, r['buy_price'], bar)

    # ---- 入场规则 ----
    bt = str(r.get('buy_time') or '')
    if bt and bt <= config.AUCTION_END:
        v.append(('·', '9:25 集合竞价成交: 出手价=开盘价, 隔夜风险在竞价定型一刻已锁定', '竞价单'))
    if meta['mode'] == '打板':
        t20 = code[:3] in ('300', '301', '688', '689')
        if t20:
            v.append(('⚠', '20cm排板单: 经验口径仅当日涨停≥%d只的高潮日为正, 其余为负' % config.ENV_EXTREME, '20cm排板'))
            if day.get('zt_n') and day['zt_n'] < config.ENV_EXTREME:
                v.append(('✗', '当日涨停%d只(<%d), 非高潮日20cm排板为负期望' % (day['zt_n'], config.ENV_EXTREME), '20cm排板'))
        else:
            v.append(('⚠', '10cm打板: 期望≈封住率×次日溢价, 属高风险动作, 需同线确认(龙头先封/题材共振)', '打板'))
    prem = meta.get('buy_prem')
    if prem is not None and prem >= config.AVOID_OPEN_PREM:
        v.append(('✗', '高开≥%g%%追入(+%.1f%%): 长期统计负期望, 同类回避' % (config.AVOID_OPEN_PREM, prem), '高开追'))
    if prem is not None and prem <= config.DEEP_WATER:
        v.append(('⚠', '深水买入(+%.1f%%): 未确认进场, 长期胜率偏低' % prem, '深水低吸'))
    if meta.get('seal_time') and meta['seal_time'] >= config.LATE_SEAL_TIME:
        v.append(('⚠', '当日板首次封板%s(尾盘板): 尾盘板次日普遍回落, 早板才保真' % meta['seal_time'], '尾盘板'))
    if day.get('zt_n') is not None:
        if day['zt_n'] <= 53:
            v.append(('⚠', '冰点日(%d只涨停)追买: 冷日追击/接力为长期最差档' % day['zt_n'], '冰点日'))
        do, dont = config.ENV_ADVICE.get(day.get('env3'), ('', ''))
        if do:
            v.append(('·', '当日环境%s(%d只涨停): %s | %s' % (day.get('env3'), day['zt_n'], do, dont), '环境档'))
    if code[:3] in ('300', '301', '688', '689') and meta.get('boards') == '首板':
        v.append(('·', '20cm首板: 经验上次日利润集中在盘中冲高, 冲高即卖优于拿收盘', '20cm首板'))
    if bar and bar.get('close') and r['buy_price'] and bar['close'] < r['buy_price']:
        v.append(('⚠', '买入当日收盘低于买价: 当日即浮亏, 属未确认进场', '当日浮亏'))

    # ---- 出场规则 ----
    if not open_mode and sd:
        bar_s = ctx.stock_day(code, sd, bd, sd)
        hold = len(ctx.trading_days(bd, sd)) - 1
        meta['hold'] = hold
        if bar_s and bar_s.get('pre_close'):
            lim_s = limit_price(bar_s['pre_close'], code)
            hi, lo, sp = bar_s.get('high'), bar_s.get('low'), r['sell_price']
            if hi and bar_s.get('close') and bar_s['close'] >= lim_s - 0.005 and sp < lim_s - 0.005:
                v.append(('⚠', '卖飞: 卖出当日封死涨停而未卖在板上', '卖飞'))
            if hi and sp >= hi * 0.98:
                v.append(('✓', '卖在当日最高2%以内, 落袋纪律好', '高位落袋'))
            if lo and sp <= lo * 1.02:
                v.append(('⚠', '卖在当日最低2%以内(割在地板)', '割地板'))
        if hold >= config.MAX_HOLD_DAYS:
            v.append(('⚠', '持仓%d个交易日: 超出超短线典型周期' % hold, '持仓周期'))
        day_b = ctx.day_ctx(bd)
        day_s = ctx.day_ctx(sd)
        order = {'冷': 0, '温': 1, '热': 2}
        if (not day_b.get('degraded') and not day_s.get('degraded')
                and day_b.get('env3') != day_s.get('env3')):
            if order.get(day_s.get('env3'), 1) < order.get(day_b.get('env3'), 1):
                v.append(('·', '持仓期环境降档(%s→%s), 兑现合理' % (day_b['env3'], day_s['env3']), '环境降档'))
    if r.get('warn'):
        v.append(('⚠', r['warn'], '数据'))
    meta['pnl_pct'] = r.get('pnl_pct')
    return v, meta


def review_all(rounds, opens, ctx: MarketContext):
    items = []
    for r in rounds:
        v, meta = review_round(r, ctx)
        meta['env_line'] = env_line_of(meta, ctx.day_ctx(r['buy_date']))
        items.append({'type': 'closed', 'round': r, 'verdicts': v, 'meta': meta,
                      'advice': advice_for(v, meta, False)})
    for o in opens:
        r = dict(o)
        v, meta = review_round(r, ctx, open_mode=True)
        meta['env_line'] = env_line_of(meta, ctx.day_ctx(r['buy_date']))
        items.append({'type': 'open', 'round': r, 'verdicts': v, 'meta': meta,
                      'advice': advice_for(v, meta, True)})
    return items


def advice_for(verdicts, meta, open_mode):
    if open_mode:
        return '未平仓: 环境降档或跌破买入逻辑位先减半, 剩余按持有条件跟踪。'
    lv = [x[0] for x in verdicts]
    if '✗' in lv:
        return '该笔进在统计负期望形态上——同类形态下次直接跳过。'
    pnl = meta.get('pnl_pct')
    if pnl is not None and pnl >= 3:
        return '结构正确+落袋完成: 可复制该形态。'
    if pnl is not None and pnl <= -3:
        return '亏损单: 对照上方✗/⚠项区分形态问题与环境问题, 同形态下次降一档仓位。'
    return '中性: 无明显违规形态。'


def _by_group(items, keyfn):
    out = {}
    for it in items:
        if it['type'] != 'closed' or it['meta'].get('pnl_pct') is None:
            continue
        k = keyfn(it)
        out.setdefault(k, []).append(it['meta']['pnl_pct'])
    return {k: {'n': len(v), 'win': sum(1 for p in v if p > 0),
                'rate': sum(1 for p in v if p > 0) / len(v) * 100, 'avg': sum(v) / len(v)}
            for k, v in out.items()}


def aggregate(items):
    closed = [i for i in items if i['type'] == 'closed' and i['meta'].get('pnl_pct') is not None]
    agg = {}
    if closed:
        ps = [i['meta']['pnl_pct'] for i in closed]
        ss = sorted(ps)
        mid = ss[len(ss) // 2] if len(ss) % 2 else (ss[len(ss) // 2 - 1] + ss[len(ss) // 2]) / 2
        agg = {'n': len(closed), 'win': sum(1 for p in ps if p > 0),
               'rate': sum(1 for p in ps if p > 0) / len(ps) * 100,
               'avg': sum(ps) / len(ps), 'mid': mid,
               'best': max(ps), 'worst': min(ps)}
    flag = {}
    for it in items:
        for lv, txt, rule in it['verdicts']:
            if lv == '✗':
                key = rule or txt[:16]
                flag[key] = flag.get(key, 0) + 1
    return {'total': agg,
            'by_mode': _by_group(items, lambda it: it['meta'].get('mode') or '未知'),
            'by_env': _by_group(items, lambda it: it['meta'].get('env3') or '?'),
            'flags': sorted(flag.items(), key=lambda kv: -kv[1])[:5]}


def env_line_of(meta, day):
    if day.get('degraded'):
        return '当日盘面数据不可用(数据源降级), 环境类规则未评'
    parts = ['涨停%s只' % day['zt_n']]
    if day.get('dt_n') is not None:
        parts.append('跌停%s只' % day['dt_n'])
    parts.append('环境%s' % day['env3'])
    if day.get('lb_max'):
        parts.append('最高%s板' % day['lb_max'])
    return ' · '.join(parts)
