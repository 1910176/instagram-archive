#!/usr/bin/env python3
"""Archive package preflight, local checkpoint and one-use Notion upload transport."""
import argparse, base64, csv, datetime as dt, hashlib, json, mimetypes, os, re
import shutil, stat, subprocess, sys, tempfile, time, zipfile
from pathlib import Path, PurePosixPath
from urllib.parse import urlsplit, parse_qs

def require(ok, msg):
    if not ok:
        raise ValueError(msg)

def digest(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        for piece in iter(lambda: f.read(1<<20), b''):
            h.update(piece)
    return h.hexdigest()

def write(path, obj):
    with tempfile.NamedTemporaryFile(mode='w', encoding='utf-8', dir=path.parent,
                                     delete=False) as tmp:
        json.dump(obj, tmp, ensure_ascii=False, separators=(',', ':'))
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)

def read(path):
    return json.loads(path.read_text(encoding='utf-8-sig'))

def safe(name):
    require(isinstance(name,str) and name and not name.startswith(('/', '\\'))
            and not re.search(r'[\\:\x00-\x1f]',name)
            and '..' not in PurePosixPath(name).parts, 'unsafe path')
    return name

def stamp(p):
    t = dt.datetime.fromisoformat(p['published_at'].replace('Z','+00:00'))
    require(t.tzinfo is not None, 'need timezone '+p['id'])
    if p.get('published_raw') is not None:
        require(int(t.timestamp()) == int(p['published_raw']), 'UTC conflict '+p['id'])
    return t.astimezone(dt.timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')

def ig(url, code, pos=None):
    u=urlsplit(url)
    require(u.scheme=='https' and u.netloc in ('www.instagram.com','instagram.com')
            and re.fullmatch(r'/(?:[a-zA-Z0-9_.]+/)?(?:p|reel|tv)/'+re.escape(code)+r'/?',u.path)
            and not re.search(r'[\s<>"()]',url),'Instagram URL conflict '+code)
    q=parse_qs(u.query)
    if pos and 'img_index' in q:
        require(q['img_index']==[str(pos)], 'img_index conflict '+code)
    return url

def desc(f):
    return dict(name=f.name, size=f.stat().st_size, sha=digest(f),
                mime=mimetypes.guess_type(f.name)[0] or 'application/octet-stream')

def large_image(f, limit):
    require(shutil.which('magick'), 'need ImageMagick magick')
    from PIL import Image
    with Image.open(f) as im:
        require(getattr(im,'n_frames',1)==1 and 'A' not in im.getbands() and 'transparency' not in im.info,
                'transparent or animated image: review separately '+f.name)
    folder=f.parent
    def cmd(*args):
        subprocess.run(args, cwd=folder, check=True, stdout=subprocess.DEVNULL,env={**os.environ,'TZ':'UTC'},timeout=150)
    g=f.with_name(f.stem+'-read.jpg')
    for q in (95,93,91,89,88,87,86,84,82,78,74,68,60,50):
        cmd('magick', f.name, '-sampling-factor','4:2:0','-quality',str(q),g.name)
        if g.stat().st_size<=limit:
            break
    require(g.stat().st_size<=limit, 'cannot make reading copy '+f.name)
    from PIL import Image
    with Image.open(f) as im, Image.open(g) as copy:
        require(copy.size==im.size, 'copy dimensions')
        copy.verify()
    return [desc(g)]

def prepare(args,w):
    from PIL import Image
    require(re.fullmatch(r'[A-Za-z][A-Za-z0-9_]*-\d{2,}',args.batch) and int(args.batch.split("-")[-1])>0, 'batch PREFIX-NN')
    require(args.start>0 and 1<=args.limit<=5, 'start >=1, limit 1..5 MiB')
    src=Path(args.archive)
    ident=dict(policy='external-originals-v2',batch=args.batch,start=args.start,archive=digest(src),limit=args.limit*1048576)
    if (w/'manifest.json').exists():
        old=read(w/'manifest.json')
        require(all(old.get(k)==v for k,v in ident.items()), 'legacy state or different input: keep old directory, prepare in a fresh directory and reconcile with Notion')
        for r in old['rows']:
            for a in r['files']:
                require(digest(w/'files'/a['name'])==a['sha'],'staging changed, prepare in fresh directory')
        return old['summary']
    require(not w.exists() or not any(w.iterdir()),'use a fresh work directory')
    w.mkdir(parents=True,exist_ok=True)
    files=w/'files'
    files.mkdir()
    with zipfile.ZipFile(src) as z:
        names=set()
        for i in z.infolist():
            name=safe(i.filename)
            require(name not in names and not stat.S_ISLNK(i.external_attr>>16), 'duplicate or symlink '+name)
            names.add(name)
        require(sum(i.file_size for i in z.infolist())<shutil.disk_usage(w).free, 'insufficient disk')
        roots=[s[:-len('posts.jsonl')] for s in names if PurePosixPath(s).name=='posts.jsonl']
        require(len(roots)==1, 'need exactly one posts.jsonl')
        root=roots[0]
        def load(name,lines=False):
            if root+name not in names:
                return None
            data=z.read(root+safe(name)).decode('utf-8-sig')
            return [json.loads(t) for t in data.splitlines() if t.strip()] if lines else json.loads(data)
        posts=load('posts.jsonl',True)
        require(posts,'empty posts')
        notes={}
        if root+'captions.md' in names:
            for s in re.split(r'(?m)^## ',z.read(root+'captions.md').decode('utf-8-sig'))[1:]:
                code=re.search(r'\[([\w-]+)\]\(',s.splitlines()[0])
                if code and '译注：' in s:
                    notes[code[1]]=s.split('译注：',1)[1].strip()
        zh=load('translations.json') or {}
        indexes={}
        for key in ('media','images'):
            data=load(key+'.jsonl',True)
            if data is not None:
                indexes[key]={t['asset_id']:t for t in data}
                require(len(indexes[key])==len(data),'duplicate '+key)
        rows=[]; seen=set(); used=set(); warnings=[]; main=[]
        times=[stamp(p) for p in posts]
        require(times==sorted(times,reverse=True),'post order not UTC descending, reconcile before assigning numbers')
        for k,p in enumerate(posts):
            code=p['id']
            require(re.fullmatch('[A-Za-z0-9_-]+',code) and code not in seen,'duplicate or invalid post '+code)
            seen.add(code)
            require(p.get('platform','Instagram').lower()=='instagram','unexpected platform')
            if p.get('grid_position') not in (None,k+args.start):
                warnings.append('grid_position differs from agreed start '+code)
            if p.get('card_path'):
                rec=load(str(PurePosixPath(safe(p['card_path'])).with_name('record.json')))
                if rec:
                    require(all(rec.get(f)==p.get(f) for f in ('id','published_at','text_original','media')), 'record conflict '+code)
            original=p.get('text_original') or ''
            translation=p.get('text_zh') or zh.get(code) or ''
            require(not zh.get(code) or zh[code]==translation,'translation conflict '+code)
            if original and not translation:
                warnings.append('missing translation '+code)
            ms=p['media']
            require(0<len(ms)<100 and len(ms)==p.get('media_expected',len(ms)), 'incomplete carousel '+code)
            post=dict(id=code,utc=times[k],url=ig(p['source_url'],code),original=original,zh=translation,
                      note=p.get('translation_note') or notes.get(code,''),count=len(ms),
                      extra={a:p[a] for a in ('author','collaborators','music','location') if p.get(a)})
            main.append(post)
            for seq,m in enumerate(ms,1):
                aid=f'IG-{code}-{seq:02d}'
                require(m['sequence']==seq and m.get('asset_id',aid)==aid,'position mismatch '+aid)
                path=m.get('path') or m.get('relative_path') or m.get('cover_path')
                require(not (m.get('cover_path') and path!=m['cover_path']), 'video plus cover must be reviewed '+aid)
                kind=m['type']
                require(kind in ('image','photo','video','cover','video_cover'),'unknown type '+aid)
                ext=PurePosixPath(path).suffix.lower() if path else ''
                pic=ext in ('.jpg','.jpeg','.png','.webp')
                if kind in ('image','photo'):
                    require(pic,'missing or unsupported photo '+aid)
                    typ='照片'
                elif not path:
                    typ='缺视频'
                elif pic:
                    require(kind in ('cover','video_cover') or m.get('cover_path')==path or m.get('status') in ('cover_only','video_cover'), 'ambiguous cover '+aid)
                    typ='仅封面'
                else:
                    require(kind=='video' and ext in ('.mp4','.mov','.webm'), 'unknown video '+aid)
                    typ='完整视频'
                for key,idx in indexes.items():
                    if key=='images' and typ!='照片' and aid not in idx:
                        continue
                    require(aid in idx,'missing '+key+' '+aid)
                    t=idx.pop(aid)
                    for a,b in dict(post_id=code,sequence=seq,caption=original,published_at=p['published_at'],
                                   type=kind,source_url=m.get('source_url'),path=m.get('path'),sha256=m.get('sha256')).items():
                        if a in t and b is not None:
                            require(t[a]==b,key+' '+a+' conflict '+aid)
                    if t.get('relative_path') and path:
                        require(t['relative_path']==path,'relative path '+aid)
                url=m.get('source_url') or post['url']
                if len(ms)>1 and 'img_index' not in parse_qs(urlsplit(url).query):
                    url=post['url'].split('?')[0]+f'?img_index={seq}'
                row=dict(id=aid,post=k,seq=seq,short=f'{args.batch.split("-")[-1]}-{k+1:02d}.{seq:02d}',
                         order=(args.start+k)*100+seq,kind=typ,url=ig(url,code,seq),path=path or '',files=[])
                if path:
                    source=root+safe(path)
                    require(source in names,'file absent '+aid)
                    used.add(source)
                    f=files/(aid+ext)
                    with z.open(source) as i,f.open('wb') as o:
                        shutil.copyfileobj(i,o)
                    info=desc(f)
                    require(info['size']>0 and (not m.get('sha256') or info['sha']==m['sha256'].lower()), 'hash mismatch '+aid)
                    if not m.get('sha256'):
                        warnings.append('no source checksum '+aid)
                    row.update(sha=info['sha'],size=info['size'])
                    if not pic:
                        require(shutil.which('ffprobe'),'ffprobe required for full video '+aid)
                        probe=subprocess.run(['ffprobe','-v','error','-protocol_whitelist','file','-select_streams','v:0','-show_entries','stream=codec_name','-of','csv=p=0',str(f)],capture_output=True,timeout=30)
                        require(probe.returncode==0 and probe.stdout.strip(),'cannot verify video stream '+aid)
                    if pic:
                        with Image.open(f) as im:
                            require(im.size==(m.get('width',im.width),m.get('height',im.height)), 'dimensions '+aid)
                            row['dims']=' × '.join(map(str,im.size))
                            im.verify()
                        with Image.open(f) as im:
                            im.load()
                    if info['size']>ident['limit']:
                        require(pic, 'oversized video needs separate handling '+aid)
                        row['readingCopy']=True
                        row['files']=large_image(f,ident['limit'])
                    else:
                        row['files']=[info]
                rows.append(row)
            for field,num in [('image_count',sum(r['kind']=='照片' for r in rows[-len(ms):])),
                              ('video_count',sum(r['kind']!='照片' for r in rows[-len(ms):]))]:
                require(p.get(field,num)==num,field+' mismatch '+code)
        require(not any(indexes.values()), 'unmatched rows in indexes')
        extra=[s for s in names-used if re.search(r'(?i)\.(?:jpeg|jpg|png|webp|heic|gif|mp4|mov|webm|m4v|avif)$',s) and not s.startswith('__MACOSX/')]
        require(not extra,'unmapped media '+str(extra[:5]))
    summary=dict(batch=args.batch,posts=len(posts),positions=len(rows),
                 counts={k:sum(r['kind']==k for r in rows) for k in ['照片','完整视频','仅封面','缺视频']},
                 large=[r['id'] for r in rows if r.get('readingCopy')],warnings=warnings)
    write(w/'manifest.json',dict(**ident,posts=main,rows=rows,summary=summary))
    return summary

def send(w, obj):
    # Accept only a connector ticket over stdin. No redirect, credentials, or raw HTTP body in logs.
    name=obj['name']
    m=read(w/'manifest.json')
    require(m.get('policy')=='external-originals-v2','legacy state: do not upload')
    row=next(r for r in m['rows'] if any(f['name']==name for f in r['files']))
    require(len(row['files'])==1 and not name.lower().endswith('.zip'),'no archive attachments')
    item=row['files'][0]
    require(item['size']<=m['limit'] and (not row.get('readingCopy') or name==row['id']+'-read.jpg'),'invalid payload')
    f=w/'files'/name
    require(digest(f)==item['sha'],'changed bytes')
    t=obj['ticket']; u=urlsplit(t['upload_url'])
    require(u.scheme=='https' and u.netloc=='api.notion.com' and t['filename']==name
            and t.get('upload_method','POST')=='POST' and t.get('upload_form_field','file')=='file','ticket origin/filename')
    headers=[]
    for k,v in t['upload_headers'].items():
        require(re.fullmatch('[A-Za-z0-9_-]+',k) and not re.search(r'[\r\n]',v),'invalid header')
        headers.append(k+': '+v)
    require(headers,'missing upload headers')
    cmd=['curl','-q','-sS','--max-time','120','--proto','=https','--header','@-',
         '--form','file=@'+name+';type='+item['mime'],'--url',t['upload_url']]
    response=subprocess.run(cmd,cwd=f.parent,input=('\n'.join(headers)+'\n').encode(),capture_output=True)
    require(response.returncode==0,'transfer interrupted or unknown result')
    try:
        out=json.loads(response.stdout)
    except ValueError:
        raise ValueError('no upload receipt')
    require(out.get('status')=='uploaded' and out.get('file_upload_id')==t['file_upload_id']
            and out.get('content_length')==item['size'] and out.get('markdown_source')=='file-upload://'+t['file_upload_id'],
            'upload rejected or incomplete, check workspace limit')
    rec=dict(id=out['file_upload_id'],source=out['markdown_source'],sha=item['sha'],
             uploaded=dt.datetime.now(dt.timezone.utc).isoformat(),expires=t.get('expires_at'))
    write(w/'receipts'/(name+'.json'),rec)
    return rec

def export(w):
    m=read(w/'manifest.json')
    out=w/(m['batch']+'.csv')
    temp=out.with_suffix('.tmp')
    with temp.open('w',encoding='utf-8-sig',newline='') as f:
        c=csv.writer(f)
        c.writerow(['编号','短编号','顺序','类型','文件','原图 SHA-256','Notion 页面 ID','状态','失败原因','正文回读','附件','上传回执 ID','原始文件名','原始尺寸','原始字节数','上传版本','上传文件 SHA-256','上传字节数'])
        for r in m['rows']:
            state=w/'states'/(r['id']+'.json')
            d=read(state) if state.exists() else {}
            ids=[read(w/'receipts'/(a['name']+'.json'))['id'] for a in r['files'] if (w/'receipts'/(a['name']+'.json')).exists()]
            values=[r['id'],r['short'],r['order'],r['kind'],r['path'],r.get('sha',''),d.get('page',''),
                    d.get('status','待恢复' if ids else '待处理'),d.get('error',''),d.get('sample',''),
                    ' | '.join(a['name'] for a in r['files']),' | '.join(ids),
                    PurePosixPath(r['path']).name,r.get('dims',''),r.get('size',''),
                    '阅读副本' if r.get('readingCopy') else ('原件' if r['files'] else '无文件'),
                    r['files'][0]['sha'] if r['files'] else '',r['files'][0]['size'] if r['files'] else '']
            c.writerow(["'"+v if isinstance(v,str) and re.match(r'^[=+@\-\t\r]',v) else v for v in values])
    os.replace(temp,out)
    return str(out)

def main():
    os.umask(0o077)
    os.environ['TZ']='UTC'
    if hasattr(time,'tzset'):
        time.tzset()
    parser=argparse.ArgumentParser()
    parser.add_argument('command',choices=['prepare','export','send','checkpoint','snapshot','part','baseline'])
    parser.add_argument('work',type=Path)
    parser.add_argument('--archive')
    parser.add_argument('--batch')
    parser.add_argument('--start',type=int)
    parser.add_argument('--limit',type=int,default=5)
    args=parser.parse_args()
    w=args.work.resolve()
    op=args.command
    if op=='prepare':
        require(args.archive and args.batch and args.start,'need --archive --batch --start')
        return prepare(args,w)
    m=read(w/'manifest.json')
    for folder in ('states','receipts'):
        (w/folder).mkdir(exist_ok=True)
    if op=='export':
        return export(w)
    obj=json.load(sys.stdin)
    if op=='send':
        return send(w,obj)
    if op=='baseline':
        base=w/'baseline.json'
        if not base.exists():
            write(base,dict(archive=m['archive'],items={}))
        b=read(base)
        require(b['archive']==m['archive'],'baseline archive changed')
        for a in obj['rows']:
            require(len(a)==5 and a[0],'invalid baseline row')
            current=[a[1],a[2],a[3],hashlib.sha256(a[4].encode()).hexdigest()]
            require(b['items'].get(a[0],current)==current,'baseline mismatch '+a[0])
            if not b.get('complete'):
                b['items'][a[0]]=current
        if obj['end']:
            require(len(b['items'])==obj['count'],'incomplete baseline')
            b['complete']=True
        write(base,b)
        return len(b['items'])
    if op=='checkpoint':
        keys={r['id'] for r in m['rows']}
        for item in obj:
            require(item['id'] in keys,'unknown id')
            path=w/'states'/(item['id']+'.json')
            old=read(path) if path.exists() else {}
            old.update({k:v for k,v in item.items() if k in ('page','status','error','sample','id')})
            write(path,old)
        return True
    if op=='snapshot':
        result={k:v for k,v in m.items() if k!='rows'}
        result['total']=len(m['rows'])
        result['rows']=m['rows'][obj['offset']:obj['offset']+40]
        for row in result['rows']:
            path=w/'states'/(row['id']+'.json')
            row['state']=read(path) if path.exists() else {}
            for f in row['files']:
                receipt=w/'receipts'/(f['name']+'.json')
                if receipt.exists():
                    f['receipt']=read(receipt)
        if obj['offset']:
            return {'rows':result['rows']}
        return result
    if op=='part':
        name=obj['name']
        require(any(a['name']==name for r in m['rows'] for a in r['files']),'unknown file')
        with (w/'files'/name).open('rb') as f:
            f.seek(int(obj['offset']))
            return base64.b64encode(f.read(450000)).decode()

if __name__=='__main__':
    try:
        print(json.dumps(main(),ensure_ascii=False,separators=(',',':')))
    except Exception as exc:
        print('Import:',str(exc)[:400],file=sys.stderr)
        sys.exit(1)
