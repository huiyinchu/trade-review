# -*- coding: utf-8 -*-
"""FIFO 配对: 同一代码买入入队、卖出按先进先出消耗 → 交易回合。"""


def pair_rounds(fills):
    """→ (closed_rounds, open_positions)

    round: {code, name, buy_date, buy_time, sell_date, buy_price, sell_price,
            qty, biz, fee, pnl_pct}
    未平仓 sell_price/sell_date 为 None。
    """
    by = {}
    for f in fills:
        by.setdefault(f['code'], []).append(f)
    rounds, opens = [], []
    for code, fs in by.items():
        buys = []
        for f in fs:
            if f['side'] == '买入':
                buys.append(dict(f))
            else:
                left = f['qty']
                while left > 1e-6 and buys:
                    b = buys[0]
                    take = min(left, b['qty'])
                    if take <= 0:
                        buys.pop(0)
                        continue
                    pnl_pct = (f['price'] / b['price'] - 1) * 100 if b['price'] else None
                    rounds.append({'code': code,
                                   'name': f.get('name') or b.get('name', ''),
                                   'buy_date': b['date'], 'buy_time': b.get('time', ''),
                                   'sell_date': f['date'],
                                   'buy_price': b['price'], 'sell_price': f['price'],
                                   'qty': take, 'biz': b.get('biz', ''),
                                   'fee': (b.get('fee', 0) + f.get('fee', 0)),
                                   'pnl_pct': pnl_pct})
                    left -= take
                    b['qty'] -= take
                    if b['qty'] <= 1e-6:
                        buys.pop(0)
                if left > 1e-6:
                    rounds.append({'code': code, 'name': f.get('name', ''),
                                   'buy_date': '?', 'buy_time': '', 'sell_date': f['date'],
                                   'buy_price': None, 'sell_price': f['price'],
                                   'qty': left, 'biz': f.get('biz', ''), 'fee': f.get('fee', 0),
                                   'pnl_pct': None,
                                   'warn': '卖出记录找不到对应的买入(可能是分红送股、或买入在导出范围之外)'})
        for b in buys:
            if b['qty'] > 1e-6:
                opens.append({'code': code, 'name': b.get('name', ''),
                              'buy_date': b['date'], 'buy_time': b.get('time', ''),
                              'buy_price': b['price'], 'qty': b['qty'],
                              'biz': b.get('biz', ''), 'sell_date': None,
                              'sell_price': None, 'pnl_pct': None})
    rounds.sort(key=lambda r: r['sell_date'] or '99999999')
    opens.sort(key=lambda o: o['buy_date'])
    return rounds, opens
