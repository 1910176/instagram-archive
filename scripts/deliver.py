"""Verify the original ZIP offline. Write only its report to a new staging folder."""
from pathlib import Path
import argparse, csv, hashlib, importlib.util, io, json, sqlite3, sys, zipfile
from datetime import datetime
from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parent))
from checkpoint import ROOT, account_name, digest, load, need


def get_module(path):
    spec = importlib.util.spec_from_file_location('archive_local', path)
    app = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(app)
    return app


def verify(file, posts, tr):
    with zipfile.ZipFile(file) as z:
        names = set(z.namelist())
        need(len(names)==len(z.namelist()) and z.testzip() is None, 'ZIP 重名或 CRC 失败')
        def read(name):
            return z.read(name).decode('utf-8-sig')
        docs = {}
        for key in ['posts','images','media']:
            docs[key] = [json.loads(line) for line in read(key+'.jsonl').split('\n') if line.strip()]
            tab = list(csv.DictReader(io.StringIO(read(key+'.csv'),newline='')))
            field = 'id' if key=='posts' else 'asset_id'
            need([x[field] for x in tab]==[x[field] for x in docs[key]],'CSV/JSONL 序号不符')
        need(docs['posts']==posts and json.loads(read('translations.json'))==tr,'图文索引')
        need(json.JSONDecoder().raw_decode(read('index.html').split('const posts=',1)[1])[0]==posts,'离线图册')
        ids, pics = [], []
        for p in posts:
            card = p['card_path']
            need(card in read('captions.md') and card in read('README.md') and
                 json.loads(read(Path(card).with_name('record.json').as_posix()))==p, '阅读卡')
            md = read(card)
            for m in p['media']:
                aid = m['asset_id']
                need(aid in md, '阅读卡缺号')
                ids.append(aid)
                if m['type']=='video':
                    continue
                pic = docs['images'][len(pics)]
                path = m['path']
                need(pic['relative_path']==path and pic['asset_id']==aid and pic['sha256']==m['sha256'],'图片索引')
                data = z.read(path)
                need(hashlib.sha256(data).hexdigest()==m['sha256'],'包内图片哈希')
                with Image.open(io.BytesIO(data)) as im:
                    im.load()
                    need(im.size==(m['width'],m['height']),'尺寸')
                pics.append(path)
        need(len(ids)==len(set(ids)) and ids==[m['asset_id'] for m in docs['media']], '页位冲突')
        need(len(pics)==len(docs['images'])==len(set(pics)) and set(pics)=={x for x in names if '/media/' in x},'照片数量')
        return dict(zip=file.name,bytes=file.stat().st_size,sha256=digest(file),photos=len(pics),pages=len(ids),files=len(names))


def build(user, batch, stage):
    d = ROOT/'data'/('ig-'+user)
    base = d/f'batch-{batch:02}'
    name = f'{user}-{batch:02}'
    need(ROOT.resolve() not in stage.parents and not stage.exists(),'请指定库外全新暂存目录')
    app = get_module(Path(__file__).resolve().with_name('archive.py'))
    db = sqlite3.connect((d/'archive.sqlite').as_uri()+'?mode=ro',uri=True)
    try:
        db.execute('BEGIN')
        rows = db.execute('SELECT id,pos,status,meta FROM posts WHERE batch=? ORDER BY pos',(batch,)).fetchall()
        need(0<len(rows)<=20 and all(x[2]=='done' for x in rows),'未完成或非可交付批次')
        need(not db.execute('SELECT 1 FROM deferred WHERE batch=?',(batch,)).fetchone(),'还有待补帖')
        assets = db.execute('SELECT aid,a.id,seq,kind,path,sha FROM assets a JOIN posts USING(id) WHERE batch=? ORDER BY pos,seq',(batch,)).fetchall()
    finally:
        db.close()
    raw = [json.loads(x[3]) for x in rows]
    tr = load(base/'translations.json')
    note = base/'记录'/'译注.json'
    notes = load(note) if note.exists() else {}
    need(set(tr)=={p['id'] for p in raw if p['text_original']} and all(isinstance(t,str) and t.strip() for t in tr.values()),'请先完成配文校译')
    order = []
    for row,p in zip(rows,raw):
        need((p['id'],p['grid_position'])==row[:2] and len(p['media'])==p['media_expected'] and p['published_at'].endswith('Z'),'原帖有误')
        need(p['source_url']==app.cleanurl(p['source_url'])[1] and '@'+user in [p['author']]+p['collaborators'],'链接或作者不符')
        need(p['card_path']==f"posts/instagram/{p['published_at'][:4]}/{p['id']}/post.md",'阅读卡路径')
        for j,m in enumerate(p['media'],1):
            need(m['sequence']==j and m['asset_id']==f"IG-{p['id']}-{j:02}",'页序冲突')
            need((m['type']=='video' and not m['path']) or (m['type']=='image' and m['path']),'缺图或未知类型')
            if m['type']=='image':
                need(digest(app.local(base,m['path']))==m['sha256'],'本地照片与原始哈希不同：'+m['asset_id'])
            order.append((m['asset_id'],p['id'],j,m['type'],m['path'],m.get('sha256')))
    need(order==assets,'SQLite 索引不符')
    hq = d/(name+'.zip')
    package = verify(hq,load_posts(base,raw,tr,notes),tr)
    stamp = datetime.now().astimezone()
    report = dict(verified_at=stamp.isoformat(timespec='seconds'),account=user,scope=[rows[0][1],rows[-1][1]],
                  posts=len(rows),images=package['photos'],video_slots=sum(x[3]=='video' for x in order),
                  video_files=0,media_positions=len(order),translated=len(tr),verification_scope='original_only',
                  missing_photos=0,duplicate_ids=0,packages=[package],wait_for_manual_start=True)
    log = base/'记录'/'运行日志.txt'
    if log.exists():
        start = datetime.fromisoformat(log.read_text(encoding='utf-8-sig').split()[0])
        report.update(first_log=start.isoformat(),elapsed_including_pauses_seconds=int((stamp-start).total_seconds()))
    stage.mkdir(parents=True, exist_ok=False)
    with (stage/(name+'.verify.json')).open('x',encoding='utf8') as f:
        json.dump(report,f,ensure_ascii=False,indent=2)
    print(json.dumps(report,ensure_ascii=False))


def load_posts(base,raw,tr,notes):
    docs = [json.loads(s) for s in (base/'posts.jsonl').read_text(encoding='utf-8-sig').split('\n') if s.strip()]
    need(len(docs)==len(raw),'帖数有误')
    for a,b in zip(raw,docs):
        for k in ('id','grid_position','source_url','published_at','text_original','media','card_path','author','collaborators','music','location'):
            need(a.get(k)==b.get(k),'原帖信息不符：'+k)
        need(b['text_zh']==tr.get(a['id']) and b.get('language_note')==notes.get(a['id']),'需先导出校译版')
    return docs


if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('batch',type=int)
    ap.add_argument('--account',required=True)
    ap.add_argument('--stage',type=Path,required=True)
    args=ap.parse_args()
    build(account_name(args.account),args.batch,args.stage.resolve())
