"""Manual archive. Only the separate discover command reads a public profile."""
from pathlib import Path
from contextlib import contextmanager
from urllib.parse import urlsplit
from html import escape
from datetime import datetime, timezone
from types import SimpleNamespace
import argparse, sqlite3, json, csv, hashlib, re, os, sys, time, zipfile, io

HERE=Path(os.environ.get('IG_ARCHIVE_ROOT',Path.cwd()/'ig-workspace')).expanduser().resolve()
def require(test,msg):
    if not test: raise ValueError(msg)
def now(): return datetime.now().astimezone().isoformat(timespec='seconds')
def sha(path):
    with path.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def js(x):return json.dumps(x,ensure_ascii=False)
def rows(path):
    return [json.loads(x) for x in path.read_text('utf-8-sig').splitlines() if x.strip()]
def put(p,s):
    p.parent.mkdir(parents=True,exist_ok=True)
    tmp=p.with_name(p.name+'.tmp')
    tmp.write_text(s,encoding='utf8',newline='')
    for delay in (0.1,0.25,1.0):
        try:tmp.replace(p);return
        except PermissionError:time.sleep(delay)
    tmp.replace(p)
def local(root,rel):
    f=(root/rel).resolve()
    require(root.resolve() in f.parents,'路径越界')
    return f
def cleanurl(url):
    u=urlsplit(url.strip())
    m=re.fullmatch(r'/(?:[A-Za-z0-9._]+/)?(p|reel)/([A-Za-z0-9_-]{5,32})/?',u.path)
    require(u.netloc in ('instagram.com','www.instagram.com') and u.scheme=='https' and m,'不是可用的 Instagram 原帖链接')
    return m[2], 'https://www.instagram.com/'+m[1]+'/'+m[2]+'/'
def table(path,data,keys):
    put(path.with_suffix('.jsonl'),''.join(js(x)+'\n' for x in data))
    buf=io.StringIO(newline='')
    w=csv.writer(buf)
    w.writerow(keys)
    for row in data:
        vals=[]
        for k in keys:
            val=row.get(k)
            if isinstance(val,(dict,list)):val=js(val)
            if isinstance(val,str) and val.lstrip().startswith(('=','+','-','@')):val="'"+val
            vals.append(val)
        w.writerow(vals)
    put(path.with_suffix('.csv'),'\ufeff'+buf.getvalue())
@contextmanager
def lock(root):
    if os.name=="nt": import msvcrt
    else: import fcntl
    root.mkdir(parents=True,exist_ok=True)
    with (root/'archive.lock').open('a+b') as h:
        h.seek(0)
        if os.name=="nt": msvcrt.locking(h.fileno(),msvcrt.LK_NBLCK,1)
        else: fcntl.flock(h,fcntl.LOCK_EX|fcntl.LOCK_NB)
        try: yield
        finally:
            h.seek(0)
            if os.name=="nt": msvcrt.locking(h.fileno(),msvcrt.LK_UNLCK,1)
            else: fcntl.flock(h,fcntl.LOCK_UN)

class Gap(Exception):pass

