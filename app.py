# -*- coding: utf-8 -*-
"""本地 Web: 上传交割单 → 评审报告。仅监听本机, 数据不出电脑。"""
import datetime
import os
import tempfile

from flask import Flask, render_template, request
from werkzeug.utils import secure_filename

from trade_review import analyze_file

app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = 20 * 1024 * 1024


@app.route('/')
def index():
    return render_template('index.html')


@app.route('/upload', methods=['POST'])
def upload():
    f = request.files.get('file')
    if not f or not f.filename:
        return render_template('index.html', error='请选择交割单文件(csv/xlsx)')
    ext = f.filename.rsplit('.', 1)[-1].lower()
    if ext not in ('csv', 'xlsx', 'xls'):
        return render_template('index.html', error='仅支持 csv / xlsx')
    fd, path = tempfile.mkstemp(suffix='.' + ext, prefix='jgd_')
    f.save(path)
    try:
        result = analyze_file(path)
    except Exception as e:
        result = None
        error = '解析失败: %s' % e
    finally:
        os.remove(path)          # 隐私: 解析完立即删除上传文件
    if not result:
        return render_template('index.html', error=locals().get('error', '未解析出成交记录, 请确认是交割单/成交记录导出'))
    return render_template('report.html', r=result, now=datetime.datetime.now().strftime('%Y-%m-%d %H:%M'))


@app.route('/api/analyze', methods=['POST'])
def api_analyze():
    f = request.files.get('file')
    if not f:
        return {'error': 'no file'}, 400
    fd, path = tempfile.mkstemp(suffix='.csv', prefix='jgd_')
    f.save(path)
    try:
        result = analyze_file(path)
    except Exception as e:
        result = None
        err = str(e)
    finally:
        os.remove(path)
    if not result:
        return {'error': locals().get('err', 'no fills parsed')}, 400
    return {'range': result['range'], 'agg': result['agg'], 'rounds': result['rounds']}


if __name__ == '__main__':
    # 只绑本机回环——交割单是敏感数据, 不要暴露到局域网/公网
    app.run(host='127.0.0.1', port=5010, debug=False)
