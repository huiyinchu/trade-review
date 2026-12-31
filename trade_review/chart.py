# -*- coding: utf-8 -*-
"""报告内嵌SVG图: ①资金曲线 ②逐笔分时买卖点。纯内联SVG, 无JS库依赖, 数据缺失时静默跳过。"""

W, H = 840, 170
PAD = 8


def _fmt(d):
    return '%s-%s-%s' % (d[:4], d[4:6], d[6:]) if d and len(d) == 8 else (d or '')


def curve_svg(curve):
    """资金曲线SVG字符串。curve: engine.build_curve 的返回。"""
    if not curve or len(curve['pts']) < 2:
        return ''
    pts = curve['pts']
    ys = [p[1] for p in pts]
    lo, hi = min(min(ys), 0), max(max(ys), 0)
    span = (hi - lo) or 1.0
    def y(v):
        return PAD + (hi - v) / span * (H - 2 * PAD)
    n = len(pts)
    def x(i):
        return PAD + i / (n - 1) * (W - 2 * PAD)
    line = ' '.join('%.1f,%.1f' % (x(i), y(v)) for i, v, _ in pts)
    area = line + ' %.1f,%.1f %.1f,%.1f' % (x(n - 1), y(0) if lo <= 0 <= hi else y(lo),
                                            x(0), y(0) if lo <= 0 <= hi else y(lo))
    zero_y = y(0) if lo <= 0 <= hi else None
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" style="width:100%;height:auto">',
             f'<rect x="0" y="0" width="{W}" height="{H}" rx="10" fill="#fdf9ef"/>']
    if zero_y:
        parts.append(f'<line x1="{PAD}" y1="{zero_y:.1f}" x2="{W-PAD}" y2="{zero_y:.1f}" stroke="#d8cfba" stroke-dasharray="4 4"/>')
    parts.append(f'<polygon points="{area}" fill="rgba(184,134,11,.12)"/>')
    parts.append(f'<polyline points="{line}" fill="none" stroke="#b8860b" stroke-width="2"/>')
    for i, v, d in pts:
        col = '#c0392b' if v >= 0 else '#1e8449'
        parts.append(f'<circle cx="{x(i):.1f}" cy="{y(v):.1f}" r="3" fill="{col}"/>')
    last = pts[-1]
    parts.append(f'<text x="{x(n-1)-6:.1f}" y="{y(last[1])-8:.1f}" text-anchor="end" font-size="12" fill="#7a5d1e" font-weight="700">{last[1]:+.1f}</text>')
    parts.append(f'<text x="{PAD+2}" y="{H-6}" font-size="11" fill="#a09a8e">{_fmt(pts[0][2])}</text>')
    parts.append(f'<text x="{W-PAD-2}" y="{H-6}" font-size="11" fill="#a09a8e" text-anchor="end">{_fmt(last[2])}</text>')
    parts.append('</svg>')
    return ''.join(parts)


