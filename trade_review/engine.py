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
        # 龙头/跟风: 同行业涨停池内的板数对比
        if in_pool.get('industry') and day.get('pool'):
            ind_max = max((pv.get('boards', 0) for pv in day['pool'].values()
                           if pv.get('industry') == in_pool.get('industry')), default=0)
            if ind_max and in_pool['boards'] < ind_max:
                meta['pos'] = f"跟风(行业最高{ind_max}板)"
                v.append(('⚠', '这只票不是行业里板数最高的(行业最高%s板, 本票%s)。同题材里龙头先吃肉, 跟风的排在后面喝汤, 次日溢价轮到它时往往已经凉了(跟风位)' % (ind_max, meta['boards']), '龙头/跟风'))
            elif ind_max >= 2 and in_pool['boards'] >= ind_max:
                meta['pos'] = '题材最高板'
                v.append(('✓', '这只票就是行业内板数最高的(%s板), 是该题材的龙头。龙头最先享受溢价、容错也最高——即使买错位置, 龙头通常也给体面的出局价(龙头位)' % in_pool['boards'], '龙头/跟风'))
    if bar and bar.get('pre_close'):
        meta['buy_prem'] = round((r['buy_price'] / bar['pre_close'] - 1) * 100, 1)
    meta['mode'] = classify_mode(code, r['buy_price'], bar)

    # ---- 龙头确认: 不在今日池(半路/低吸买), 但同题材梯队在推进且本票近期是核心 ----
    if not in_pool and day.get('pool') and day['zt_n']:
        ind_n = {}
        for pv in day['pool'].values():
            if pv.get('industry'):
                ind_n[pv['industry']] = ind_n.get(pv['industry'], 0) + 1
        recent = None
        fn = getattr(ctx, 'in_pool_recent', None)
        if fn:
            try:
                recent = fn(code, bd, lookback=14)
            except Exception:
                recent = None
        if recent and meta['mode'] in ('半路', '低吸', '打板'):
            # 近10日板过的行业 = 本票的题材
            rday, rboards = recent
            rpool = ctx.zt_pool(rday) or {}
            my_ind = (rpool.get(code) or {}).get('industry')
            if my_ind and ind_n.get(my_ind, 0) >= 2:
                # 该题材今日仍在推进(≥2只涨停), 本票是近期核心 → 龙头确认
                pushing = sum(1 for pv in day['pool'].values()
                              if pv.get('industry') == my_ind)
                meta['pos'] = '龙头确认'
                meta['mode'] = '龙头确认'
                v.append(('✓', '题材确认单: 这票%s板过(%d板), 是%s题材的核心; 今天该题材又有%d只涨停, '
                               '题材还在主升。这种"低位板确认题材后, 买回高位核心"是龙头买法, 不属于跟风' % (
                                   rday[4:6] + '/' + rday[6:], rboards, my_ind, pushing), '龙头确认'))

    # ---- 入场规则 ----
    bt = str(r.get('buy_time') or '')
    if bt and bt <= config.AUCTION_END:
        v.append(('·', '集合竞价成交: 你的买入价就是开盘价。开盘价是全市场一起定出来的——你昨晚预期的利好或利空, 都已经反映在这个价格里了', '竞价单'))
    if meta['mode'] == '打板':
        t20 = code[:3] in ('300', '301', '688', '689')
        if t20:
            v.append(('⚠', '20cm排板单(20%%涨停幅度的票排单等成交): 历史统计只有市场极度火热的日子(当日涨停≥%d只)才赚钱, 平常日子是亏钱的' % config.ENV_EXTREME, '20cm排板'))
            if day.get('zt_n') and day['zt_n'] < config.ENV_EXTREME:
                v.append(('✗', '今天只有%d只涨停(高潮日的标准是≥%d只): 市场不够热, 这个日子排20cm板, 历史上平均是亏的' % (day['zt_n'], config.ENV_EXTREME), '20cm排板'))
        else:
            v.append(('⚠', '10cm打板(在涨停价上排队买入): 赚钱=封住不炸×第二天有人高位接。两环缺一就亏, 是高风险动作——要看到龙头先封、同题材一起动再动手', '打板'))
    prem = meta.get('buy_prem')
    if prem is not None and prem >= config.AVOID_OPEN_PREM and meta.get('pos') != '龙头确认':
        v.append(('✗', '开盘高开%+.1f%%时追进去: 高开超过%g%%再追入, 历史统计平均是亏钱的。要么早信(在低位买), 要么不追(让它涨完, 你不缺这一只)' % (config.AVOID_OPEN_PREM, prem), '高开追'))
    if prem is not None and prem <= config.DEEP_WATER:
        v.append(('⚠', '水下买入(%.1f%%): 买的时候这只票还在下跌、没止跌, 等于在接下落的刀。跌没到底就先买, 胜率长期偏低' % prem, '深水低吸'))
    if meta.get('seal_time') and meta['seal_time'] >= config.LATE_SEAL_TIME:
        v.append(('⚠', '尾盘才封板(%s): 收盘前最后一小时封的板, 次日大概率回落还债。越早封的板越真, 越晚封的越可疑(尾盘偷袭板)' % meta['seal_time'], '尾盘板'))
    if day.get('zt_n') is not None:
        if day['zt_n'] <= 53:
            v.append(('⚠', '冰点日买入: 今天全市场只有%d只涨停, 是情绪冰点。冰点日还去追票/接力, 是历史上效果最差的一种操作' % day['zt_n'], '冰点日'))
        do, dont = config.ENV_ADVICE.get(day.get('env3'), ('', ''))
        if do:
            v.append(('·', '今天市场情绪%s(涨停%d只)。%s。%s' % (day.get('env3'), day['zt_n'], do, dont), '环境档'))
    if code[:3] in ('300', '301', '688', '689') and meta.get('boards') == '首板':
        v.append(('·', '20cm首板: 经验上第二天的利润主要出现在盘中冲高的那一段——冲高就卖, 比拿到收盘平均赚得多', '20cm首板'))
    if bar and bar.get('close') and r['buy_price'] and bar['close'] < r['buy_price']:
        v.append(('⚠', '买进当天就套住(收盘价低于你的买价): 说明买点当天就被证明偏早了, 市场没认可你买的这个位置', '当日浮亏'))

    # ---- 出场规则 ----
    if not open_mode and sd:
        bar_s = ctx.stock_day(code, sd, bd, sd)
        hold = len(ctx.trading_days(bd, sd)) - 1
        meta['hold'] = hold
        if bar_s and bar_s.get('pre_close'):
            lim_s = limit_price(bar_s['pre_close'], code)
            hi, lo, sp = bar_s.get('high'), bar_s.get('low'), r['sell_price']
            if hi and bar_s.get('close') and bar_s['close'] >= lim_s - 0.005 and sp < lim_s - 0.005:
                v.append(('⚠', '卖飞: 这票后来涨停封死到收盘, 但你在涨停前就卖了——少赚了从卖价到涨停价的一段', '卖飞'))
            if hi and sp >= hi * 0.98:
                v.append(('✓', '卖得漂亮: 卖在当日最高价的2%以内, 基本卖在了顶部区域, 兑现纪律执行得好', '高位落袋'))
            if lo and sp <= lo * 1.02:
                v.append(('⚠', '割在地板: 卖在当日最低价2%以内, 卖在了最不该卖的位置——通常是不忍了才卖, 正好卖在反弹前', '割地板'))
        if hold >= config.MAX_HOLD_DAYS:
            v.append(('⚠', '拿了%d个交易日: 超短线一般1-3天了结, 拿久了就变成了"被套后装死", 不再是原来的打法' % hold, '持仓周期'))
        if meta['mode'] == '打板' and hold > config.PAIBAN_HOLD_DAYS:
            v.append(('⚠', '打板却拿了%d日: 打板赌的就是第二天有人出更高价来接。拿到后天还没走, 赌的东西已经变了——这已经不是打板, 是硬扛', '持仓纪律'))
        day_b = ctx.day_ctx(bd)
        day_s = ctx.day_ctx(sd)
        order = {'冷': 0, '温': 1, '热': 2}
        if (not day_b.get('degraded') and not day_s.get('degraded')
                and day_b.get('env3') != day_s.get('env3')):
            if order.get(day_s.get('env3'), 1) < order.get(day_b.get('env3'), 1):
                v.append(('·', '持有期间市场情绪从%s降到%s: 趁环境变差之前卖掉, 是对的' % (day_b['env3'], day_s['env3']), '环境降档'))
        # 超额基准: 同期上证
        idx_fn = getattr(ctx, 'index_pct', None)
        if idx_fn and r.get('pnl_pct') is not None:
            try:
                idx = idx_fn(bd, sd)
            except Exception:
                idx = None
            if idx is not None:
                exc = round(r['pnl_pct'] - idx, 2)
                meta['index_pct'], meta['excess'] = idx, exc
                word = '跑赢' if exc > 0 else ('跑输' if exc < 0 else '持平')
                v.append(('·', '同期上证指数 %+.1f%%, 这笔%s大盘%.1f个百分点(超额收益)' % (idx, word, abs(exc)), '超额基准'))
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
        return '还没卖: 如果市场情绪转差, 或者跌破你买它的理由(比如题材退潮), 先卖一半, 剩下的看情况。'
    lv = [x[0] for x in verdicts]
    if '✗' in lv:
        return '这笔记在了历史上平均亏钱的买法上——下次看到同样的走法, 直接跳过别买。'
    pnl = meta.get('pnl_pct')
    if pnl is not None and pnl >= 3:
        return '买法对+卖得对: 这是能重复的操作, 记住这笔的样貌。'
    if pnl is not None and pnl <= -3:
        return '亏钱单: 对照上面的✗/⚠分清是买法错了还是当天行情差。买法错→下次别买; 行情差→买法没问题, 下次同样情况少买点。'
    return '中性: 没有明显踩坑的买法。'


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
            'flags': sorted(flag.items(), key=lambda kv: -kv[1])[:5],
            'cf': _counterfactual(closed),
            'hold_matrix': _hold_matrix(closed),
            'profile': _profile(items)}


