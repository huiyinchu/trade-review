#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""合成样例测试: 不联网。跑法: python -m pytest tests/ -q 或 python tests/test_all.py"""
import io
import os
import csv
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from trade_review.parser import parse_fills
from trade_review.pairing import pair_rounds
from trade_review.engine import review_all, aggregate, classify_mode
from trade_review.context import MarketContext


def _write_ths_gbk(rows, hdr):
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=';')
    w.writerow(hdr.split(';'))
    for r in rows:
        w.writerow(r.split(';'))
    fd, p = tempfile.mkstemp(suffix='.csv')
    os.close(fd)
    open(p, 'wb').write(buf.getvalue().encode('gbk'))
    return p


THS_HDR = '币种;发生日期;业务名称;证券代码;证券名称;成交价格;成交数量;成交金额;清算金额;费用;发生金额;合同编号'
THS_ROWS = [
    '人民币;2026-12-29;买入;002268;电科网安;29.86;100;2986.00;-2990.12;4.12;-2990.12;2412',
    '人民币;2026-12-30;卖出;002268;电科网安;31.38;100;3138.00;3134.64;3.36;3134.64;2413',
    '人民币;2026-12-30;买入;300779;惠城环保;32.39;100;3239.00;-3242.60;3.60;-3242.60;2414',
    '人民币;2026-11-30;买入;600839;四川长虹;6.94;200;1388.00;-1391.10;3.10;-1391.10;2390',
    '人民币;2026-12-01;卖出;600839;四川长虹;7.58;200;1516.00;1513.30;2.70;1513.30;2391',
    '人民币;2026-12-01;买入;600839;四川长虹;7.00;200;1400.00;-1403.10;3.10;-1403.10;2392',
    '人民币;2026-12-02;卖出;600839;四川长虹;7.21;200;1442.00;1439.30;2.70;1439.30;2393',
    '人民币;2026-12-29;配债;002268;电科网安;100.00;10;0.00;0.00;0;0.00;2401',
    '人民币;2026-12-29;红利入账;002268;电科网安;0;0;0.00;5.00;0;5.00;2402',
]


def test_parse():
    p = _write_ths_gbk(THS_ROWS, THS_HDR)
    fills, src = parse_fills(p)
    os.remove(p)
    assert src == 'ths'
    assert len(fills) == 7, '配债/红利应被跳过, 得7笔: %d' % len(fills)
    assert fills[0]['code'] == '600839'
    assert fills[0]['date'] == '20261130'
    assert fills[1]['side'] == '卖出'
    print('test_parse OK')


def test_pair():
    p = _write_ths_gbk(THS_ROWS, THS_HDR)
    fills, _ = parse_fills(p)
    os.remove(p)
    rounds, opens = pair_rounds(fills)
    assert len(rounds) == 3 and len(opens) == 1
    assert rounds[0]['code'] == '600839'
    assert abs(rounds[0]['pnl_pct'] - 9.2) < 0.05
    assert rounds[2]['code'] == '002268'
    assert opens[0]['code'] == '300779'
    print('test_pair OK')


class FakeCtx(MarketContext):
    """离线假上下文: 单元测试不打网络。"""

    def __init__(self):
        super().__init__()
        self._fake = {
            '20261229': {'zt_n': 60, 'dt_n': 15, 'lb_max': 4, 'env3': '温',
                         'pool': {'002268': {'name': '电科网安', 'industry': '计算机设备', 'seal_time': '10:31',
                                             'boards': 2, 'pct': 10.0}},
                         'ind_rank': {'计算机设备': (2, 4)}, 'degraded': False},
            '20261230': {'zt_n': 41, 'dt_n': 12, 'lb_max': 3, 'env3': '冷', 'pool': {},
                         'ind_rank': {}, 'degraded': False},
        }
        self._bars = {
            ('002268', '20261229', '20261230'): {
                '20261229': {'open': 28.4, 'high': 31.22, 'low': 28.3, 'close': 31.22,
                             'pre_close': 28.38},
                '20261230': {'open': 31.5, 'high': 32.01, 'low': 30.5, 'close': 31.2,
                             'pre_close': 31.22},
            },
        }

    def day_ctx(self, day):
        return self._fake.get(day) or {'zt_n': None, 'dt_n': None, 'lb_max': None,
                                       'env3': None, 'pool': {}, 'ind_rank': {},
                                       'degraded': True}

    def bars(self, code, d1, d2):
        return self._bars.get((code, d1, d2), {})


def test_engine_offline():
    r = {'code': '002268', 'name': '电科网安', 'buy_date': '20261229', 'buy_time': '094501',
         'sell_date': '20261230', 'buy_price': 29.86, 'sell_price': 31.38,
         'qty': 100, 'biz': '买入', 'pnl_pct': 5.09}
    items = review_all([r], [], FakeCtx())
    it = items[0]
    assert it['meta']['mode'] == '高开追'      # 29.86/28.38−1=+5.2% ≥5%阈值
    assert it['meta']['boards'] == '2板'
    rules = [x[2] for x in it['verdicts']]
    assert '高开追' in rules
    assert '环境档' in rules
    assert '高位落袋' in rules
    agg = aggregate(items)
    assert agg['total']['n'] == 1 and agg['total']['win'] == 1
    print('test_engine_offline OK')


