# -*- coding: utf-8 -*-
"""市场上下文数据层: 每个交易日的盘面环境 + 个股日线, 带本地缓存与降级。

数据源链:
  - 涨停池(涨停数/跌停数/行业/首停时间/连板数): akshare 东财涨停池 → 失败则环境档降级
  - 日线(pre_close/open/high/low/close): akshare 东财日线 → 腾讯 fqkline 兜底
所有数据缓存到 ./cache/, 同一日只拉一次; 全部失败时评审仍可跑(仅价格规则, 环境类规则跳过)。
"""
import csv
import datetime
import json
import os

CACHE_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), 'cache')

# 环境分位阈值(经验值, 可按自己的复盘口径调整)
ENV_HOT = 74      # 当日涨停≥74 → 热(资金进攻日)
ENV_COLD = 53     # 当日涨停≤53 → 冷(冰点/防守日)

_BOARD20 = ('300', '301', '688', '689')


def limit_ratio(code):
    return 0.20 if code[:3] in _BOARD20 else 0.10


def limit_price(pre_close, code):
    return round(pre_close * (1 + limit_ratio(code)), 2)


def _sanity(out, code):
    """日线健全性: 返回问题bar日期集合(空=干净)。校验
    ①pre_close>0 ②高低含开收 ③涨跌幅在板别界限内(防源返回复权错位/坏行)。"""
    bad = set()
    t20 = code[:3] in _BOARD20
    hi_r, lo_r = (1.21, 0.80) if t20 else (1.11, 0.91)
    for d, b in out.items():
        pc = b.get('pre_close')
        c, h, l, o = b.get('close'), b.get('high'), b.get('low'), b.get('open')
        if not pc or pc <= 0 or not all(isinstance(x, (int, float)) and x > 0 for x in (c, h, l, o)):
            bad.add(d)
            continue
        if h < max(o, c) - 1e-9 or l > min(o, c) + 1e-9:
            bad.add(d)
            continue
        r = c / pc
        if r > hi_r or r < lo_r:
            bad.add(d)
    return bad


def _cache_path(kind, key):
    os.makedirs(CACHE_DIR, exist_ok=True)
    return os.path.join(CACHE_DIR, f'{kind}_{key}.json')


