// CommonJS entry point. Inject the host's Notion and command adapters.
module.exports = async function importArchive(cfg, tools, report = () => {}) {
  const ds = cfg.dataSource
  const must = (ok,msg) => { if (!ok) throw Error(msg) }
  must(/^collection:\/\/[a-f0-9-]+$/i.test(ds) && /^view:\/\/[a-f0-9-]+$/i.test(cfg.allView), 'set dataSource and allView')
  const write = ['import','resume'].includes(cfg.mode)
  must(write || ['plan','audit'].includes(cfg.mode), 'mode: plan | audit | import | resume')
  const shell = s => "'" + s.replaceAll("'", "'\"'\"'") + "'"
  async function py(op,input={}) {
    const cmd = 'python3 '+shell(cfg.scripts+'/archive.py')+' '+op+' '+shell(cfg.work)+
      " <<'ARCHIVE_INPUT'\n"+JSON.stringify(input)+"\nARCHIVE_INPUT"
    let z = await tools.exec_command({cmd,max_output_tokens:950000,yield_time_ms:25000})
    let raw = z.output
    while(z.session_id) {
      z=await tools.write_stdin({session_id:z.session_id,chars:'',max_output_tokens:950000,yield_time_ms:25000})
      raw+=z.output
    }
    must(z.exit_code===0,op==='send'?'upload failed or uncertain; inspect receipts and limit':op+' failed '+raw.slice(-250))
    return JSON.parse(raw)
  }
  const m=await py('snapshot',{offset:0})
  while(m.rows.length<m.total) {
    const more=await py('snapshot',{offset:m.rows.length})
    must(more.rows.length,'truncated manifest')
    m.rows.push(...more.rows)
  }
  must(cfg.batch===m.batch, 'batch mismatch')
  const rows=m.rows, posts=m.posts, prefix=m.batch.split('-').at(-1)
  must(m.policy==='external-originals-v2'&&rows.every(r=>r.files.length<=1&&!r.files.some(f=>/\.zip$/i.test(f.name))),
       '旧版清单请保留，另建目录重新预检，按固定编号核对后再续传')
  const wanted = new Set(rows.map(x=>x.id))
  const pid=s=>String(s).split('?')[0].split('/').pop().replaceAll('-','').toLowerCase()
  const uuid=s=>/^[0-9a-f]{32}$/.test(pid(s))
  const plain=s=>String(s??'').replace(/<br\s*\/?>/gi,'\n').replace(/\\([\\_~#*.[\]!()|>-])/g,'$1')
  const esc=s=>String(s??'').replaceAll('&','&amp;').replaceAll('<','&lt;').replaceAll('>','&gt;')
    .replace(/([\\*_~[\]])/g,'\\$1').replace(/\r?\n/g,'<br />')
  const date=p=>p.utc.replace('T',' ').replace('Z',' UTC')
  const link=id=>'https://app.notion.com/p/'+pid(id)
  const cap=p=>'<b>原文</b>\n\n'+(esc(p.original)||'（未收录配文）')+'\n\n<b>中文</b>\n\n'+
    (esc(p.zh)||'（未收录译文）')+(p.note?'\n\n<span color="gray">译注　'+esc(p.note)+'</span>':'')+
    Object.entries(p.extra||{}).filter(([k,v])=>k!=='author'||v!==cfg.author)
    .map(([k,v])=>'\n\n'+({author:'作者',music:'配乐',location:'地点',collaborators:'合作账号'}[k])+
      '　'+esc(typeof v==='string'?v:JSON.stringify(v))).join('')
  const fn=name=>'mcp__codex_apps__notion_'+(['fetch','query_data_sources'].includes(name)?'':'notion_')+name
  async function call(name,arg,raw=false) {
    must(typeof tools[fn(name)]==='function','unavailable '+name)
    const out=await tools[fn(name)]({...arg,...(cfg.workspace?{workspace:cfg.workspace}:{})})
    const first=out.content?.[0]
    let v=out.structuredContent??first?.text
    if(typeof v==='string') {try{v=JSON.parse(v)}catch{}}
    if(out.isError||v?.error_code||v?.error)
      throw Error(name+' '+(v?.error_code||v?.error?.code||'failed')+'; check connector before retry')
    return raw?first:v
  }
  const get=async id=>{
    const p=await call('fetch',{id})
    must(typeof p?.text==='string'&&!p.truncated&&!p.unknown_block_count,'incomplete fetch '+id)
    return p
  }
  const schema=await get(ds)
  const state=JSON.parse(schema.text.match(/<data-source-state>([\s\S]*?)<\/data-source-state>/)?.[1]||'{}').schema
  const fields={画面:'title',编号:'text',帖子:'text',文件:'text',顺序:'number',原帖:'url',发布日期:'date',配文:'text',图片:'file',批次:'select',分析状态:'select',类型:'select'}
  for(const [k,v] of Object.entries(fields)) must(state?.[k]?.type===v,'check schema '+k)
  const viewURL=cfg.allView
  const view=async url=>{
    const v=await get(url)
    const obj=JSON.parse(v.text.match(/<view [^>]*>([\s\S]*?)<\/view>/)?.[1]||'{}')
    must(obj.dataSourceUrl===ds,'wrong view data source')
    return obj
  }
  const globalView=await view(viewURL)
  must(!globalView.advancedFilter&&!globalView.filter&&!globalView.subsetFilter&&!globalView.quickFilters?.length,'need unfiltered all-batches view')
  async function query(url) {
    let cursor, items=[], seen=new Set()
    do {
      const v=await call('query_data_sources',{data:{mode:'view',view_url:url,filter_properties:'all',
        page_size:100,...(cursor?{start_cursor:cursor}:{})}})
      must(Array.isArray(v.results),'query unavailable')
      items.push(...v.results)
      cursor=v.has_more?v.next_cursor:null
      must(!v.has_more||(cursor&&!seen.has(cursor)),'bad cursor')
      seen.add(cursor)
    }while(cursor)
    return items
  }
  const all=await query(viewURL)
  const keyed=new Map(), orders=new Map(), conflicts=[], missing=[], wrongBatch=[]
  for(const item of all) {
    const id=plain(item.编号)
    if(!id) {conflicts.push('unidentified gallery row');continue}
    if(keyed.has(id)) conflicts.push('duplicate '+id)
    if(orders.has(item.顺序)) conflicts.push('duplicate order '+item.顺序)
    if(item.批次===m.batch&&!wanted.has(id)) conflicts.push('extra '+id)
    keyed.set(id,item)
    orders.set(item.顺序,id)
  }
  function differences(r,item,isNew=false) {
    const p=posts[r.post], diff=[]
    const meta={编号:r.id,顺序:r.order,批次:m.batch,帖子:p.id,原帖:r.url,类型:r.kind,文件:r.path,
      'date:发布日期:start':p.utc.slice(0,10),配文:p.original}
    if(isNew) Object.assign(meta,{画面:r.short+'　待分析',分析状态:'待分析'})
    for(const [k,v] of Object.entries(meta)) if(plain(item[k])!==String(v)) diff.push(k)
    if(!uuid(item.url)) diff.push('page')
    if(!plain(item.画面).startsWith(r.short)) diff.push('short')
    if(!isNew&&r.state.page&&pid(r.state.page)!==pid(item.url)) diff.push('page changed')
    let files=JSON.stringify(item.图片||'')
    try{files=decodeURIComponent(files)}catch{}
    if(['照片','仅封面'].includes(r.kind)) {
      if(!files.includes(r.files[0].name)) diff.push('图片')
    }else if(item.图片&&String(item.图片)!=='[]') diff.push('unexpected image')
    return diff
  }
  for(const r of rows) {
    const item=keyed.get(r.id)
    if(item&&item.批次!==m.batch){wrongBatch.push(r.id);continue}
    if(item) {
      const diff=differences(r,item)
      if(diff.length) conflicts.push(r.id+' '+diff.join(','))
      r.page=pid(item.url)
    } else {
      missing.push(r)
      if(orders.has(r.order)) conflicts.push('occupied '+r.order)
      if(r.state.page||r.state.status==='建卡结果待核对') conflicts.push('verify uncertain write '+r.id)
    }
  }
  const preview={...m.summary,all:all.length,existing:rows.length-missing.length-wrongBatch.length,
    new:missing.length,crossBatch:wrongBatch,conflicts}
  if(cfg.mode==='plan') return preview
  if((conflicts.length||wrongBatch.length)&&cfg.mode==='audit') return {...preview,ok:false}
  must(!conflicts.length&&!wrongBatch.length,'conflict; run plan '+JSON.stringify([...conflicts,...wrongBatch].slice(0,5)))
  if(write) {
    must(cfg.notionPrivateVerified===true,'verify private Notion destination first')
    must(!m.summary.warnings.length||cfg.warningsReviewed===true,'review preflight warnings')
    must(!posts.some(p=>p.original&&!p.zh),'complete translations in a local working copy')
    for(const [key,val] of [['批次',m.batch],['分析状态','待分析'],...Array.from(new Set(rows.map(r=>r.kind)),k=>['类型',k])])
      must(state[key].options.some(o=>o.name===val),'missing select option '+val)
    for(const name of ['create_file_upload','create_pages','update_page','get_file_content'])
      must(typeof tools[fn(name)]==='function','missing '+name)
    await call('fetch',{id:'notion://docs/notion-flavored-markdown-spec'})
  }
  must([cfg.home,cfg.index,cfg.progress].every(uuid)&&new Set([cfg.home,cfg.index,cfg.progress].map(pid)).size===3,'set three distinct page IDs')
  const home=await get(cfg.home)
  if(write){
    must(uuid(cfg.albumRoot),'set albumRoot')
    const albumRoot=pid(cfg.albumRoot)
    const direct=home.text.match(/<ancestor-path>\s*<parent-page url="([^"]+)"/)?.[1]
    must(pid(direct)===albumRoot,'相册首页必须直接位于指定的相册目录下，请核对父页面')
  }
  must(cfg.homeTitle&&home.title===cfg.homeTitle&&[cfg.index,cfg.progress].every(id=>home.text.replaceAll('-','').includes(pid(id))),'check home and children')
  let index=await get(cfg.index), progress=await get(cfg.progress)
  must(index.title.includes('原帖')&&index.title.includes(prefix)&&progress.title.includes(m.batch)&&progress.title.includes('进度'),'wrong index or progress')
  const batchView=await view(cfg.batchView)
  const filter=batchView.advancedFilter
  must(filter?.filters?.length===1&&filter.filters[0].property==='批次'&&filter.filters[0].operator==='enum_is'&&
       filter.filters[0].value.value===m.batch&&batchView.sorts?.[0]?.property==='顺序'&&batchView.sorts[0].direction==='ascending','need batch-only sorted table')
  if(write) {
    // Persist a compact baseline of other batches locally. Never store signed URLs.
    const old=all.filter(t=>t.批次!==m.batch)
    for(let off=0; off<Math.max(1,old.length); off+=25) {
      const chunk=old.slice(off,off+25).map(t=>[plain(t.编号),pid(t.url),t.顺序,t.类型,
        JSON.stringify(t.图片||'').replace(/https?:\/\/[^" ]+\?[^" ]+/g,s=>s.split('?')[0])])
      await py('baseline',{rows:chunk,end:off+25>=old.length,count:old.length})
    }
  }
  const snapshot=async list=>{
    for(let j=0;j<list.length;j+=40) await py('checkpoint',list.slice(j,j+40).map(r=>({id:r.id,...r.state})))
  }
  const mark=async(list,status,error='')=>{
    for(const r of list) Object.assign(r.state,{status,error,...(r.page?{page:r.page}:{})})
    await snapshot(list)
  }
  const add=async(id,content)=>{
    must(write,'read only')
    const res=await call('update_page',{page_id:id,command:'insert_content',position:{type:'end'},content})
    must(pid(res.page_id)===pid(id),'unknown append result; reread page')
  }
  const sample=async r=>{
    const p=posts[r.post]
    const page=await get(r.page), body=page.text.split('<content>')[1]?.split('</content>')[0]||''
    const props=JSON.parse(page.text.match(/<properties>([\s\S]*?)<\/properties>/)?.[1]||'{}')
    must(plain(props.编号)===r.id&&body.includes(r.short)&&body.includes(r.url)&&body.includes(p.utc.slice(0,10)), 'body '+r.id)
    const norm=s=>plain(s).replaceAll('&amp;','&').replaceAll('&lt;','<').replaceAll('&gt;','>')
    must(norm(body).includes(p.original)&&norm(body).includes(p.zh),'caption '+r.id)
    const refs=Array.from(body.matchAll(/<(image|video|file) source="(notion-file-block:\/\/[^"]+)"/g))
    // Legacy cards may still contain separately archived ZIPs. Never change or re-upload them.
    if(r.readingCopy&&refs.length>1&&refs[0][1]==='image'&&refs.slice(1).every(x=>x[1]==='file'&&x[2].includes(r.id)&&x[2].includes('.zip'))) refs.splice(1)
    must(refs.length===r.files.length,'media block count '+r.id)
    if(!refs.length) must(body.includes('缺视频')||body.includes('视频待补'),'missing slot text')
    for(let i=0;i<refs.length;i++) {
      const ref=refs[i][2], f=r.files[i]
      must(refs[i][1]===(i?'file':r.kind==='完整视频'?'video':'image'),'block type '+r.id)
      if(!i&&refs[i][1]==='image') {
        const id=ref.split('?')[0].split('/').pop()
        must(JSON.stringify(props.图片).includes(id),'different image reference '+r.id)
      }
      const file=await call('get_file_content',{file:ref},true)
      const b=file.data??file.resource?.blob
      must(b&&b.length===4*Math.ceil(f.size/3),'bytes or derivative mismatch '+f.name)
      for(let offset=0;offset<f.size;offset+=450000) {
        const part=await py('part',{name:f.name,offset})
        must(part===b.slice(offset/3*4,offset/3*4+600000),'byte mismatch '+f.name)
      }
    }
    r.state.sample=refs.length?(r.readingCopy?'阅读副本一致':'原件一致'):'已核对缺失说明'
    await snapshot([r])
  }
  function card(r) {
    const p=posts[r.post], title=r.short+'　待分析', label=r.short+' · '+r.kind
    const props={画面:title,顺序:r.order,编号:r.id,批次:m.batch,分析状态:'待分析',类型:r.kind,
      帖子:p.id,文件:r.path,原帖:r.url,配文:esc(p.original),'date:发布日期:start':p.utc.slice(0,10),'date:发布日期:is_datetime':0}
    const f=r.files[0], large=!!r.readingCopy
    let top='<b>'+label+'</b>　未取得视频文件或封面，保留原始页位。'
    if(f) {
      const tag=r.kind==='完整视频'?'video':'image'
      if(tag==='image') props.图片=[{type:'file_upload',file_upload:{id:f.receipt.id}}]
      top='<'+tag+' source="'+f.receipt.source+'">'+label+(large?' · 原尺寸阅读副本（JPEG 重新编码）':'')+'</'+tag+'>'
      if(r.kind==='仅封面') top+='\n\n仅存封面，未取得视频。'
    }
    let content=top+'\n\n[第 '+r.seq+' 格]('+r.url+')　/　共 '+p.count+' 格　·　[原帖]('+p.url+')　·　'+date(p)+
      '\n\n'+cap(p)+'\n\n---\n\n编号　<code>'+r.id+'</code>'
    if(f) content+='\n\n原文件　'+esc(r.path)+(r.dims?'　·　'+r.dims+' px':'')
    if(large) content+='\n\n原件由用户保存在原始 ZIP 中。此页仅存同分辨率阅读副本。\n\n原始大小　'+r.size+' 字节　·　副本大小　'+f.size+' 字节\n\n原件 SHA-256　<code>'+r.sha+'</code>\n\n副本 SHA-256　<code>'+f.sha+'</code>'
    return {properties:props,content}
  }
  const block=(p,k,items)=>{
    const counts=['照片','完整视频','仅封面','缺视频'].map(t=>t+' '+items.filter(r=>r.kind===t).length).join('　·　')
    return '<toggle heading="h3">\n'+prefix+'-'+String(k+1).padStart(2,'0')+'　'+p.utc.slice(0,10)+'　·　'+items.length+
      ' 格\n\n[Instagram 原帖]('+p.url+')　·　'+date(p)+'\n\n'+counts+'　·　<code>'+p.id+'</code>\n\n'+
      cap(p)+'\n\n'+items.map(r=>'<mention url="'+link(r.page)+'" />　'+r.kind).join('<br />')+'\n</toggle>'
  }
  async function checkIndex(fix) {
    index=await get(cfg.index)
    const sections=Array.from(index.text.matchAll(/<toggle\b[^>]*>([\s\S]*?)<\/toggle>/g),x=>x[1])
    const pending=[]
    let complete=0
    for(const [k,p] of posts.entries()) {
      const rr=rows.filter(r=>r.post===k)
      const found=sections.filter(s=>s.includes(p.url))
      must(found.length<=1,'duplicate index '+p.id)
      if(rr.some(r=>!r.page)) {
        must(!found.length,'incomplete existing section '+p.id)
        continue
      }
      if(!found.length) {pending.push(block(p,k,rr));continue}
      const s=found[0]
      const order=Array.from(s.matchAll(/<mention url="([^"]+)"/g),x=>pid(x[1]))
      const decoded=plain(s).replaceAll('&amp;','&').replaceAll('&lt;','<').replaceAll('&gt;','>')
      must(s.includes(date(p))&&decoded.includes(p.original)&&decoded.includes(p.zh)&&
           order.join()===rr.map(r=>r.page).join(),'index mismatch '+p.id)
      complete++
    }
    must(sections.length===complete,'unrecognised toggle in index')
    if(pending.length&&fix) {
      for(let i=0;i<pending.length;i+=3) await add(cfg.index,pending.slice(i,i+3).join('\n\n'))
      return checkIndex(false)
    }
    must(!pending.length,'missing index sections '+pending.length)
    if(complete===posts.length)
      must(sections.every((s,k)=>s.includes(posts[k].url)),'post order mismatch')
    return complete
  }
  async function verifyRows(fresh=[]) {
    const list=await query(cfg.batchView)
    const expected=rows.filter(r=>r.page)
    must(list.length===expected.length,'batch count changed; rerun plan')
    for(const [j,r] of expected.entries()) {
      const t=list[j], diff=differences(r,t,fresh.includes(r))
      must(!diff.length&&pid(t.url)===r.page,'check '+r.id+' '+diff.join(','))
    }
    return list.length
  }
  const log=async message=>{
    const live=await get(cfg.progress)
    if(!live.text.includes(message)) await add(cfg.progress,'- '+message)
    const after=await get(cfg.progress)
    must(after.text.includes(message),'verify progress before continuing')
    report(message)
  }
  const sampleSet=()=>{
    const chosen=new Set()
    for(const [k] of posts.entries()) {
      const pics=rows.filter(r=>r.post===k&&r.files.length===1&&r.kind==='照片')
      if(pics.length) chosen.add(pics.sort((a,b)=>a.size-b.size)[0])
    }
    for(const t of ['照片','仅封面','完整视频','缺视频']) {
      const r=rows.find(r=>r.kind===t)
      if(r) chosen.add(r)
    }
    const copy=rows.find(r=>r.readingCopy)
    if(copy) chosen.add(copy)
    return [...chosen]
  }
  async function finish() {
    const total=await verifyRows()
    const sections=await checkIndex(false)
    const selected=cfg.deep?rows:sampleSet()
    for(const r of selected) await sample(r)
    const end=await query(viewURL)
    const latest=new Map(end.map(t=>[plain(t.编号),t]))
    const stable=t=>JSON.stringify([pid(t.url),t.顺序,t.类型,t.图片])
    must(latest.size===end.length&&end.length===all.length+missing.length,'global count changed')
    for(const t of all) {
      const now=latest.get(plain(t.编号))
      must(now&&stable(now)===stable(t),'existing data changed '+plain(t.编号))
    }
    must(total===m.total&&sections===posts.length,'audit incomplete')
    const result={ok:true,batch:m.batch,positions:total,posts:sections,all:end.length,created:write?missing.length:0,
      attachments:rows.reduce((n,r)=>n+r.files.length,0),readFiles:selected.reduce((n,r)=>n+r.files.length,0),
      counts:m.summary.counts,oversize:m.summary.large}
    if(write) await log('已验收 '+total+' 格，原帖 '+sections+' 条。回读比对 '+result.readFiles+' 个文件，统一图库 '+end.length+' 条。')
    return result
  }
  const groupSize=cfg.size??10, max=cfg.groups??1
  must(Number.isInteger(groupSize)&&groupSize>=1&&groupSize<=12&&Number.isInteger(max)&&max>0,'invalid group limits')
  if(!write&&missing.length) return {...preview,ok:false,missing:missing.map(r=>r.id)}
  const existing=rows.filter(r=>r.page)
  let active=[]
  try {
    await verifyRows()
    await mark(existing,'属性已核验')
    if(!write) return await finish()
    if(existing.length&&existing.length<m.total) {
      const note='续传核对 '+existing.length+' / '+m.total+' 格　·　以数据库当前编号为准'
      if(!progress.text.includes(note)) await log(note)
    }
    const first=existing.find(r=>r.kind==='照片'&&!r.readingCopy)||existing.find(r=>r.kind==='照片')
    if(first&&!['原件一致','阅读副本一致'].includes(first.state.sample)) await sample(first)
    const todo=[...missing]
    const test=todo.find(r=>r.kind==='照片'&&!r.readingCopy)||todo.find(r=>r.kind==='照片')||todo.find(r=>r.files.length)
    const needPilot=!first && !!test
    const create=async group=>{
      const before=await query(cfg.batchView)
      must(before.length===rows.filter(r=>r.page).length&&!before.some(t=>group.some(r=>plain(t.编号)===r.id)),
        'batch changed; reconcile before upload')
      const q=group.slice(), errors=[]
      async function worker() {
        while(q.length&&!errors.length) {
          const r=q.shift()
          try {
            for(const f of r.files) {
              if(f.receipt&&f.receipt.sha===f.sha&&Date.now()-Date.parse(f.receipt.uploaded)<15*60000&&
                  (!f.receipt.expires||Date.parse(f.receipt.expires)>Date.now()+60000)) continue
              const ticket=await call('create_file_upload',{filename:f.name})
              must(ticket?.upload_url&&ticket.upload_headers,'missing upload ticket')
              f.receipt=await py('send',{ticket,name:f.name})
            }
            await mark([r],r.files.length?'已上传待建卡':'待建占位')
          } catch(e) {errors.push([r,e])}
        }
      }
      await Promise.all(Array.from({length:Math.min(4,group.length)},worker))
      if(errors.length) {
        for(const [r,e] of errors) await mark([r],'上传待复核',e.message.slice(0,160))
        throw Error('upload '+errors[0][0].id+' '+errors[0][1].message)
      }
      const pages=group.map(card)
      await mark(group,'建卡结果待核对')
      const res=await call('create_pages',{parent:{data_source_id:ds.slice(13)},pages,allow_async:false})
      for(const t of res?.pages||[]) {
        const r=group.find(r=>r.id===plain(t.properties?.编号))
        if(r&&uuid(t.id)) r.page=pid(t.id)
      }
      await mark(group.filter(r=>r.page),'已建卡待核验')
      must(group.every(r=>r.page),'partial creation; reconcile by fixed ID')
      let total
      for(let tries=0;tries<3;tries++) {
        try {total=await verifyRows(group);break}
        catch(e){if(tries===2)throw e; await new Promise(done=>setTimeout(done,1500*(tries+1)))}
      }
      const chosen=group.find(r=>r.files.length===1)||group[0]
      await sample(chosen)
      await mark(group,'属性已核验')
      await py('export')
      await log('已核验 '+total+' / '+m.total+' 格　·　'+group[0].short+' 至 '+group.at(-1).short+'　·　本组 '+group.length+' 格')
      await checkIndex(true)
    }
    await checkIndex(true)
    for(let step=0;todo.length&&step<max;step++) {
      active=needPilot&&step===0?todo.splice(todo.indexOf(test),1):todo.splice(0,groupSize)
      await create(active)
      active=[]
      if(needPilot&&step===0) break
    }
    if(todo.length) return {batch:m.batch,checked:m.total-todo.length,left:todo.length,next:todo[0].id}
    return await finish()
  } catch(e) {
    const msg=String(e.message).replace(/https?:\/\/\S+/g,'[URL]').slice(0,170)
    for(const r of active) r.state.error=msg
    if(active.length) await snapshot(active)
    if(write) try {await log('待复核　'+(active[0]?.short||m.batch)+'　请先按固定编号比对数据库和本地清单。')}catch{}
    throw Error(msg)
  } finally {
    await py('export')
  }
}
