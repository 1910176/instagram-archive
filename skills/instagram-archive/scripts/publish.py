"""Publish verified @thv batches to public GitHub Releases. Never starts collection."""
from pathlib import Path
import tempfile, shutil
import sys,subprocess,json,hashlib,sqlite3,zipfile,argparse,os,re
ROOT=Path(__file__).resolve().parents[3]
STATE=ROOT/'accounts/thv'
REPO='1910176/visual-archive-search'
REMOTE='https://github.com/'+REPO+'.git'
def need(x,message):
    if not x:raise ValueError(message)
def run(*cmd):
    return subprocess.check_output(cmd,cwd=ROOT,encoding='utf8',env=dict(os.environ,GH_HOST='github.com',GH_PROMPT_DISABLED='1',GIT_TERMINAL_PROMPT='0')).strip()
def gh(*args):return run('gh',*args)
def api(path,*args):return json.loads(gh('api','repos/'+REPO+path,*args))
def require_public():
    info=api('')
    need(info.get('id')==1516857758 and info.get('full_name')==REPO,
         'Unexpected repository identity')
    need(info.get('private') is False and info.get('visibility')=='public'
         and (info.get('permissions') or {}).get('push') is True,
         'Public repository or write access not confirmed')
def digest(path):
    with path.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()
def load(f):return json.loads(f.read_text('utf-8-sig'))
def save(path,data):
    path.parent.mkdir(parents=True,exist_ok=True)
    text=json.dumps(data,ensure_ascii=False,indent=2)+'\n'
    need(not re.search(r'(?i)sessionid=|csrftoken=|access_token=|C:\\\\Users|authorization: bearer',text),'Privacy review needed')
    path.write_text(text,encoding='utf8',newline='\n')
def batch_files(d,n,first):
    tag=f'thv-{n:02}'
    z=first if n==1 else d/(tag+'.zip')
    need(z and z.is_file() and z.name==tag+'.zip' and not z.is_symlink(),'missing original ZIP')
    result=[z]
    if n!=1:
        f=d/(tag+'.verify.json')
        v=load(f)
        entries=v.get('packages') or [dict(zip=v['zip'],bytes=v['zip_size_bytes'],sha256=v['zip_sha256'])]
        p=[x for x in entries if x['zip']==z.name]
        need(len(p)==1 and p[0]['bytes']==z.stat().st_size and p[0]['sha256']==digest(z),'verification hash mismatch')
        need(v.get('account','thv')=='thv' and not any(v.get(k) for k in ['missing_photos','duplicate_ids','new_issues','missing_images']),'review report')
        need(not f.is_symlink() and (n<=5 or v.get('verification_scope')=='original_only'),'original reports only')
        result.append(f)
    return result
def snapshot(d,n,first,stage):
    need(not any((d/('archive.sqlite'+s)).exists() for s in ['-wal','-journal']),'active DB')
    db=sqlite3.connect((d/'archive.sqlite').as_uri()+'?mode=ro',uri=True)
    db.row_factory=sqlite3.Row
    rows=db.execute('select pos,id,url,status,batch from posts order by pos').fetchall()
    need(not db.execute('select 1 from deferred').fetchone(),'unresolved posts')
    db.close()
    need(rows and max((x['batch'] or 0) for x in rows)==n,'must publish through latest completed batch')
    queue=[];done=[];pending=[]
    for i,r in enumerate(rows,1):
        need(r['pos']==i and re.fullmatch('[a-zA-Z0-9_-]+',r['id']) and r['url'] in [f"https://www.instagram.com/{k}/{r['id']}/" for k in ('p','reel','thv/p','thv/reel')],'invalid queue')
        queue.append(dict(position=i,shortcode=r['id'],url=r['url']))
        if r['batch']:
            need(not pending and r['status'] in ('done','legacy','remote'),'incomplete batch')
            done.append(dict(position=i,shortcode=r['id'],batch=r['batch']))
        else:
            need(r['status']=='pending','invalid pending row')
            pending.append(r['id'])
    if (STATE/'completed.json').exists():
        old=load(STATE/'completed.json')
        need(old==done[:len(old)],'history divergence')
        oldq=load(STATE/'queue.json')
        # restore() normalizes /thv/p/ID/ to /p/ID/. Keep published URLs unchanged.
        def canonical(row):
            return {**row, 'url':row['url'].replace(
                'https://www.instagram.com/thv/', 'https://www.instagram.com/', 1)}
        need([canonical(r) for r in oldq]==[canonical(r) for r in queue[:len(oldq)]],
             'queue divergence')
        queue[:len(oldq)]=oldq
    start=1 if first else n
    for b in range(start,n+1):
        assets=batch_files(d,b,first)
        with zipfile.ZipFile(assets[0]) as z:
            need(z.testzip() is None,'bad CRC')
            docs=[json.loads(line) for line in z.read('posts.jsonl').decode('utf-8-sig').splitlines() if line.strip()]
            need([p['id'] for p in docs]==[i['shortcode'] for i in done if i['batch']==b] and 1<=len(docs)<=20,'archive order mismatch')
            for p in docs:
                need(p['grid_position']==rows[p['grid_position']-1]['pos'] and p['id']==rows[p['grid_position']-1]['id'],'position mismatch')
            if b>1:need(load(assets[1])['posts']==len(docs),'report count mismatch')
        folder=stage/'batches'/f'{b:02}'
        save(folder/'posts.json',[{k:p.get(k) for k in ('grid_position','id','source_url','published_at','image_count','video_count','text_original','text_zh')} for p in docs])
        save(folder/'assets.json',[dict(name=f.name,bytes=f.stat().st_size,sha256=digest(f)) for f in assets])
        print('Verified',b,len(docs),flush=True)
    save(stage/'queue.json',queue);save(stage/'completed.json',done)
    save(stage/'progress.json',dict(account='thv',total=len(queue),complete=len(done),remaining=len(pending),completed_batch=n,next_batch=n+1 if pending else None,planned_ids=pending[:20],manual_start_only=True))
