# -*- coding: utf-8 -*-
"""交割单解析: 同花顺/东方财富/通达信/通用CSV/XLSX → 标准成交列表。

设计要点:
  - 编码自动探测(gbk/gb18030/utf-8-sig), 分隔符自动(分号优先于逗号)
  - 列名模糊匹配(含关键字即认), 兼容各家导出格式差异
  - 非成交行自动跳过(配债/红利/中签/转账/融资融券等12类干扰)
  - 输出统一结构: {date, time, code, name, side, price, qty, amount, fee, biz}
"""
import csv
import io
import re

SKIP_BIZ = ('红利', '红股', '配债', '中签', '申购', '新股', '转托管', '质押', '利息', '分红', '股息',
            '配号', '还券', '融券', '融资', '担保品转入', '担保品转出', '银行转入', '银行转出', '转账',
            '场内基金', '理财', '逆回购')
BUY_BIZ = ('买入', '买券', '担保品买入', '证券买入')
SELL_BIZ = ('卖出', '卖券', '担保品卖出', '证券卖出')


def read_table(path):
    """csv(多编码自动) / xlsx → list[dict]。"""
    ext = path.lower().rsplit('.', 1)[-1]
    if ext in ('xlsx', 'xls'):
        import openpyxl
        wb = openpyxl.load_workbook(path, read_only=True, data_only=True)
        ws = wb.active
        rows = list(ws.iter_rows(values_only=True))
        if not rows:
            return []
        hdr = [str(h or '').strip() for h in rows[0]]
        out = []
        for r in rows[1:]:
            if any(v is not None and str(v).strip() for v in r):
                out.append(dict(zip(hdr, r)))
        return out
    raw = open(path, 'rb').read()
    text = None
    for enc in ('utf-8-sig', 'gbk', 'gb18030', 'utf-8'):
        try:
            text = raw.decode(enc)
            break
        except (UnicodeDecodeError, LookupError):
            continue
    if text is None:
        raise ValueError('无法识别文件编码(尝试过 utf-8/gbk/gb18030)')
    sample = text[:4096]
    delim = ';' if sample.count(';') > sample.count(',') else ','
    return list(csv.DictReader(io.StringIO(text), delimiter=delim))


def _g(row, *keys):
    """模糊取列: 任一列名含关键字即取(跳过空值)。"""
    for k in keys:
        for ck, cv in row.items():
            if cv is None or str(cv).strip() == '':
                continue
            if k in str(ck):
                return str(cv).strip()
    return ''


def _num(v):
    try:
        return float(str(v).replace(',', '').strip())
    except (ValueError, TypeError):
        return None


def parse_fills(path):
    """→ (fills, source_kind)。fills: [{date,time,code,name,side,price,qty,amount,fee,biz}]"""
    rows = read_table(path)
    if not rows:
        return [], 'empty'
    cols0 = [str(c) for c in rows[0].keys()]
    source = 'ths'
    if any('业务名称' in c for c in cols0):
        source = 'ths'
    elif any('买卖' in c for c in cols0):
        source = 'tdx'
    elif any('操作' in c for c in cols0):
        source = 'east'
    fills = []
    for r in rows:
        biz = _g(r, '业务名称', '业务', '操作', '摘要', '买卖', '方向', '交易类型')
        if not biz or any(s in biz for s in SKIP_BIZ):
            continue
        side = None
        for b in SELL_BIZ:
            if b in biz:
                side = '卖出'
                break
        if not side:
            for b in BUY_BIZ:
                if b in biz:
                    side = '买入'
                    break
        if not side:
            continue
        d = re.sub(r'[^0-9]', '', _g(r, '发生日期', '成交日期', '交易日期', '日期'))[:8]
        t = re.sub(r'[^0-9]', '', _g(r, '成交时间', '时间', '发生时间'))[:6]
        price = _num(_g(r, '成交价格', '成交价', '价格'))
        qty = _num(_g(r, '成交数量', '数量', '成交股数'))
        if not price or not d or len(d) != 8:
            continue
        code = re.sub(r'[^0-9]', '', _g(r, '证券代码', '代码'))
        if not code:
            continue
        code = code.split('.')[0].zfill(6)[-6:]
        amt = _num(_g(r, '成交金额', '金额'))
        fee = _num(_g(r, '费用', '手续费', '佣金'))
        fills.append({'date': d, 'time': t, 'code': code,
                      'name': _g(r, '证券名称', '名称'),
                      'side': side, 'price': price, 'qty': qty or 0.0,
                      'amount': amt if amt is not None else price * (qty or 0),
                      'fee': fee or 0.0, 'biz': biz})
    fills.sort(key=lambda f: (f['date'], f['time']))
    return fills, source
