"""Read the existing queue only. No imports from the collector, no network, no state writes."""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import sqlite3
import sys

import os
ROOT = Path(os.environ.get('IG_ARCHIVE_ROOT',Path.cwd()/'ig-workspace')).expanduser().resolve()



def load(file):
    return json.loads(file.read_text(encoding='utf-8-sig'))


def digest(file):
    h = hashlib.sha256()
    with file.open('rb') as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b''):
            h.update(chunk)
    return h.hexdigest()


def need(ok, msg):
    if not ok:
        raise ValueError(msg)


def account_name(s):
    s = s.removeprefix('@') if hasattr(s, 'removeprefix') else (s[1:] if s.startswith('@') else s)
    s = s.lower()
    need(re.fullmatch(r'[a-z0-9_][a-z0-9_.]{0,29}', s) and not s.endswith('.'), 'invalid account')
    return s


def inspect(root, user, deep=False):
    user = account_name(user)
    d = root / 'data' / ('ig-' + user)
    database = d / 'archive.sqlite'
    need(database.is_file(), '未找到已有数据库，不创建：' + str(database))
    need(not any(Path(str(database)+ext).exists() for ext in ('-wal','-journal')), '数据库有活动日志，待采集程序退出后复核')
    con = sqlite3.connect(database.resolve().as_uri() + '?mode=ro', uri=True, timeout=2)
    con.row_factory = sqlite3.Row
    try:
        con.execute('PRAGMA query_only=ON')
        con.execute('BEGIN')
        rows = con.execute('SELECT pos,id,status,batch FROM posts ORDER BY pos').fetchall()
        assets = con.execute('SELECT batch,kind,aid,path,sha FROM assets JOIN posts USING(id)').fetchall()
        gaps = [r[0] for r in con.execute('SELECT id FROM deferred ORDER BY batch,id')]
        if deep:
            need(con.execute('pragma integrity_check').fetchone()[0]=='ok' and not con.execute('pragma foreign_key_check').fetchall(),'数据库异常')
    finally:
        con.close()
    need([r['pos'] for r in rows]==list(range(1,len(rows)+1)), '队列总序存在缺口')
    counts = Counter(r['status'] for r in rows)
    need(not set(counts)-{'done','legacy','remote','partial','pending'}, '无法识别的状态')
    batches = sorted({r['batch'] for r in rows if r['batch'] is not None})
    need(batches==list(range(1,len(batches)+1)), '批次不连续')
    need(all(r['status']=='pending' for r in rows if r['batch'] is None), '未分批记录状态异常')
    pending = [r for r in rows if r['status'] in ('pending','partial')]
    active = [r for r in pending if r['batch'] is not None]
    need(not active or {r['batch'] for r in active}=={batches[-1]}, '存在多个或旧的未完成批次')
    pool = active or pending[:20]
    b = (active[0]['batch'] if active else len(batches)+1) if pool else None
    checks = []
    photos = Counter(a['batch'] for a in assets if a['kind']=='image')
    videos = Counter(a['batch'] for a in assets if a['kind']=='video')
    if deep:
        for a in assets:
            if a['kind']!='image':
                continue
            base = (d/('batch-%02d'%a['batch'])).resolve()
            f = (base/a['path']).resolve()
            need(base in f.parents and digest(f)==a['sha'], '照片校验失败：'+a['aid'])
    need(not counts['legacy'],'旧版继承库请用原程序检查')
    summary = []
    for n in batches:
        group = [r for r in rows if r['batch']==n]
        need(1<=len(group)<=20, '批次大小异常')
        done = sum(r['status'] in ('done','legacy','remote') for r in group)
        report = d/('%s-%02d.verify.json'%(user,n))
        status = '未完成'
        if all(r['status']=='remote' for r in group):
            account=Path(__file__).resolve().parents[3]/'accounts'/user
            docs=load(account/'batches'/('%02d'%n)/'posts.json')
            need([(p['grid_position'],p['id']) for p in docs]==[(r['pos'],r['id']) for r in group],'历史索引不符')
            photos[n]=sum(p['image_count'] for p in docs)
            videos[n]=sum(p['video_count'] for p in docs)
            status='历史索引；未复验远端原件'
        elif all(r['status']=='legacy' for r in group):
            status = '继承'
        elif done==len(group):
            status = '待核验'
            if report.is_file():
                v = load(report)
                packages = v.get('packages') or [dict(zip=v.get('zip'), bytes=v.get('zip_size_bytes'),sha256=v.get('zip_sha256'))]
                ok = (v.get('account',user)==user and v.get('posts')==done and v.get('images')==photos[n]
                      and v.get('video_slots',v.get('video_positions'))==videos[n]
                      and v.get('scope',[group[0]['pos'],group[-1]['pos']])==[group[0]['pos'],group[-1]['pos']]
                      and not any(v.get(k) for k in ('missing_images','missing_photos','duplicate_ids','new_issues')))
                # Legacy reports may list a disposable reading copy. Only the original is required.
                stem = '%s-%02d'%(user,n)
                originals = [p for p in packages if p['zip'] != stem+'-read.zip']
                ok = ok and len(originals)==1 and originals[0]['zip']==stem+'.zip'
                if ok:
                    p = originals[0]
                    f = d/(stem+'.zip')
                    ok = f.is_file() and f.stat().st_size==p['bytes'] and (not deep or digest(f)==p['sha256'])
                if ok:
                    status = '有验收记录'
            if status=='待核验':
                checks.append('先核对第%d批译文、验收报告和交付包，不跨批'%n)
        summary.append(dict(batch=n,scope=[group[0]['pos'],group[-1]['pos']],complete=done,
                            photos=photos[n],video_slots=videos[n],delivery=status))
    ids = [r['id'] for r in pool]
    first = ids[0] if ids else None
    expected = dict(account=user,posts=dict(counts),next_batch=b,remaining_in_plan=len(ids),
                    planned_ids=ids,next_post=first,wait_for_manual_start=True)
    snap = load(d/'progress.json') if (d/'progress.json').is_file() else {}
    mismatch = [k for k,v in expected.items() if snap.get(k)!=v or k not in snap]
    if mismatch:
        checks.append('快照可能滞后，核实未在运行；以 SQLite 为准：'+','.join(mismatch))
    if b and not active and (d/('batch-%02d'%b)).exists():
        checks.append('未分配的批次目录已存在，先排查')
    need(set(gaps)<=set(ids), '待补项不在当前批次')
    return dict(root=str(root),account=user,mode='read-only',deep=deep,batches=summary,
                complete=counts['remote']+counts['legacy']+counts['done'],remaining=len(pending),
                next_batch=b,plan='resume' if active else 'new' if pool else 'empty',
                remaining_in_plan=len(ids),positions=[r['pos'] for r in pool],
                next_post=first,last_planned=ids[-1] if ids else None,
                deferred=gaps,review=checks,manual_start_only=True)


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--account',required=True)
    parser.add_argument('--root',type=Path,default=ROOT)
    parser.add_argument('--deep',action='store_true',help='also hash registered photos and original ZIPs')
    a=parser.parse_args()
    try:
        result=inspect(a.root.resolve(),a.account,a.deep)
        print(json.dumps(result,ensure_ascii=False,indent=2))
        sys.exit(2 if result['review'] else 0)
    except (OSError,ValueError,KeyError,IndexError,TypeError,sqlite3.Error) as e:
        sys.exit('停止复核：'+str(e))