def test_classify():
    bar = {'pre_close': 10.0}
    assert classify_mode('000001', 11.0, bar) == '打板'
    assert classify_mode('000001', 10.6, bar) == '高开追'
    assert classify_mode('000001', 9.8, bar) == '低吸'
    assert classify_mode('000001', 10.2, bar) == '半路'
    print('test_classify OK')





def test_samples_consistency():
    """三份券商样例(同花顺/东财/通达信)应解析出同一组回合。"""
    from trade_review.parser import parse_fills
    from trade_review.pairing import pair_rounds
    here = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    ref = None
    for name, src_expect in (('sample_ths.csv', 'ths'), ('sample_dfcf.csv', 'east'), ('sample_tdx.csv', 'tdx')):
        p = os.path.join(here, 'samples', name)
        fills, src = parse_fills(p)
        rounds, opens = pair_rounds(fills)
        got = ([round(r['pnl_pct'], 2) for r in rounds], len(opens))
        assert src == src_expect, '%s 源识别错: %s' % (name, src)
        assert len(fills) == 10 and len(rounds) == 5 and len(opens) == 1, '%s: %d/%d/%d' % (name, len(fills), len(rounds), len(opens))
        if ref is None:
            ref = got
        else:
            assert got == ref, '%s 回合与同花顺样例不一致' % name
    print('test_samples_consistency OK')


def test_counterfactual_curve_profile():
    """✗形态剔除改进 + 资金曲线 + 行为画像(离线FakeCtx)。"""
    from trade_review.engine import build_curve
    ctx = FakeCtx()
    r_neg = {'code': '002268', 'name': '电科网安', 'buy_date': '20261229', 'buy_time': '094501',
             'sell_date': '20261230', 'buy_price': 29.86, 'sell_price': 28.50,
             'qty': 100, 'biz': '证券买入', 'pnl_pct': -4.56}
    r_pos = {'code': '002268', 'name': '电科网安', 'buy_date': '20261229', 'buy_time': '094501',
             'sell_date': '20261230', 'buy_price': 28.50, 'sell_price': 30.50,
             'qty': 100, 'biz': '证券买入', 'pnl_pct': 7.02}
    items = review_all([r_neg, r_pos], [], ctx)
    assert '高开追' in [x[2] for x in items[0]['verdicts']]   # 29.86/28.38=+5.2%
    agg = aggregate(items)
    cf = agg['cf']
    assert cf and cf[0]['rule'] == '高开追' and cf[0]['n'] == 1
    assert cf[0]['delta'] > 0 and abs(cf[0]['avg_after'] - 7.02) < 0.01   # 剔除后只剩正收益回合
    p = agg['profile']
    assert p['n'] == 2 and p['boards'] == [('2板', 2)]
    assert agg['hold_matrix']['高开追']['1日'] == 1
    curve = build_curve(items)
    assert len(curve['pts']) == 2 and curve['lstreak'] == 1
    print('test_counterfactual_curve_profile OK')


def test_text_format_20cm():
    """20cm打板文案必须能正常格式化(12/31线上事故: '20%涨停'里的%被当格式符)。"""
    class Ctx20(FakeCtx):
        def day_ctx(self, day):
            d = super().day_ctx(day)
            d = dict(d)
            d['zt_n'] = 100   # 低于108 → 触发非高潮日✗文本
            return d
        def stock_day(self, code, day, d1=None, d2=None):
            bars = {
                '20261230': {'open': 32.38, 'high': 32.39, 'low': 31.67, 'close': 32.39, 'pre_close': 26.99},
                '20261231': {'open': 34.0, 'high': 34.0, 'low': 32.5, 'close': 33.0, 'pre_close': 32.39},
            }
            return bars.get(day)
    r = {'code': '300779', 'name': '惠城环保', 'buy_date': '20261230', 'buy_time': '093300',
         'sell_date': '20261231', 'buy_price': 32.39, 'sell_price': 33.0,
         'qty': 100, 'biz': '证券买入', 'pnl_pct': 1.89}
    items = review_all([r], [], Ctx20())   # 不炸即过
    rules = [x[2] for x in items[0]['verdicts']]
    assert '20cm排板' in rules
    print('test_text_format_20cm OK')


def test_export_markdown():
    from trade_review.export import to_payload, to_markdown
    ctx = FakeCtx()
    r = {'code': '002268', 'name': '电科网安', 'buy_date': '20261229', 'buy_time': '094501',
         'sell_date': '20261230', 'buy_price': 29.86, 'sell_price': 31.38,
         'qty': 100, 'biz': '证券买入', 'pnl_pct': 5.09}
    items = review_all([r], [], ctx)
    payload = to_payload({'range': '测试区间', 'agg': aggregate(items), 'rounds': items})
    md = to_markdown(payload)
    assert '测试区间' in md and '## 电科网安' in md and '不构成投资建议' in md
    import json
    json.dumps(payload, ensure_ascii=False)   # 载荷必须可序列化
    print('test_export_markdown OK')


if __name__ == '__main__':
    test_parse()
    test_pair()
    test_classify()
    test_engine_offline()
    test_samples_consistency()
    test_counterfactual_curve_profile()
    test_text_format_20cm()
    test_export_markdown()
    print('\n全部测试通过(离线)')