class MarketContext:
    """按交易日聚合的盘面上下文。所有取值失败均为 None/空, 不抛异常。"""

    def __init__(self):
        self._zt = {}          # day → 涨停池dict
        self._dt = {}          # day → 跌停数
        self._bars = {}        # (code) → {date: bar}
        self.ok_zt = 0         # 成功拉到的日期数(报告里展示数据覆盖)
        self.fail_days = []

    # ---------------- 涨停池 ----------------

    def zt_pool(self, day):
        if day in self._zt:
            return self._zt[day]
        cp = _cache_path('zt', day)
        if os.path.exists(cp):
            try:
                self._zt[day] = json.load(open(cp, encoding='utf-8'))
                return self._zt[day]
            except Exception:
                pass
        pool = None
        try:
            import akshare as ak
            df = ak.stock_zt_pool_em(date=day)
            if df is not None and len(df):
                pool = {}
                for _, r in df.iterrows():
                    c6 = str(r.get('代码', '')).split('.')[0].zfill(6)
                    pool[c6] = {
                        'name': str(r.get('名称', '')),
                        'industry': str(r.get('所属行业', '')),
                        'seal_time': str(r.get('首次封板时间', ''))[:5],
                        'boards': int(r.get('连板数', 1) or 1),
                        'pct': float(r.get('涨跌幅', 0) or 0),
                    }
        except Exception:
            pool = None
        if pool:
            json.dump(pool, open(cp, 'w', encoding='utf-8'), ensure_ascii=False)
            self.ok_zt += 1
        else:
            self.fail_days.append(day)
        self._zt[day] = pool
        return pool

    def dt_count(self, day):
        if day in self._dt:
            return self._dt[day]
        n = None
        try:
            import akshare as ak
            df = ak.stock_zt_pool_dt_em(date=day)
            n = len(df) if df is not None else None
        except Exception:
            pass
        self._dt[day] = n
        return n

    # ---------------- 个股日线 ----------------

    def bars(self, code, d1, d2):
        """{date: {pre_close, open, high, low, close}}; 三级数据源按健全性择优。"""
        key = (code, d1, d2)
        if key in self._bars:
            return self._bars[key]
        cp = _cache_path('bar', f'{code}_{d1}_{d2}')
        if os.path.exists(cp):
            try:
                self._bars[key] = json.load(open(cp, encoding='utf-8'))
                return self._bars[key]
            except Exception:
                pass
        best, cands = None, []
        for fn in (self._bars_ak, self._bars_tx, self._bars_sina):
            try:
                out = fn(code, d1, d2)
            except Exception:
                out = None
            if not out:
                continue
            if not _sanity(out, code):
                best = out
                break
            cands.append((len(_sanity(out, code)), out))
        if best is None and cands:
            cands.sort(key=lambda t: t[0])
            best = cands[0][1]       # 全源有瑕: 取瑕疵最少者(会话内用, 不落盘缓存)
        if best and not _sanity(best, code):
            json.dump(best, open(cp, 'w', encoding='utf-8'), ensure_ascii=False)
        self._bars[key] = best or {}
        return self._bars[key]

    def _bars_ak(self, code, d1, d2):
        try:
            import akshare as ak
            fn = getattr(ak, 'stock_zh_a_hist_em', None) or getattr(ak, 'stock_zh_a_hist')
            df = fn(symbol=code, period='daily',
                    start_date=d1, end_date=d2, adjust='')
            if df is None or df.empty:
                return None
            out = {}
            prev = None
            for _, r in df.iterrows():
                d = str(r.get('日期', '')).replace('-', '')
                row = {'open': float(r['开盘']), 'high': float(r['最高']),
                       'low': float(r['最低']), 'close': float(r['收盘']),
                       'pre_close': prev}
                out[d] = row
                prev = float(r['收盘'])
            # 补 pre_close: 后一日可推前一日收盘, 首日用前一日行情缺口允许None
            dates = sorted(out)
            for i in range(1, len(dates)):
                if out[dates[i]]['pre_close'] is None:
                    out[dates[i]]['pre_close'] = out[dates[i - 1]]['close']
            return out
        except Exception:
            return None

    def _bars_tx(self, code, d1, d2):
        try:
            import requests
            sym = ('sh' if code[0] == '6' else 'sz') + code
            u = ('https://web.ifzq.gtimg.cn/appstock/app/fqkline/get'
                 f'?param={sym},day,,,{320}')
            j = requests.get(u, timeout=15).json()
            d = j.get('data', {}).get(sym, {})
            k = d.get('qfqday') or d.get('day') or []
            out = {}
            prev = None
            for b in k:
                dd = str(b[0]).replace('-', '')
                if not (d1 <= dd <= d2):
                    prev = float(b[2])
                    continue
                out[dd] = {'open': float(b[1]), 'close': float(b[2]),
                           'high': float(b[3]), 'low': float(b[4]),
                           'pre_close': prev}
                prev = float(b[2])
            return out or None
        except Exception:
            return None

    def _bars_sina(self, code, d1, d2):
        """新浪日线(不复权, datalen=60), 兜底第三级。"""
        try:
            import requests
            sym = ('sh' if code[0] == '6' else 'sz') + code
            u = ('https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData'
                 f'?symbol={sym}&scale=240&ma=no&datalen=60')
            j = requests.get(u, timeout=12,
                             headers={'Referer': 'https://finance.sina.com.cn'}).json()
            if not isinstance(j, list):
                return None
            out = {}
            prev = None
            for b in j:
                dd = str(b.get('day', '')).replace('-', '')
                if not (d1 <= dd <= d2):
                    prev = float(b['close'])
                    continue
                out[dd] = {'open': float(b['open']), 'close': float(b['close']),
                           'high': float(b['high']), 'low': float(b['low']),
                           'pre_close': prev}
                prev = float(b['close'])
            return out or None
        except Exception:
            return None

    # ---------------- 聚合视图 ----------------

    def day_ctx(self, day):
        """{zt_n, dt_n, lb_max, env3, env_label, industry_rank(code), pool} 或降级标记。"""
        pool = self.zt_pool(day)
        dt_n = self.dt_count(day)
        if pool:
            zt_n = len(pool)
            lb_max = max((v['boards'] for v in pool.values()), default=0)
            env3 = '热' if zt_n >= ENV_HOT else ('冷' if zt_n <= ENV_COLD else '温')
            # 行业排名: 该行业当日涨停数排名
            ind_n = {}
            for v in pool.values():
                ind = v['industry']
                if ind:
                    ind_n[ind] = ind_n.get(ind, 0) + 1
            rank = sorted(ind_n.items(), key=lambda kv: -kv[1])
            ind_rank = {ind: (i + 1, n) for i, (ind, n) in enumerate(rank)}
            return {'zt_n': zt_n, 'dt_n': dt_n, 'lb_max': lb_max, 'env3': env3,
                    'pool': pool, 'ind_rank': ind_rank, 'degraded': False}
        return {'zt_n': None, 'dt_n': dt_n, 'lb_max': None, 'env3': None,
                'pool': {}, 'ind_rank': {}, 'degraded': True}

    def stock_day(self, code, day, d1=None, d2=None):
        d1 = d1 or day
        d2 = d2 or day
        return self.bars(code, d1, d2).get(day)

    def trading_days(self, d1, d2):
        """区间内交易日(以已缓存的日线日期为准; 无数据时近似排除周末)。"""
        days = []
        cur = datetime.datetime.strptime(d1, '%Y%m%d')
        end = datetime.datetime.strptime(d2, '%Y%m%d')
        while cur <= end:
            if cur.weekday() < 5:
                days.append(cur.strftime('%Y%m%d'))
            cur += datetime.timedelta(days=1)
        return days

    # ---------------- 涨停池(近N日回顾) ----------------

    def in_pool_recent(self, code, day, lookback=10):
        """近lookback个自然日(含当日)内, 该股是否进过涨停池 → (最近一次日期, boards) 或 None。
        用于"题材核心"判定: 10日内板过=题材主升的活跃核心, 而非低位新面孔。"""
        import datetime as _dt
        cur = _dt.datetime.strptime(day, '%Y%m%d') - _dt.timedelta(days=lookback)
        end = _dt.datetime.strptime(day, '%Y%m%d')
        d = cur
        days = []
        while d <= end:
            if d.weekday() < 5:
                days.append(d.strftime('%Y%m%d'))
            d += _dt.timedelta(days=1)
        best = None
        for dd in sorted(days):
            if dd == day:
                continue
            pool = self.zt_pool(dd)
            hit = (pool or {}).get(code)
            if hit:
                best = (dd, hit.get('boards', 1))
        return best

    # ---------------- 指数基准(超额收益) ----------------

    def index_pct(self, d1, d2):
        """上证指数区间涨跌幅(收盘口径)。失败→None, 调用方跳过即可。"""
        cp = _cache_path('idx', 'sh000001')
        series = None
        if os.path.exists(cp):
            try:
                series = json.load(open(cp, encoding='utf-8'))
            except Exception:
                series = None
        if series is None:
            try:
                import requests
                u = ('https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData'
                     '?symbol=sh000001&scale=240&ma=no&datalen=60')
                j = requests.get(u, timeout=12,
                                headers={'Referer': 'https://finance.sina.com.cn'}).json()
                if isinstance(j, list) and j:
                    series = {str(b.get('day', '')).replace('-', ''): float(b['close'])
                              for b in j if b.get('close')}
            except Exception:
                series = None
            if series:
                json.dump(series, open(cp, 'w', encoding='utf-8'), ensure_ascii=False)
        if not series:
            return None
        c1, c2 = series.get(d1), series.get(d2)
        if not c1 or not c2:
            return None
        return round((c2 / c1 - 1) * 100, 2)

    # ---------------- 个股5分钟线(分时买卖点图) ----------------

    def minute_bars(self, code, d1, d2):
        """{day: {'pre': 昨收, 'bars': [(hhmm, close), ...]}}; 失败→{}。
        数据源: 腾讯m5 → 新浪scale=5 兜底; 按代码整体缓存(近800根≈16个交易日)。"""
        cp = _cache_path('m5', code)
        raw = None
        if os.path.exists(cp):
            try:
                raw = json.load(open(cp, encoding='utf-8'))
            except Exception:
                raw = None
        if raw is None:
            for fn in (self._m5_tx, self._m5_sina):
                try:
                    raw = fn(code)
                except Exception:
                    raw = None
                if raw:
                    break
            if raw:
                raw.sort()
                json.dump(raw, open(cp, 'w', encoding='utf-8'), ensure_ascii=False)
        if not raw:
            return {}
        days = [b[0][:8] for b in raw if d1 <= b[0][:8] <= d2]
        days = sorted(set(days))
        if not days:
            return {}
        bars = self.bars(code, d1, d2)
        out = {}
        for d in days:
            day_bars = [(b[0][8:12], float(b[1])) for b in raw if b[0][:8] == d]
            pre = (bars.get(d) or {}).get('pre_close')
            if day_bars and pre:
                out[d] = {'pre': float(pre), 'bars': day_bars}
        return out

    def _m5_tx(self, code):
        import requests
        sym = ('sh' if code[0] == '6' else 'sz') + code
        u = f'https://ifzq.gtimg.cn/appstock/app/kline/mkline?param={sym},m5,,800'
        j = requests.get(u, timeout=15).json()
        k = (j.get('data', {}).get(sym, {}) or {}).get('m5') or []
        out = []
        for b in k:
            ts = ''.join(ch for ch in str(b[0]) if ch.isdigit())[:12]
            if len(ts) == 12:
                out.append((ts, float(b[2])))   # [ts, open, close, high, low, vol]
        return out

    def _m5_sina(self, code):
        import requests
        sym = ('sh' if code[0] == '6' else 'sz') + code
        u = ('https://quotes.sina.cn/cn/api/json_v2.php/CN_MarketDataService.getKLineData'
             f'?symbol={sym}&scale=5&ma=no&datalen=800')
        j = requests.get(u, timeout=15,
                         headers={'Referer': 'https://finance.sina.com.cn'}).json()
        out = []
        for b in (j if isinstance(j, list) else []):
            ts = ''.join(ch for ch in str(b.get('day', '')) if ch.isdigit())[:12]
            if len(ts) == 12:
                out.append((ts, float(b['close'])))
        return out