def publish(b,assets,stage):
    require_public()
    tag=f'thv-{b:02}'
    meta=load(stage/'batches'/f'{b:02}'/'assets.json')
    need(meta==[dict(name=f.name,bytes=f.stat().st_size,sha256=digest(f)) for f in assets],'changed assets')
    releases=json.loads(gh('api','--paginate','--slurp','repos/'+REPO+'/releases?per_page=100'))
    found=[r for page in releases for r in page if r['tag_name']==tag]
    need(len(found)<=1,'duplicate tag')
    if not found:
        require_public()
        r=api('/releases','-X','POST','-f','tag_name='+tag,'-f','name='+tag,'-F','draft=true','-f','target_commitish=main')
    else:r=found[0]
    endpoint='/releases/'+str(r['id'])
    def verify(r):
        current={a['name']:a for a in r['assets']}
        need(set(current)<={x['name'] for x in meta},'unexpected assets')
        for item in meta:
            if item['name'] in current:
                a=current[item['name']]
                need(a['state']=='uploaded' and a['size']==item['bytes'] and a.get('digest')=='sha256:'+item['sha256'],'remote digest mismatch; never overwrite')
        return current
    current=verify(r)
    for f in assets:
        if f.name not in current:
            need(r['draft'],'published release missing asset')
            require_public()
            gh('release','upload',tag,str(f),'-R',REPO)
    r=api(endpoint)
    need(len(verify(r))==len(meta),'incomplete upload')
    if r['draft']:
        require_public()
        r=api(endpoint,'-X','PATCH','-F','draft=false')
    need(not r['draft'] and len(verify(r))==len(meta),'publication failed')
    print('Verified release:',r['html_url'],flush=True)
def sync(n,stage):
    require_public()
    paths=[]
    for item in sorted(stage.rglob('*.json')):
        dest=STATE/item.relative_to(stage)
        need(not dest.is_symlink() and STATE.resolve() in dest.resolve().parents,'invalid output path')
        dest.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(item,dest)
        paths.append(str(dest.relative_to(ROOT)))
    need(run('git','branch','--show-current')=='main' and not run('git','diff','--cached','--name-only'),'main with clean index required')
    run('git','add','--',*paths)
    if run('git','diff','--cached','--name-only'):
        run('git','commit','-m',f'Archive @thv through batch {n:02}', '--',*paths)
    run('git','-c','credential.helper=','-c','credential.helper=!gh auth git-credential','push',REMOTE,'HEAD:refs/heads/main')
    need(api('/commits/main')['sha']==run('git','rev-parse','HEAD'),'remote commit mismatch')
if __name__=='__main__':
    ap=argparse.ArgumentParser()
    ap.add_argument('batch',type=int)
    ap.add_argument('--data',type=Path,required=True)
    ap.add_argument('--first',type=Path,help='offline reconstruction of legacy batches 1–5 only')
    ap.add_argument('--publish',action='store_true',help='Publish original ZIP, verification report and recovery index publicly to '+REPO)
    args=ap.parse_args()
    d=args.data.resolve();n=args.batch
    need(d.name=='ig-thv' and ((n==5 and args.first) or (n>=6 and not args.first)),'unexpected scope')
    first=args.first.resolve() if args.first else None
    if args.publish:
        need(not first and n==load(STATE/'progress.json')['completed_batch']+1,
             'Only the next new batch can be published')
        need(d.parent.name=='data','expected IG_ARCHIVE_ROOT/data/ig-thv')
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from checkpoint import inspect
        report=inspect(d.parent.parent,'thv',True)
        need(not report['review'] and not report['deferred'] and report['batches'][-1]['batch']==n
             and report['batches'][-1]['delivery']=='有验收记录','batch not ready for release')
        require_public()
        need(run('git','branch','--show-current')=='main','publish from main only')
        need(not (STATE/'batches'/f'{n:02}').exists(),'new batch directory already exists')
        need(not run('git','status','--porcelain','--untracked-files=no'),'commit or review outstanding changes first')
        need(api('/commits/main')['sha']==run('git','rev-parse','HEAD'),'sync main first')
    with tempfile.TemporaryDirectory() as folder:
        stage=Path(folder)
        snapshot(d,n,first,stage)
        if args.publish:
            publish(n,batch_files(d,n,first),stage)
            sync(n,stage)