class Archive:
    def __init__(self,work,source,account):
        self.root=work.resolve();self.source=source.resolve() if source else None
        self.account=account
        self.root.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(self.root/'archive.sqlite')
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        PRAGMA foreign_keys=ON;
        PRAGMA synchronous=FULL;
        CREATE TABLE IF NOT EXISTS deferred(id TEXT PRIMARY KEY,batch INTEGER,issue TEXT,updated TEXT);
        CREATE TABLE IF NOT EXISTS posts(
          id TEXT PRIMARY KEY, pos INTEGER NOT NULL UNIQUE,url TEXT NOT NULL,batch INTEGER,
          status TEXT NOT NULL DEFAULT 'pending',meta TEXT);
        CREATE TABLE IF NOT EXISTS assets(
          aid TEXT PRIMARY KEY,id TEXT REFERENCES posts(id),seq INTEGER,kind TEXT,path TEXT,sha TEXT,
          UNIQUE(id,seq));
        CREATE TABLE IF NOT EXISTS events(ts TEXT,action TEXT,info TEXT);
        """)
        self.floor=1 if source else 0
        require(not self.db.execute("SELECT 1 FROM posts WHERE status='legacy' LIMIT 1").fetchone(),'旧版继承库需使用原程序，不可直接迁入通用包')
    def note(self,action,obj):
        with self.db:self.db.execute('INSERT INTO events VALUES (?,?,?)',(now(),action,js(obj)))
    def seed(self):
        root=self.source
        first=rows(root/'posts.jsonl')
        queue=rows(root/'queue.jsonl')
        require(len(first)==20 and len(set(x['id'] for x in first))==20,'第一批索引不完整，停止')
        assets=rows(root/'images.jsonl')
        lookup={a['asset_id']:a for a in assets}
        require(len(lookup)==len(assets)==242,'第一批图片清单不完整')
        for a in assets:
            path=local(root,a['relative_path'])
            require(path.is_file() and sha(path)==a['sha256'],'第一批文件缺失或已变动，仅报告，不回下载：'+a['asset_id'])
        with self.db:
            for p in first:
                code=p['id']
                require(code==cleanurl(p['source_url'])[0] and len(p['media'])==p['media_expected'],'原始短码或图序异常')
                self.db.execute('INSERT OR IGNORE INTO posts VALUES(?,?,?,1,?,?)',(code,p['grid_position'],p['source_url'],'legacy',js(p)))
                row=self.db.execute('SELECT * FROM posts WHERE id=?',(code,)).fetchone()
                require(row and row['status']=='legacy' and row['batch']==1 and json.loads(row['meta'])==p,'第一批记录冲突，停止')
                for j,m in enumerate(p['media'],1):
                    aid=m['asset_id']
                    require(m['sequence']==j and aid==f'IG-{code}-{j:02}','首批图片编号冲突')
                    pic=lookup.get(aid)
                    require((m['type']=='video' and not m.get('path')) or
                        (m['type']=='image' and pic and pic['post_id']==code and pic['relative_path']==m['path']),'静态页不能缺失')
                    self.register(code,j,m['type'],m.get('path'),pic['sha256'] if pic else None)
            for q in sorted(queue,key=lambda v:v['grid_position']):
                self.add(q['source_url'],q['id'])
    def register(self,code,seq,kind,path,checksum):
        aid=f'IG-{code}-{seq:02}'
        self.db.execute('INSERT OR IGNORE INTO assets VALUES (?,?,?,?,?,?)',(aid,code,seq,kind,path,checksum))
        row=self.db.execute('SELECT * FROM assets WHERE aid=?',(aid,)).fetchone()
        require(row and tuple(row)==(aid,code,seq,kind,path,checksum),'图片登记冲突：'+aid)
    def add(self,url,expected=None):
        code,url=cleanurl(url)
        require(not expected or code==expected,'链接与短码不一致')
        return self.db.execute("INSERT OR IGNORE INTO posts(id,pos,url) VALUES(?,(SELECT COALESCE(MAX(pos),0)+1 FROM posts),?)",(code,url)).rowcount
    def folder(self,b):return self.root/f'batch-{b:02}'
    def plan(self):
        old=self.db.execute("SELECT batch FROM posts WHERE status IN ('pending','partial') AND batch IS NOT NULL ORDER BY batch LIMIT 1").fetchone()
        if old:
            b=old[0];pool=self.db.execute("SELECT * FROM posts WHERE batch=? AND status != 'done' ORDER BY pos",(b,)).fetchall()
        else:
            b=self.db.execute('SELECT COALESCE(MAX(batch),0)+1 FROM posts').fetchone()[0]
            pool=self.db.execute('SELECT * FROM posts WHERE batch IS NULL ORDER BY pos LIMIT 20').fetchall()
        return b,pool
    def report(self):
        b,pool=self.plan()
        counts=dict(self.db.execute("SELECT status,count(*) FROM posts GROUP BY status"))
        a=dict(self.db.execute('SELECT kind,count(*) FROM assets GROUP BY kind'))
        state=dict(updated=now(),account=self.account,posts=counts,media_positions=a,
                   next_batch=b if pool else None,remaining_in_plan=len(pool),next_post=pool[0]['id'] if pool else None,
                   planned_ids=[p['id'] for p in pool],wait_for_manual_start=True)
        put(self.root/'progress.json',json.dumps(state,ensure_ascii=False,indent=2))
        print('已继承',counts.get('remote',0),' | 后续完成',counts.get('done',0),' | 待采',counts.get('pending',0),' | 未完成',counts.get('partial',0))
        if pool:print('批次',b,' · 本批待处理',len(pool),' · 首条',pool[0]['id'])
        else:print('队列已空。')
        return state

    def batchrows(self,b):
        return self.db.execute("select * from posts where batch=? order by pos",(b,)).fetchall()
    def journal(self,b,code,action,extra=''):
        self.note('b%02d'%b,[code,action,extra])
        rec=self.folder(b)/'记录'
        rec.mkdir(parents=True,exist_ok=True)
        with (rec/'运行日志.txt').open('a',encoding='utf8') as h:
            h.write(f'{now()}  {code}  {action}  {extra}\n')
    def issues(self,b):
        return {r[0]:r[1] for r in self.db.execute('select id,issue from deferred where batch=?',(b,))}
    def issue(self,b,code,msg):
        with self.db:
            if msg:self.db.execute('insert or replace into deferred values(?,?,?,?)',(code,b,msg,now()))
            else:self.db.execute('delete from deferred where id=?',(code,))
        if msg:self.journal(b,code,'待补',msg)
    def refresh(self,b,phase,active=None,index=False):
        root=self.folder(b);details=root/'记录'
        details.mkdir(parents=True,exist_ok=True)
        rr=self.batchrows(b);issues=self.issues(b)
        done=sum(r['status']=='done' for r in rr)
        a=self.db.execute("select a.kind,count(*) from assets a join posts p on p.id=a.id where p.batch=? group by a.kind",(b,)).fetchall()
        counts=dict(a)
        recent=self.db.execute("select aid,a.path from assets a join posts p on p.id=a.id where p.batch=? and a.kind='image' order by a.rowid desc limit 1",(b,)).fetchone()
        recentlink=f'<a href="{escape(recent[1])}">{escape(recent[0])}</a>' if recent else '—'
        out=[];queue=io.StringIO(newline='');cs=csv.writer(queue)
        cs.writerow(['总序','帖号','问题','未存静态页','来源'])
        pack=[]
        for r in rr:
            code=r['id'];p=json.loads(r['meta']) if r['meta'] else None
            if p:pack.append(p)
            gap=[str(m['sequence']) for m in p['media'] if m['type']=='image' and not m['path']] if p else []
            parts=issues.get(code)
            if parts:cs.writerow([r['pos'],code,parts,','.join(gap),r['url']])
            progress=(f"{p['image_count']-len(gap)} / {p['image_count']}" if p else '—')
            label='已存' if r['status']=='done' else '待补 · '+parts if parts else '采集中' if code==active else '未完成' if p else '未开始'
            link=f'<a href="{escape(p["card_path"])}">{code}</a>' if p and (root/p['card_path']).is_file() else code
            out.append(f'<tr><td>{r["pos"]:02}</td><td>{link}</td><td>{progress}</td><td>{escape(label)}</td></tr>')
        if index:
            display(root,b,pack,self.account,self.source)
            self.report()
        put(details/'待补事项.csv','\ufeff'+queue.getvalue())
        stamp=now()
        log=f'{stamp}　{phase}　帖子 {done}/{len(rr)}　照片 {counts.get("image",0)}　视频占位 {counts.get("video",0)}　待补 {len(issues)}'
        put(details/'进度.txt',log+'\n'+(recent[1] if recent else ''))
        update='<meta http-equiv="refresh" content="12">' if active else ''
        put(root/'采集进度.html',f'''<!doctype html><html lang="zh"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">{update}<title>采集进度 · {b:02}</title>
<style>*{{box-sizing:border-box}}body{{max-width:860px;margin:auto;padding:5%;color:#253933;background:#f7f5f0;font:15px/1.65 "Microsoft Yahei",sans-serif}}a{{color:#904428}}small{{letter-spacing:.06em}}h1{{font:32px Georgia,serif;margin:15px 0}}progress,table{{width:100%;accent-color:#256253}}td,th{{text-align:left;border-bottom:1px solid #dcd5c9;padding:7px 4px}}th{{font-weight:500;color:#7b5647}}.n{{font-size:19px}}code{{overflow-wrap:anywhere}}</style>
<small>LOCAL ARCHIVE　/　@{self.account}　/　{b:02}</small><h1>{escape(phase)}</h1>
<progress max="{len(rr)}" value="{done}"></progress><p class="n">{done} / {len(rr)} 帖　·　{counts.get("image",0)} 张照片　·　{counts.get("video",0)} 个视频位置　·　{len(issues)} 帖待补</p>
最后写入　{stamp}　<br>最近照片　<code>{recentlink}</code><p><a href="index.html">浏览已采图册</a>　<a href="记录/待补事项.csv">待补清单</a>　<a href="记录/运行日志.txt">运行日志</a></p>
<table><tr><th>总序</th><th>帖子</th><th>静态图</th><th>记录状态</th></tr>{''.join(out)}</table><p>状态以最后写入时间为准。静态图逐张登记；视频保留原序。图册按帖刷新。</p></html>''')
    def obtain(self,b,code,tag,fn):
        import requests
        from instaloader.exceptions import LoginRequiredException,ConnectionException,BadResponseException,QueryReturnedNotFoundException,TooManyRequestsException
        for attempt in range(3):
            try:return fn()
            except LoginRequiredException as e:raise Gap('需 Chrome 复核') from e
            except TooManyRequestsException:raise
            except (BadResponseException,QueryReturnedNotFoundException) as e:
                if any(t in str(e).lower() for t in ('challenge','checkpoint','rate limit','http 429','too many requests','429 client error','feedback_required')):raise
                raise Gap('详情未取得，待复核') from e
            except (requests.exceptions.ConnectionError,requests.exceptions.Timeout,requests.exceptions.ChunkedEncodingError,ConnectionException,RuntimeError) as e:
                msg=str(e).lower()
                if isinstance(e,requests.exceptions.SSLError):self.journal(b,code,'TLS 状态','证书验证失败' if 'certificate_verify_failed' in msg else '传输中断')
                if any(t in msg for t in ('challenge','checkpoint','rate limit','http 429','too many requests','429 client error','feedback_required','certificate_verify_failed','login required')):raise
                if isinstance(e,RuntimeError):
                    if msg.startswith('http 404'):raise Gap(tag+' 未找到') from e
                    if not msg.startswith(('http 500','http 502','http 503','http 504','http 408')):raise
                why=type(e).__name__
                if attempt==2:raise Gap(tag+' 网络中断 '+why) from e
                self.journal(b,code,'短暂网络错误',tag+' '+why+' 重试 '+str(attempt+1))
                time.sleep((4,12)[attempt])
    def process(self,row,reader):
        code=row['id'];b=row['batch'];root=self.folder(b)
        require(b>self.floor and row['status'] in ('pending','partial'),'拒绝重新处理已归档帖子')
        p,urls=self.obtain(b,code,'详情',lambda:reader.post(code,row['url']))
        require(p['id']==code and len(p['media'])==len(urls)==p['media_expected']>0,'无有效媒体')
        require(self.account in [s.lstrip('@').lower() for s in [p['author']]+p['collaborators']],'发布账号与目标不符，请人工复核')
        old=json.loads(row['meta']) if row['meta'] else None
        if old:
            require([(m['type'],m.get('platform_id')) for m in old['media']]==[(m['type'],m.get('platform_id')) for m in p['media']] and old['published_at']==p['published_at'] and old['text_original']==p['text_original'],'原帖变化，停止以避免覆盖')
            for x,y in zip(p['media'],old['media']):
                if y['path']:x.update(y)
        p.update(status='partial',grid_position=row['pos'])
        if self.source:
            q=next((x for x in rows(self.source/'queue.jsonl') if x['id']==code),{})
            p['grid_date']=q.get('grid_date')
        base=Path(p['card_path']).parent
        with self.db:
            self.db.execute("UPDATE posts SET meta=?,status='partial' WHERE id=?",(js(p),code))
            for m in p['media']:
                if m['type']=='video':self.register(code,m['sequence'],'video',None,None)
        self.journal(b,code,'详情已存',str(len(urls))+' 格')
        self.refresh(b,'已保存详情',code)
        gaps=[]
        for m,u in zip(p['media'],urls):
            j=m['sequence'];kind=m['type'];aid=m['asset_id']
            require(j>0 and aid==f'IG-{code}-{j:02}' and kind in ('video','image'),'页序异常')
            if kind=='video':continue
            rec=self.db.execute('SELECT * FROM assets WHERE aid=?',(aid,)).fetchone()
            if rec:
                f=local(root,rec['path'])
                require(f.is_file() and sha(f)==rec['sha'],'已登记文件缺失或损坏，停止：'+aid)
                if m.get('sha256')==rec['sha']:continue
            else:
                directory=local(root,base/'media');directory.mkdir(parents=True,exist_ok=True)
                saved=[f for f in directory.glob(f'{j:02}.*') if f.suffix in ('.jpg','.png','.webp','.avif')]
                require(len(saved)<=1,'媒体文件冲突')
                if saved:f=saved[0]
                else:
                    tmp=directory/f'{j:02}.part'
                    try:
                        if not u:raise Gap('图片尚未取得')
                        self.obtain(b,code,str(j)+'页',lambda:reader.image(u,tmp))
                        ext,_,_=inspect_pic(tmp)
                    except Gap as e:
                        gaps.append(str(j)+'格 '+str(e))
                        self.issue(b,code,'；'.join(gaps))
                        self.refresh(b,'记录缺口，继续保存',code)
                        continue
                    f=tmp.with_suffix(ext)
                    require(not f.exists(),'目标文件已存在')
                    tmp.replace(f)
            ext,w,h=inspect_pic(f)
            require(f.suffix==ext,'媒体格式异常')
            rel=f.relative_to(root).as_posix();checksum=sha(f)
            m.update(path=rel,width=w,height=h,sha256=checksum,status='saved')
            m.setdefault('archived_at',now())
            with self.db:
                self.register(code,j,kind,rel,checksum)
                self.db.execute('UPDATE posts SET meta=? WHERE id=?',(js(p),code))
            self.journal(b,code,'保存',aid)
            self.refresh(b,'采集中',code)
        if gaps:return False
        require(all(m['type']=='video' or m['path'] for m in p['media']),'未完成静态图')
        p.update(status='images_done')
        with self.db:
            self.db.execute("UPDATE posts SET meta=?,status='done' WHERE id=?",(js(p),code))
            self.db.execute('delete from deferred where id=?',(code,))
        self.journal(b,code,'完成',str(p['image_count'])+' 图')
        return True
    def run(self,b,reader):
        wanted,pool=self.plan()
        require(b==wanted and b>self.floor and pool,'批次编号不符或已经结束；不会自动跨批运行')
        with self.db:
            for item in pool:self.db.execute('UPDATE posts SET batch=? WHERE id=? AND batch IS NULL',(b,item['id']))
        self.journal(b,'—','开始或恢复')
        self.refresh(b,'准备采集',pool[0]['id'],True)
        errors=0
        try:
            for i,item in enumerate(pool,1):
                row=self.db.execute('SELECT * FROM posts WHERE id=?',(item['id'],)).fetchone()
                code=row['id'];print(f"{i}/{len(pool)}",code,flush=True)
                self.refresh(b,'读取原帖',code)
                try:
                    ok=self.process(row,reader)
                    errors=0 if ok else errors+1
                except Gap as e:
                    self.issue(b,code,str(e));errors+=1
                self.refresh(b,'按帖保存',code,True)
                if errors>=3:raise RuntimeError('连续三帖有缺口，暂停复核')
        except BaseException as e:
            self.journal(b,code,'暂停',type(e).__name__)
            self.refresh(b,'已暂停 · '+type(e).__name__,index=True);raise
        self.finish(b)
    def finish(self,b):
        if any(x['status']!='done' for x in self.batchrows(b)):
            self.refresh(b,'首轮结束 · 有待补事项',index=True)
            print('待补：',self.issues(b));return
        self.refresh(b,'素材已保存 · 等待校译',index=True)
        self.export(b)
    def export(self,b):
        require(not (self.root/f'{self.account}-{b:02}.verify.json').exists(),'已验收批次只读')
        require(b>self.floor,'历史包只读')
        ps=self.batchrows(b)
        require(ps and all(p['status']=='done' for p in ps),'本批尚未完成')
        root=self.folder(b);pack=[json.loads(p['meta']) for p in ps]
        if self.source and b==2:render(root,b,pack,self.account,self.source)
        else:
            display(root,b,pack,self.account,self.source,True)
            self.journal(b,'—','已打包')
            self.refresh(b,'已归档 · 等待手动启动下一批' if all(not p.get('text_original') or p.get('text_zh') for p in pack) else '已保存原图 · 等待校译')
        self.note('export',b)



def inspect_pic(f):
    from PIL import Image
    with Image.open(f) as im:
        im.load()
        return {'JPEG':'.jpg','PNG':'.png','WEBP':'.webp','AVIF':'.avif'}[im.format],im.width,im.height

class Anonymous:
    def __init__(self):
        import requests,instaloader as il
        os.environ['NETRC']=str(HERE/'no-credentials.invalid')
        self.il=il;self.code=None
        send=requests.Session.send
        def guard(session,req,**kwargs):
            u=urlsplit(req.url)
            allowed=(u.hostname=='www.instagram.com' and u.path==f'/p/{self.code}/' and not u.query) or (u.hostname or '').endswith(('.cdninstagram.com','.fbcdn.net'))
            require(req.method=='GET' and u.scheme=='https' and allowed and 'Authorization' not in req.headers and not re.search(r'(sessionid|ds_user_id)=[^;\s]+',req.headers.get('Cookie','')),'拒绝非匿名请求或意外目标')
            resp=send(session,req,**kwargs)
            if resp.status_code!=200:
                resp.close()
                raise RuntimeError('HTTP '+str(resp.status_code)+'，暂停，不重试')
            if u.hostname=='www.instagram.com' and urlsplit(resp.url).path.startswith(('/challenge/','/checkpoint/')):
                resp.close();raise RuntimeError('checkpoint')
            return resp
        requests.Session.send=guard
        self.api=il.Instaloader(quiet=True,download_videos=False,download_video_thumbnails=False,
            download_comments=False,download_geotags=False,save_metadata=False,iphone_support=False,
            max_connection_attempts=1,request_timeout=30)
    def post(self,code,url):
        self.code=code;ctx=self.api.context
        require(not ctx.is_logged_in,'仅支持匿名模式')
        p=self.il.Post.from_shortcode(ctx,code)
        require(p.shortcode==code,'短码变化')
        raw=self.il.get_json_structure(p)['node']
        nodes=raw.get('carousel_media') or [raw]
        types=p.get_is_videos()
        require(len(nodes)==len(types),'媒体清单不全')
        require(not raw.get('carousel_media_count') or int(raw['carousel_media_count'])==len(types),'轮播不完整')
        when=p.date_utc.strftime('%Y-%m-%dT%H:%M:%SZ')
        items=[];urls=[]
        for j,(v,node) in enumerate(zip(types,nodes),1):
            candidates=(node.get('image_versions2') or {}).get('candidates') or []
            address=None if v else next((x.get('url') for x in candidates if x.get('url')),None)
            urls.append(address)
            items.append(dict(asset_id=f'IG-{code}-{j:02}',sequence=j,platform_id=str(node.get('pk') or node.get('id') or '') or None,
                type='video' if v else 'image',path=None,status='video_excluded' if v else 'pending',
                source_url=url+(f'?img_index={j}' if len(types)>1 else '')))
        author=p.owner_username
        co=['@'+x['username'] for x in (raw.get('coauthor_producers') or []) if x.get('username')]
        kind='carousel' if len(types)>1 else ('reel' if '/reel/' in url else 'video') if types[0] else 'image'
        info=dict(id=code,platform='Instagram',author='@'+author,collaborators=co,source_url=url,published_at=when,
             published_raw=raw.get('taken_at'),captured_at=now(),kind=kind,text_original=p.caption,text_zh=None,
             caption_status='visible' if p.caption else 'no_visible_caption',translation_source=None,
             media_expected=len(items),image_count=types.count(False),video_count=types.count(True),
             media=items,card_path=f'posts/instagram/{when[:4]}/{code}/post.md',music=None,music_status='未核实')
        loc=raw.get('location')
        info['location']=loc.get('name') if isinstance(loc,dict) else None
        for obj in (raw.get('music_metadata'),raw.get('clips_metadata'),raw.get('music_info')):
            if not isinstance(obj,dict):continue
            mi=obj.get('music_info') or obj
            if not isinstance(mi,dict):continue
            mus=mi.get('music_asset_info') or mi
            if isinstance(mus,dict) and mus.get('title') and mus.get('display_artist'):
                info.update(music=str(mus['title'])+' — '+str(mus['display_artist']),music_status='平台元数据')
                break
        return info,urls
    def image(self,url,f):
        time.sleep(1)
        with self.api.context.get_raw(url) as response:
            require(response.headers.get('Content-Type','').startswith('image/'),'不是图片，暂停')
            with f.open('wb') as stream:
                for chunk in response.iter_content(131072):
                    stream.write(chunk)
                    require(stream.tell()<=40*1024*1024,'文件超出测试范围，暂停')
                stream.flush();os.fsync(stream.fileno())



def render(root,b,posts,acct,source):
    sheet=root/'translations.json'
    if not sheet.exists():put(sheet,json.dumps({p['id']:None for p in posts if p['text_original']},indent=2))
    tr=json.loads(sheet.read_text('utf-8-sig'))
    lead=(source/'README.md').read_text('utf-8-sig').splitlines()[0] if source else '请按原帖图序阅读。'
    intro=[lead,'',f'# @{acct} · {b:02} · {len(posts)} 条','按队列顺序。视频只保留位置。译文留空表示尚未翻译。用 index.html 阅读。','']
    images=[];media=[];files=set()
    html=['<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>原帖图册</title><style>body{background:#faf8f2;margin:auto;padding:4%;max-width:1150px;color:#202725;font:16px/1.65 sans-serif}input{padding:10px;width:min(95%,550px)}a{color:#904021}section{margin:30px 0;border-top:1px solid #999}article{display:grid;grid-template-columns:repeat(auto-fill,minmax(185px,1fr));gap:14px}img{width:100%;height:265px;object-fit:contain;background:#eee}small{display:block;font:12px monospace}p{white-space:pre-wrap}</style>',f'<h1>@{escape(acct)} / {b:02}</h1><input placeholder="搜索配文、编号或日期" oninput="for(let s of document.querySelectorAll(\'section\'))s.hidden=!s.textContent.toLowerCase().includes(this.value.toLowerCase())">']
    for p in posts:
        code=p['id'];day=p['published_at'][:10];url=p['source_url'];card=p['card_path']
        zh=tr.get(code)
        require(zh is None or isinstance(zh,str),'译文应为文字或 null')
        if zh:p.update(text_zh=zh,translation_source='本地校译')
        original=p['text_original'] or '未见配文';chinese=zh or ('待翻译' if p['text_original'] else '—')
        title=f"{day} · {code}"
        intro.append(f'- [{title}]({card}) · [原帖]({url}) · {p["image_count"]} 图 / {p["video_count"]} 视频位置')
        by=' · '.join([p['author']]+p['collaborators'])
        md=[f'# {title}',f'{by}　[{p["published_at"]}]({url})','## 原文','\n'.join('    '+x for x in original.split('\n')),'## 中文',chinese,'## 原帖顺序']
        html.append(f'<section><h2><a href="{url}">{title}</a></h2>{escape(by)}<p>{escape(original)}</p><p>{escape(chinese)}</p><article>')
        for m in p['media']:
            aid=m['asset_id'];path=m['path']
            media.append(dict(post_id=code,relative_path=path,**m))
            if path:
                file=local(root,path)
                require(file.is_file() and sha(file)==m['sha256'],'文件校验失败：'+aid)
                files.add(path)
                images.append(dict(post_id=code,relative_path=path,published_at=p['published_at'],caption=p['text_original'],**m))
                md.append(f"### {aid}\n\n![{aid}](media/{file.name})")
                html.append(f'<div><a href="{path}"><img loading="lazy" alt="{aid}" src="{path}"></a><small>{aid}</small></div>')
            else:
                md.append(f"### {aid}\n\n[视频 · 仅保留原位置]({m['source_url']})")
                html.append(f'<div><a href="{m["source_url"]}">视频 · 仅保留位置</a><small>{aid}</small></div>')
        html.append('</article></section>')
        put(root/card,'\n\n'.join(md)+'\n')
        record=str(Path(card).with_name('record.json').as_posix())
        put(root/record,json.dumps(p,ensure_ascii=False,indent=2));files.update([card,record])
    put(root/'index.html','\n'.join(html)+'</html>')
    put(root/'README.md','\n'.join(intro)+'\n')
    for name,data,keys in [('posts',posts,'id author source_url published_at kind text_original text_zh image_count video_count card_path'),
                            ('images',images,'asset_id post_id sequence type relative_path published_at source_url caption width height sha256'),
                            ('media',media,'asset_id post_id sequence type relative_path source_url status')]:
        table(root/name,data,keys.split());files.update([name+'.jsonl',name+'.csv'])
    files.update(['README.md','index.html','translations.json'])
    zipname=root.parent/f'{acct}-{b:02}.zip'
    tmp=zipname.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp,'w') as archive:
        for fn in sorted(files):archive.write(root/fn,fn,zipfile.ZIP_STORED if '/media/' in fn else zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(tmp) as z:
        require(z.testzip() is None and set(z.namelist())==files,'ZIP 验证失败')
    tmp.replace(zipname)
    print('已导出',zipname,'· 静态图',len(images),'· 本批结束，不自动续批')

TEMPLATE='<!doctype html><html lang="zh-CN"><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>@ACCOUNT  /  01 · 原帖图册</title>\n<style>\n*{box-sizing:border-box}body{margin:0;color:#202326;background:#f7f5f0;font:15px/1.7 "Microsoft YaHei",sans-serif}header,main,footer{width:min(1440px,92%);margin:auto}header{padding:40px 0 20px}b,small,.mono{font:13px/1.6 Consolas,monospace;letter-spacing:.02em}header small{color:#854226}h1{font:normal clamp(34px,4.7vw,72px)/1.2 Georgia,serif;margin:.3em 0}h1 i{color:#944028}nav{position:sticky;top:0;background:#f7f5f0f5;z-index:2;border-block:1px solid #c9c3b8;padding:10px 4%;display:flex;gap:12px;align-items:center;flex-wrap:wrap}input,select,button{font:inherit;border:1px solid #bbb5aa;padding:7px 12px;border-radius:5px;background:#fffdfa;max-width:100%}input{flex:1;min-width:200px}button,select{cursor:pointer}a{color:#88452e}section{display:grid;grid-template-columns:23% minmax(0,1fr);gap:3%;padding:34px 0;border-bottom:1px solid #c9c3b8;scroll-margin-top:120px}aside{word-break:break-word}h2{font:normal 22px/1.45 Georgia,"Microsoft YaHei";white-space:pre-wrap;margin:14px 0}aside p{white-space:pre-wrap}aside small{color:#735b4d}article{display:grid;gap:18px 10px;grid-template-columns:repeat(auto-fill,minmax(min(160px,100%),1fr));align-content:start}figure{margin:0;cursor:zoom-in}figure img,.hole{display:block;width:100%;aspect-ratio:4/5;background:#e9e5dd;object-fit:contain}figcaption{font:11px/1.8 Consolas,monospace;overflow-wrap:anywhere}.hole{display:grid;place-items:center;color:#fff;background:#393c40}dialog{width:100%;height:100%;max-width:none;max-height:none;padding:0;background:#161616;color:white;border:0}dialog[open]{display:grid;grid-template-rows:1fr auto;align-items:center}#view{overflow:auto;min-height:0;height:100%;display:grid;align-items:center}#view img{display:block;width:100%;height:calc(100dvh - 106px);object-fit:contain}#view img.big{width:auto;height:auto;max-width:none;margin:auto}#view a{color:white;text-align:center}dialog div.bar{display:flex;justify-content:center;align-items:center;gap:12px;padding:10px}#meta{font-size:13px;white-space:pre-line;max-width:65%;overflow:auto;max-height:82px}footer{padding:28px 0;color:#72665e}#empty{padding:30px 4%}button:hover{background:#eee8da}figure:hover{opacity:.87}\n@media(max-width:760px){section{display:block}article{grid-template-columns:1fr 1fr;margin-top:12px}nav{gap:5px}nav select{width:45%}#meta{max-width:50%}dialog div.bar{gap:5px}button{padding:7px}header{padding-top:20px}}\n</style>\n<header><small>PHOTO INDEX\u3000 /\u3000 01\u3000  ·\u3000  2026.09.29 — 12.25\u3000UTC</small><h1><i>@ACCOUNT</i>\u3000原帖图册</h1>20 条原帖\u3000 ·\u3000 226 张静态图\u3000 ·\u3000 10 个视频位置（4 张封面，无完整视频）<br>点图放大，← → 按原序翻页，Esc 退出。检索结果保留整帖，方便查看前后页。</header>\n<nav><input type="search" id="filter" placeholder="搜帖号、编号、配文、已有笔记…" aria-label="搜索"><select id="to" aria-label="跳至帖子"><option value="">跳至某帖</option></select><select id="type" aria-label="类型"><option value="">全部类型</option><option value="v">含视频</option><option value="i">仅静态图</option></select><span id="count" class="mono"></span></nav><main></main><div id="empty" hidden>未找到，试试帖号或配文。</div>\n<footer>原帖归档\u3000/\u3000图序以原帖为准。旧主页预览不重复展示；图册用本地文件，Instagram 原帖另开联网。</footer>\n<dialog id="viewer"><div id="view"></div><div class="bar"><button id="prev" title="上一页">←</button><span id="meta"></span><button id="next" title="下一页">→</button><button id="close">关闭</button></div></dialog>\n<script>\nconst posts=__DATA__, $=s=>document.querySelector(s),elt=(tag,par,txt)=>{let e=document.createElement(tag);if(txt)e.textContent=txt;par.append(e);return e}, modal=$(\'#viewer\'),idx=[];\nlet current=0,vis=[];\nfunction show(k){if(k<0||k>=vis.length)return; current=k; const {p,m}=vis[k],v=$(\'#view\'),img=m.path||m.poster_path;v.replaceChildren();if(img){let f=elt(\'img\',v);f.src=img;f.alt=m.asset_id;f.onclick=()=>f.classList.toggle(\'big\');f.style.cursor=\'zoom-in\'}else{let a=elt(\'a\',v,\'未取得视频文件 · 查看原帖 ↗\');a.href=m.source_url;a.target=\'_blank\';a.rel=\'noreferrer\'}$(\'#meta\').textContent=p.published_at.slice(0,10)+\'   \'+m.sequence+\' / \'+p.media.length+\'    \'+m.asset_id+(m.type==\'video\'?\'  视频未保存\':\'\')+\'\\n\'+(m.description||p.text_original||\'未见配文\');$(\'#prev\').disabled=k===0;$(\'#next\').disabled=k===vis.length-1;if(!modal.open)modal.showModal()}\nposts.forEach((p,i)=>{let day=p.published_at.slice(0,10),s=elt(\'section\',$(\'main\'));s.id=p.id;let op=elt(\'option\',$(\'#to\'),day.slice(5)+\' · \'+(p.text_original||\'未见配文\').slice(0,16));op.value=p.id;\nlet h=elt(\'aside\',s);elt(\'small\',h,String(i+1).padStart(2,\'0\')+\'\u3000/\u3000\'+day+\' UTC\');elt(\'h2\',h,p.text_original||\'未见配文\');if(p.text_zh&&p.text_zh!=p.text_original)elt(\'p\',h,p.text_zh);if(p.language_note)elt(\'p\',h,p.language_note);let a=elt(\'a\',h,\'@ACCOUNT ↗  \'+p.id);a.href=p.source_url;a.target=\'_blank\';a.rel=\'noreferrer\';elt(\'p\',h,p.media.length+\' 页\'+(p.missing.length?\'\u3000·\u3000视频缺 \'+p.missing.length:\'\')+(p.collaborators?.length?\'\\n合作 \'+p.collaborators.join(\'、\'):\'\'));let deck=elt(\'article\',s);p.media.forEach(m=>{const fig=elt(\'figure\',deck),img=m.path||m.poster_path;if(img){let im=elt(\'img\',fig);im.loading=\'lazy\';im.alt=m.asset_id;im.src=img}else elt(\'div\',fig,\'▷ 视频未保存\').className=\'hole\';elt(\'figcaption\',fig,m.type==\'video\'?(m.poster_path?\'封面 · \':\'缺片 · \')+m.asset_id:m.asset_id);let entry={p,m,s};idx.push(entry);fig.tabIndex=0;fig.onclick=()=>show(vis.indexOf(entry));fig.onkeydown=e=>{if(e.key==\'Enter\')fig.click()}});s._query=JSON.stringify(p).toLowerCase();s._vid=p.missing.length?\'v\':\'i\'});\nfunction refresh(){let n=0;document.querySelectorAll(\'section\').forEach(s=>{s.hidden=(!s._query.includes($(\'#filter\').value.trim().toLowerCase())||($(\'#type\').value&&s._vid!==$(\'#type\').value));if(!s.hidden)n++});$(\'#count\').textContent=n+\' / \'+posts.length;$(\'#empty\').hidden=!!n;vis=idx.filter(z=>!z.s.hidden)}\n$(\'#filter\').oninput=$(\'#type\').onchange=refresh;$(\'#to\').onchange=e=>{if(!e.target.value)return;$(\'#filter\').value=$(\'#type\').value=\'\';refresh();document.getElementById(e.target.value).scrollIntoView();e.target.value=\'\'};$(\'#prev\').onclick=()=>show(current-1);$(\'#next\').onclick=()=>show(current+1);$(\'#close\').onclick=()=>modal.close();document.addEventListener(\'keydown\',e=>{if(!modal.open)return;if(e.key==\'ArrowLeft\')show(current-1);if(e.key==\'ArrowRight\')show(current+1)});refresh()\n</script></html>\n'

def display(root,b,posts,acct,source,complete=False,light=False):
    sheet=root/'translations.json'
    tr=json.loads(sheet.read_text('utf-8-sig')) if sheet.exists() else {}
    notespath=root/'记录'/'译注.json'
    notes=json.loads(notespath.read_text('utf-8-sig')) if notespath.exists() else {}
    imgs=[];media=[];items=set()
    lead=(source/'README.md').read_text('utf-8-sig').splitlines()[0] if source else '请按原帖图序阅读。'
    intro=[lead,'',f'# @{acct} · {b:02}　｜　'+('轻量阅读版' if light else '高清归档版' if complete else '采集中'),'','解压后打开 [离线图册](index.html)，或按下表进入单帖。日期按详情 UTC 计；视频仅列原页位和链接，不提供视频或封面。','',
        '[配文对照](captions.md)　·　[原帖索引](posts.csv)　·　[静态图清单](images.csv)　·　[全部页位](media.csv)','',
        '| 总序 | 日期 UTC | 原帖 | 阅读卡 | 已存照片 | 视频页序 |','|---:|---|---|---|---:|---|']
    captions=[f'# @{acct}　/　{b:02}　原文与中文','','日期使用 UTC。没有可见配文的帖子不补写。译注及资料标注不属于本人配文。','']
    changes=[]
    for p in posts:
        code=p['id'];day=p['published_at'][:10];url=p['source_url'];card=p['card_path'];pos=p['grid_position']
        if p.get('grid_date') and p['grid_date']!=day:changes.append(f"- {code}：预览日期 {p['grid_date']}，详情时间 {p['published_at']}。")
        if p['text_original']:tr.setdefault(code,None)
        zh=tr.get(code);require(zh is None or isinstance(zh,str),'译文字段异常')
        if zh:p.update(text_zh=zh,translation_source='中文校译')
        p.update(language_note=notes.get(code),missing=[m['sequence'] for m in p['media'] if m['type']=='image' and not m['path']])
        p.setdefault('music',None);p.setdefault('music_status','未核实');p.setdefault('location',None)
        p.setdefault('edited',None)
        original=p['text_original'] or '未见配文';chinese=zh or ('待翻译' if p['text_original'] else '—')
        title=f"{pos:02}　·　{day}　·　{code}"
        marks='、'.join(str(m['sequence']) for m in p['media'] if m['type']=='video') or '—'
        intro.append(f"| {pos} | {day} | [{code}]({url}) | [图文]({card}) | {p['image_count']-len(p['missing'])} | {marks} |")
        by=' · '.join([p['author']]+p['collaborators'])
        lines=[by+'　['+p['published_at']+']('+url+')','**原文**','    '+original.replace('\n','\n    '),'**中文**','    '+chinese.replace('\n','\n    ')]
        if p['language_note']:lines.append('译注：'+p['language_note'])
        if p['music']:lines.append('配乐：'+p['music'])
        if p['location']:lines.append('地点：'+p['location'])
        captions+=['## ['+title+']('+card+')','','\n\n'.join(lines),'']
        md=['# '+title]+lines+['## 原帖顺序']
        for m in p['media']:
            aid=m['asset_id'];path=m['path']
            media.append(dict(post_id=code,relative_path=path,poster_path=None,poster_id=None,duration_seconds=None,**m))
            if path:
                f=local(root,path)
                if complete:require(f.is_file() and sha(f)==m['sha256'],'文件校验失败：'+aid)
                items.add(path)
                img=dict(post_id=code,relative_path=path,published_at=p['published_at'],caption=p['text_original'],**m)
                for k in 'description scene viewpoint hair clothing action expression light objects visible_text atmosphere fiction_tags'.split():img.setdefault(k,None)
                imgs.append(img)
                md.append(f"### {aid}\n\n![{aid}](media/{f.name})")
            else:
                label='视频 · 仅保留原位置' if m['type']=='video' else '静态图待补'
                md.append(f"### {aid}\n\n[{label}]({m['source_url']})")
        put(root/card,'\n\n'.join(md)+'\n')
        record=Path(card).with_name('record.json').as_posix()
        put(root/record,json.dumps(p,ensure_ascii=False,indent=2))
        items.update([card,record])
    intro[4:4]=[f"**{len(posts)} 条帖子　·　{len(imgs)} 张照片　·　{sum(p['video_count'] for p in posts)} 个视频位置**",'']
    intro+=['','## 数据说明','','- 编号由原帖短码和原页序构成，按编号跨版本匹配；relative_path 相对本目录。视频不挤占照片编号，视频位置保留自身编号。','- JSONL 保留配文原样，CSV 为 UTF-8，可能引发公式的前缀加单引号。未填写的视觉描述、审美与联想字段留作后续。','- 音乐、地点只收录确有标注者，空值并不等于无配乐或无关联地点。','- '+('照片长边最多 1920 像素，未裁切。图序和文件名与归档版一致，尺寸与哈希按本版文件计算。' if light else '保留平台提供的图片，不代表相机原件。')]
    if changes:intro+=['','### 日期差异','']+changes
    put(root/'README.md','\n'.join(intro)+'\n');put(root/'captions.md','\n'.join(captions)+'\n')
    if not sheet.exists() or tr!=json.loads(sheet.read_text('utf-8-sig')):put(sheet,json.dumps(tr,ensure_ascii=False,indent=2))
    for name,data,keys in [('posts',posts,'id author collaborators published_at published_raw captured_at grid_date kind text_original text_zh language_note caption_status edited music music_status source_url media_expected image_count video_count missing status card_path location grid_position'),
                            ('images',imgs,'asset_id post_id sequence type relative_path source_url published_at caption width height archived_at sha256 description scene viewpoint hair clothing action expression light objects visible_text atmosphere fiction_tags'),
                            ('media',media,'asset_id post_id sequence type relative_path poster_path poster_id source_url duration_seconds status')]:
        table(root/name,data,keys.split());items.update([name+'.jsonl',name+'.csv'])
    gallery(root,b,posts,acct,len(imgs),sum(p['video_count'] for p in posts),light)
    if not complete:return
    items.update(['index.html','README.md','captions.md','translations.json'])
    zipname=root.parent/(f'{acct}-{b:02}'+('-read' if light else '')+'.zip')
    tmp=zipname.with_suffix('.zip.tmp')
    with zipfile.ZipFile(tmp,'w') as archive:
        for fn in sorted(items):archive.write(root/fn,fn,zipfile.ZIP_STORED if '/media/' in fn else zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(tmp) as z:require(z.testzip() is None and set(z.namelist())==items,'ZIP 验证失败')
    tmp.replace(zipname)
    print('已导出',zipname,'· 静态图',len(imgs),'· 本批结束，不自动续批')

def gallery(root,b,posts,acct,pics,vids,light):
    days=[p['published_at'][:10] for p in posts]
    date=(min(days)+' — '+max(days)) if days else '待首帖完成'
    html=TEMPLATE.replace('01 · 原帖图册',f'{b:02} · 原帖图册').replace('01　  ·　  2026.09.29 — 12.25',f'{b:02}　  ·　  '+date)
    html=html.replace('20 条原帖',str(len(posts))+' 条原帖').replace('226 张静态图',str(pics)+' 张静态图').replace('10 个视频位置（4 张封面，无完整视频）',str(vids)+' 个视频位置（仅原序和链接）')
    html=html.replace('搜帖号、编号、配文、已有笔记…','搜帖号、编号、日期、配文或译文…').replace('旧主页预览不重复展示；','')
    html=html.replace('p.missing.length','p.video_count').replace('视频缺 ','视频位置 ').replace("'未取得视频文件 · 查看原帖 ↗'","m.type==='video'?'视频 · 查看原帖 ↗':'图片待补'").replace("'▷ 视频未保存'","m.type==='video'?'▷ 视频位置':'图片待补'").replace('缺片 · ','视频 · ')
    html=html.replace('String(i+1)','String(p.grid_position)').replace("'@ACCOUNT ↗  '+p.id","p.author+' ↗  '+p.id").replace('@ACCOUNT','@'+acct)
    html=html.replace("let deck=elt('article',s);","if(p.music)elt('p',h,'配乐 · '+p.music);if(p.location)elt('p',h,'地点 · '+p.location);let link=elt('a',h,'阅读卡');link.href=p.card_path;let deck=elt('article',s);")
    html=html.replace("(m.description||p.text_original||'未见配文')","(p.text_original||'未见配文')+(p.text_zh && p.text_zh!==p.text_original?'  /  '+p.text_zh:'')")
    html=html.replace('</style>','[hidden]{display:none!important}aside h2{font-size:20px;overflow-wrap:anywhere}aside p{overflow-wrap:anywhere}aside small{display:block}#view{min-width:0}#meta{overflow-wrap:anywhere}</style>')
    html=html.replace('原帖图册</h1>',('阅读图册' if light else '原帖图册')+'</h1>')
    put(root/'index.html',html.replace('__DATA__',js(posts).replace('<','\\u003c').replace('>','\\u003e').replace('&','\\u0026')))



class Visible:
    """Only named files explicitly exported for visible slides, never browser credentials."""
    def __init__(self,rec):
        self.rec=rec
    def post(self,code,url):
        r=self.rec
        require(code==r['id'] and cleanurl(r['url'])[1]==url and r['time'].endswith('Z'),'可见帖与队列不符')
        dt=datetime.fromisoformat(r['time'])
        stamp=dt.strftime('%Y-%m-%dT%H:%M:%SZ');items=[];urls=[]
        n=len(r['types']);require(0<n<=20 and n==len(r['assets']),'媒体清单不全')
        for j,(kind,x) in enumerate(zip(r['types'],r['assets']),1):
            require(kind in ('image','video'),'类型异常')
            urls.append(x if kind=='image' else None)
            items.append(dict(asset_id=f'IG-{code}-{j:02}',sequence=j,platform_id=None,type=kind,path=None,
                status='video_excluded' if kind=='video' else 'pending',source_url=url+(f'?img_index={j}' if n>1 else '')))
        vids=r['types'].count('video')
        return dict(id=code,platform='Instagram',author=r['author'],collaborators=r.get('collaborators',[]),source_url=url,published_at=stamp,published_raw=int(dt.timestamp()),captured_at=now(),kind='carousel' if n>1 else ('reel' if '/reel/' in url else 'video') if vids else 'image',text_original=r['caption'],text_zh=None,caption_status='visible' if r['caption'] else 'no_visible_caption',translation_source=None,media_expected=n,image_count=n-vids,video_count=vids,media=items,card_path=f'posts/instagram/{stamp[:4]}/{code}/post.md',music=r.get('music'),music_status='页面标注' if r.get('music') else '未核实',location=r.get('location'),collection_method='Chrome 可见轮播'),urls
    def image(self,rel,tmp):
        import tempfile,shutil
        base=Path(tempfile.gettempdir())/'browser-use'/'assets'
        f=local(base,rel)
        require(f.is_file() and f.stat().st_size<=40*1024*1024,'未找到浏览器素材')
        inspect_pic(f)
        shutil.copyfile(f,tmp)
        require(sha(f)==sha(tmp),'文件复制失败')

def browser_part(a,b):
    require(b>a.floor and a.plan()[0]==b,'不是当前未完成批次')
    r=json.loads((a.folder(b)/'记录'/'浏览器.json').read_text('utf-8-sig'))
    row=next((x for x in a.batchrows(b) if x['id']==r['id'] and x['status']!='done'),None)
    require(row is not None,'非本批或已完成')
    a.process(row,Visible(r));a.finish(b)


def grid_codes(it,kind,found,stats):
    # Instaloader 4.16.1 normally opens a separate detail page per item.
    # Change only this iterator's projection, leaving native pagination/rate limits intact.
    require(all(hasattr(it,k) for k in ('_node_wrapper','_is_first','_data','_page_index')),
            'Instaloader 分页接口变动，停止')
    def shortcode(node):
        code=(node['media'] if kind=='reels' else node)['code']
        require(isinstance(code,str) and re.fullmatch(r'[A-Za-z0-9_-]{5,32}',code),'短码格式异常')
        return code
    it._node_wrapper=shortcode
    it._is_first=None
    cursors=set()
    while True:
        stats['pages']+=1
        info=it._data.get('page_info') or {}
        edges=it._data['edges']
        require(isinstance(edges,list),'主页列表异常')
        while it._page_index<len(edges):
            found.setdefault(next(it),kind)
            stats['items']+=1
        if info.get('has_next_page') is False:
            stats['end']=True
            return
        cursor=info.get('end_cursor')
        require(info.get('has_next_page') is True and cursor and cursor not in cursors and edges,
                '分页未明确结束或游标重复')
        require(stats['pages']<500,'达到单次分页上限')
        cursors.add(cursor)
        # next() advances via Instaloader's built-in query and consumes the next page's first code.
        code=next(it,None)
        require(code is not None,'分页提前中止')
        found.setdefault(code,kind)
        stats['items']+=1


def discover(root,user,output,kind):
    import instaloader as il
    require(il.__version__=='4.16.1','请先复核新版 Instaloader 列表接口')
    require(output.is_absolute() and output.suffix=='.json' and not output.exists()
            and output.parent.is_dir() and HERE not in output.resolve().parents,'请在程序目录外指定新 JSON 文件')
    db=sqlite3.connect((root/'archive.sqlite').as_uri()+'?mode=ro',uri=True)
    try:
        old={r[0] for r in db.execute('SELECT id FROM posts')}
    finally:db.close()
    os.environ['NETRC']=str(HERE/'no-credentials.invalid')
    found={}
    report=dict(account=user,started=now(),instaloader=il.__version__,old=len(old),
                profile_count=None,feeds={},error=None)
    try:
        with il.Instaloader(quiet=True,download_pictures=False,download_videos=False,
                download_video_thumbnails=False,download_comments=False,save_metadata=False,
                iphone_support=False,max_connection_attempts=1,request_timeout=30) as loader:
            require(not loader.context.is_logged_in,'只允许匿名发现')
            profile=il.Profile.from_username(loader.context,user)
            require(profile.username.lower()==user and not profile.is_private,'账号不符或非公开')
            if kind=='posts':
                report['profile_count']=profile.mediacount
            stats=dict(pages=0,items=0,end=False)
            report['feeds'][kind]=stats
            iterator=profile.get_posts() if kind=='posts' else profile.get_reels()
            grid_codes(iterator,kind,found,stats)
            stats['unique_total']=len(found)
    except Exception as exc:
        # Never put response bodies, query variables or session values in reports.
        report['error']=type(exc).__name__
    fresh=[c for c in found if c not in old]
    total=report['profile_count']
    result=dict(report,finished=now(),unique=len(found),overlap=len(found)-len(fresh),
                new=len(fresh),old_not_seen=len(old-found.keys()),
                count_matches=total is not None and len(found)==total,
                codes=list(found),new_links=['https://www.instagram.com/'+
                ('reel' if found[c]=='reels' else 'p')+'/'+c+'/' for c in fresh])
    with output.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)
    print(js({k:v for k,v in result.items() if k not in ('codes','new_links')}))
    if report['error']:raise SystemExit(2)


def grid_links(file,user):
    """Only accept complete discovery reports. Reconstruct links rather than trusting arbitrary URLs."""
    report=json.loads(file.read_text('utf-8-sig'))
    require(report['account']==user and report['error'] is None,'非目标账号或发现未成功')
    feeds=report['feeds']
    require(len(feeds)==1 and set(feeds)<={'posts','reels'},'清单类型异常')
    kind=next(iter(feeds))
    require(feeds[kind]['end'] is True and feeds[kind]['pages']>0,'列表未到末页')
    codes=report['codes']
    require(isinstance(codes,list) and len(codes)==len(set(codes))==report['unique']
            and all(re.fullmatch(r'[A-Za-z0-9_-]{5,32}',c) for c in codes),'清单短码异常')
    prefix='https://www.instagram.com/'+('reel' if kind=='reels' else 'p')+'/'
    links=report['new_links']
    wanted=set(links)
    require(len(wanted)==len(links)==report['new'] and report['overlap']+len(links)==len(codes)
            and links==[prefix+c+'/' for c in codes if prefix+c+'/' in wanted],'新增链接不匹配')
    return links


def main():
    p=argparse.ArgumentParser()
    p.add_argument('action',choices=['restore','init','status','add','discover','append-grid','run','export','browser','menu'],default='status',nargs='?')
    p.add_argument('arg',nargs='?')
    p.add_argument('--account',required=True)
    p.add_argument('--reels',action='store_true',help='discover: check only the public Reels list')
    args=p.parse_args()
    user=args.account.lower()
    require(re.fullmatch('[a-z0-9_][a-z0-9_.]{0,29}',user) and not user.endswith('.'),'账号名称不正确')
    root=HERE/'data'/('ig-'+user)
    source=None
    require(not args.reels or args.action=='discover','--reels 仅用于 discover')
    if args.action not in ('init','add','restore'):require((root/'archive.sqlite').is_file(),'未建库')
    if args.action in ('init','restore'):require(not (root/'archive.sqlite').exists(),'已有库')
    if args.action=='discover':
        require(args.arg and (root/'archive.sqlite').is_file(),'仅发现已有库，请给出新清单的绝对路径')
        with lock(root):discover(root,user,Path(args.arg),'reels' if args.reels else 'posts')
        return
    if args.action=='append-grid':
        require(args.arg and (root/'archive.sqlite').is_file(),'只允许向已有库追加')
        links=grid_links(Path(args.arg),user)
        if not links:
            print('没有新增链接');return
    if args.action=='restore':
        state=Path(__file__).resolve().parents[3]/'accounts'/user
        require((state/'progress.json').is_file(),'未找到账号恢复清单')
        def load(name):return json.loads((state/name).read_text('utf-8-sig'))
        q=load('queue.json');c=load('completed.json');s=load('progress.json')
        require(s['account']==user and len(q)==s['total'] and len(c)==s['complete'] and s['remaining']==len(q)-len(c),'快照总数不符')
        require([r['shortcode'] for r in q[len(c):len(c)+20]]==s['planned_ids'],'下批不符')
        require(len({r['shortcode'] for r in q})==len(q),'短码重复')
        checked=[]
        for n in range(1,s['completed_batch']+1):
            docs=load(f'batches/{n:02}/posts.json')
            require(1<=len(docs)<=20,'批次大小异常')
            checked.extend(dict(position=p['grid_position'],shortcode=p['id'],batch=n) for p in docs)
        require(c==checked,'已完成记录不符')
        for i,r in enumerate(q,1):
            require(r['position']==i and cleanurl(r['url'])[0]==r['shortcode'],'队列不符')
            if i<=len(c):require(c[i-1]['position']==i and c[i-1]['shortcode']==r['shortcode'],'已归档短码不符')
    with lock(root):
        if args.action=='restore':require(not (root/'archive.sqlite').exists(),'已有库')
        a=Archive(root,source,user)
        try:
            if args.action=='restore':
                with a.db:
                    for r in q:a.add(r['url'],r['shortcode'])
                    for r in c:a.db.execute("update posts set batch=?,status='remote' where id=?",(r['batch'],r['shortcode']))
                a.report()
            elif args.action=='menu':
                b=a.report()['next_batch']
                if b and input('输入批号以准备该批，回车退出：').strip()==str(b) and input('确认联网采集本批？输入 YES 才会开始：').strip()=='YES':
                    a.run(b,Anonymous())
            elif args.action in ('init','status'):a.report()
            elif args.action in ('add','append-grid'):
                if args.action=='add':
                    links=[s.strip() for s in Path(args.arg).read_text('utf-8-sig').splitlines() if s.strip()]
                with a.db:print('新增',sum(a.add(s) for s in links))
                a.report()
            elif args.action=='browser':browser_part(a,int(args.arg))
            elif args.action=='export':a.export(int(args.arg))
            else:
                b=int(args.arg)
                require(b==a.plan()[0] and b>a.floor and a.plan()[1],'本批已归档或批号不匹配；不联网')
                a.run(b,Anonymous())
        finally:a.db.close()
if __name__=='__main__':
    try:main()
    except KeyboardInterrupt:print('已暂停。用相同的批号恢复。');sys.exit(130)
    except Exception as e:
        reason=str(e) if type(e) in (ValueError,RuntimeError,FileNotFoundError) else '访问或处理未成功，检查网络、页面或文件状态。'
        print('停止：',type(e).__name__,re.sub(r'https?://\S+','[链接]',reason)[:200]);sys.exit(1)