def _counterfactual(closed):
    """反事实改进清单: 剔除某✗形态后总均值会变成多少(只列剔除后变好的)。"""
    if not closed:
        return []
    total = [i['meta']['pnl_pct'] for i in closed]
    avg0 = sum(total) / len(total)
    by_rule = {}
    for it in closed:
        for lv, txt, rule in it['verdicts']:
            if lv == '✗':
                by_rule.setdefault(rule or txt[:16], []).append(it)
    out = []
    for rule, its in by_rule.items():
        keep = [i for i in closed if i not in its]
        if not keep or len(keep) == len(closed):
            continue
        flagged = [i['meta']['pnl_pct'] for i in its]
        rest = [i['meta']['pnl_pct'] for i in keep]
        avg_after = sum(rest) / len(rest)
        if avg_after > avg0:
            out.append({'rule': rule, 'n': len(its),
                        'avg': sum(flagged) / len(flagged),
                        'avg_after': avg_after, 'delta': avg_after - avg0})
    out.sort(key=lambda x: -x['delta'])
    return out


def _hold_matrix(closed):
    """打法×持仓天数矩阵: {mode: {'1日': n, ...}}。"""
    def bucket(h):
        if h is None:
            return '?'
        if h <= 1:
            return '1日'
        if h == 2:
            return '2日'
        if h == 3:
            return '3日'
        return '4日+'
    out = {}
    for it in closed:
        m = it['meta'].get('mode') or '未知'
        out.setdefault(m, {})
        b = bucket(it['meta'].get('hold'))
        out[m][b] = out[m].get(b, 0) + 1
    return out