def round_chart_svg(r, meta, ctx):
    """逐笔分时买卖点图: 买入日+卖出日两段5分钟收盘线, ▲买 ▼卖 标注。
    分钟线/昨收任一缺失 → 返回''(卡片不渲染)。"""
    fn = getattr(ctx, 'minute_bars', None)
    if not fn or not r.get('code') or not r.get('buy_date'):
        return ''
    sd = r.get('sell_date')
    days = [r['buy_date']]
    if sd and sd != r['buy_date']:
        days.append(sd)
    try:
        m5 = fn(r['code'], days[0], days[-1])
    except Exception:
        return ''
    if not all(d in m5 for d in days):
        return ''

    # 拼接两段: 每段内部x等距, 段间留分隔
    segs = [m5[d]['bars'] for d in days]
    pres = [m5[d]['pre'] for d in days]
    total_n = sum(len(s) for s in segs)
    gap = 14
    plot_w = W - 2 * PAD - gap * (len(segs) - 1)
    all_v = [c for s in segs for _, c in s] + pres
    lo, hi = min(all_v), max(all_v)
    span = (hi - lo) or 0.01
    pad_v = span * 0.06
    lo, hi, span = lo - pad_v, hi + pad_v, (hi - lo + 2 * pad_v)

    def y(v):
        return PAD + (hi - v) / span * (H - 2 * PAD)

    # 每段的x起点
    xs = []
    cur = PAD
    for s in segs:
        xs.append(cur)
        cur += plot_w * len(s) / total_n + gap
    def x(seg_i, k):
        seg_w = plot_w * len(segs[seg_i]) / total_n
        return xs[seg_i] + (k / max(len(segs[seg_i]) - 1, 1)) * seg_w

    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" style="width:100%;height:auto">',
             f'<rect x="0" y="0" width="{W}" height="{H}" rx="10" fill="#fdf9ef"/>']
    # 昨收基准线 + 日期标注
    for si, d in enumerate(days):
        py = y(pres[si])
        seg_w = plot_w * len(segs[si]) / total_n
        parts.append(f'<line x1="{xs[si]:.1f}" y1="{py:.1f}" x2="{xs[si]+seg_w:.1f}" y2="{py:.1f}" stroke="#c9bfa8" stroke-dasharray="3 4"/>')
        parts.append(f'<text x="{xs[si]:.1f}" y="{H-4}" font-size="10.5" fill="#a09a8e">{_fmt(d)} 昨收{pres[si]:g}</text>')
        pts = ' '.join('%.1f,%.1f' % (x(si, k), y(c)) for k, (_, c) in enumerate(segs[si]))
        parts.append(f'<polyline points="{pts}" fill="none" stroke="#8a7a52" stroke-width="1.4"/>')
    if len(days) > 1:
        parts.append(f'<line x1="{xs[1]-gap/2:.1f}" y1="{PAD}" x2="{xs[1]-gap/2:.1f}" y2="{H-14}" stroke="#e5dcc6" stroke-dasharray="2 3"/>')

    def marker(kind, seg_i, hhmm, price, col):
        s = segs[seg_i]
        tt = int(hhmm or 0)
        best_k, best_d = 0, 1e9
        for k, (t, _) in enumerate(s):
            d = abs(int(t) - tt)
            if d <= best_d:
                best_d, best_k = d, k
        cx, cy = x(seg_i, best_k), y(price)
        if kind == 'b':
            parts.append(f'<path d="M{cx:.1f},{cy-4:.1f} L{cx-5:.1f},{cy+4:.1f} L{cx+5:.1f},{cy+4:.1f} Z" fill="{col}"/>')
        else:
            parts.append(f'<path d="M{cx:.1f},{cy+4:.1f} L{cx-5:.1f},{cy-4:.1f} L{cx+5:.1f},{cy-4:.1f} Z" fill="{col}"/>')

    bt = (r.get('buy_time') or '').replace(':', '')
    if len(bt) >= 4:
        marker('b', 0, bt[:4], r['buy_price'], '#c0392b')
    if sd and r.get('sell_price'):
        st = (r.get('sell_time') or '')
        # 交割单无卖出时间字段时, 定位到段内最接近卖出价的点
        si = days.index(sd)
        if st:
            marker('s', si, st.replace(':', '')[:4], r['sell_price'], '#1e8449')
        else:
            s = segs[si]
            k = min(range(len(s)), key=lambda i: abs(s[i][1] - r['sell_price']))
            parts.append(f'<path d="M{x(si,k):.1f},{y(r["sell_price"])+4:.1f} L{x(si,k)-5:.1f},{y(r["sell_price"])-4:.1f} L{x(si,k)+5:.1f},{y(r["sell_price"])-4:.1f} Z" fill="#1e8449"/>')
    parts.append(f'<text x="{W-PAD-2}" y="{PAD+10}" font-size="11" fill="#a09a8e" text-anchor="end">▲买 {r.get("buy_price","")}{" · ▼卖 "+str(r.get("sell_price")) if r.get("sell_price") else ""}</text>')
    parts.append('</svg>')
    return ''.join(parts)