def _time_bucket(t):
    t = str(t or '').replace(':', '')
    if not t or len(t) < 4:
        return '未知'
    n = int(t[:4])
    if n <= 926:
        return '集合竞价'
    if n <= 1000:
        return '09:30-10:00'
    if n <= 1130:
        return '10:00-11:30'
    if n <= 1430:
        return '13:00-14:30'
    return '14:30-15:00'


def _profile(items):
    """交易行为画像: 出手时段/纪律执行/板位偏好/超额能力。"""
    closed = [i for i in items if i['type'] == 'closed' and i['meta'].get('pnl_pct') is not None]
    if not closed:
        return None
    times, boards = {}, {}
    rules_cnt = {}
    holds, excess = [], []
    for it in items:
        tb = _time_bucket(it['round'].get('buy_time'))
        if it['type'] == 'closed':
            times[tb] = times.get(tb, 0) + 1
            b = str(it['meta'].get('boards') or '')
            if b:
                boards[b] = boards.get(b, 0) + 1
            if it['meta'].get('hold') is not None:
                holds.append(it['meta']['hold'])
            if it['meta'].get('excess') is not None:
                excess.append(it['meta']['excess'])
        for lv, txt, rule in it['verdicts']:
            if rule in ('卖飞', '割地板', '高位落袋'):
                rules_cnt[rule] = rules_cnt.get(rule, 0) + 1
    n = len(closed)
    return {
        'n': n,
        'times': sorted(times.items(), key=lambda kv: -kv[1]),
        'avg_hold': round(sum(holds) / len(holds), 1) if holds else None,
        'sellfly': rules_cnt.get('卖飞', 0), 'floor': rules_cnt.get('割地板', 0),
        'pocket': rules_cnt.get('高位落袋', 0),
        'boards': sorted(boards.items(), key=lambda kv: -kv[1]),
        'excess': round(sum(excess) / len(excess), 2) if excess else None,
    }


def build_curve(items):
    """资金曲线(按平仓日累计回合盈亏, 单位: 百分点)。
    → {'pts': [(序号, 累计, 日期)], 'max_dd': 最大回撤, 'wstreak': 最大连胜, 'lstreak': 最大连亏} 或 None。"""
    closed = [i for i in items if i['type'] == 'closed' and i['meta'].get('pnl_pct') is not None]
    closed.sort(key=lambda it: (it['round'].get('sell_date') or '99999999',))
    if len(closed) < 2:
        return None
    pts, cum = [], 0.0
    peak, max_dd = 0.0, 0.0
    w = l = ws = ls = 0
    for i, it in enumerate(closed):
        p = it['meta']['pnl_pct']
        cum += p
        pts.append((i, round(cum, 2), it['round'].get('sell_date') or '?'))
        peak = max(peak, cum)
        max_dd = max(max_dd, peak - cum)
        if p > 0:
            w, l = w + 1, 0
        elif p < 0:
            l, w = l + 1, 0
        ws, ls = max(ws, w), max(ls, l)
    return {'pts': pts, 'max_dd': round(max_dd, 2), 'wstreak': ws, 'lstreak': ls}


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
