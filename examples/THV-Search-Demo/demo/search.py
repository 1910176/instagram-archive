#!/usr/bin/env python3
"""Public demo. Synthetic records only. The search function is unchanged.
Python 3.9+; no third-party packages; SQLite FTS5 trigram if available.
"""
import argparse
import collections
import datetime as dt
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import tempfile
import time
import unicodedata

VERSION = "1.0"
SOURCE = "synthetic"
VIEW = "demo"
GALLERY = "https://example.invalid/gallery"
HERE = Path(__file__).resolve().parent
DEFAULT_DB = HERE / "demo.sqlite"
TAG_FIELDS = {"scene_tag":"场景标签", "mood":"视觉氛围",
              "interaction":"互动情境", "channel":"可用方式"}
FIELDS = {
    "stable_id":"编号", "batch":"批次", "sequence":"顺序",
    "post_shortcode":"帖子", "notion_url":"url", "source_url":"原帖",
    "post_date":"date:发布日期:start", "media_type":"类型", "title":"画面",
    "scene":"场景", "viewpoint":"视角", "details":"画面细节", "mood_text":"氛围",
    "plot_use":"剧情用法", "plot_cue":"剧情联想", "continuity_group":"同场景组",
    "continuity_note":"连续性提示", "caption":"配文", "source_filename":"文件",
    "source_status":"分析状态", "legacy_use":"配图", "close_look":"细看",
}
CHANNELS = ["私聊随拍","私聊转发","动态","叙事插图"]
FRESH_VIEW = {"自拍","镜中","眼前"}
BATCHES = {"DEMO-01"}

def val(x):
    return str(x or "").strip()

def norm(x):
    return unicodedata.normalize("NFKC", val(x)).casefold()

def as_list(x):
    if isinstance(x, str):
        if not x.strip(): return []
        try: x = json.loads(x)
        except json.JSONDecodeError:
            raise ValueError("Expected a Notion multi-select JSON array")
    if not x: return []
    if not isinstance(x, list):
        raise ValueError("Expected a Notion multi-select list")
    return list(dict.fromkeys(val(v) for v in x if val(v)))

def canonical_id(x):
    # Notion query renders Markdown escapes inside identifiers; keep original separately.
    return val(x).replace(chr(92)+"_", "_").replace(chr(92)+"-", "-")

def normalize(row):
    d={key: val(row.get(source)) for key,source in FIELDS.items()}
    d["source_stable_id"]=d["stable_id"]
    d["source_post_shortcode"]=d["post_shortcode"]
    for field in ("stable_id","post_shortcode","source_filename"):
        d[field]=canonical_id(d[field])
    d["sequence"] = int(float(row["顺序"]))
    d["close_look"] = int(row.get("细看") in (True,"__YES__",1))
    if not d["stable_id"] or not d["notion_url"] or not d["batch"] or not d["post_shortcode"]:
        raise ValueError("Missing stable ID, card URL, batch or post shortcode")
    if not d["notion_url"].startswith(("https://example.invalid/",)):
        raise ValueError("Use synthetic example.invalid links for this demo")
    d["has_image"] = int(bool(row["has_image"])) if "has_image" in row else int(bool(as_list(row.get("图片"))))
    for kind, key in TAG_FIELDS.items():
        d[kind] = as_list(row.get(key))
    # Do not manufacture a native annotation status. Legacy inference is explicit.
    complete = all(d[k] for k in ("title","scene","details","plot_use","plot_cue","continuity_note",
                                   "scene_tag","mood","interaction","channel")) and d["scene"]!="待补"
    d["index_tier"] = ("verified_fields" if d["source_status"]=="已分析" and complete
                       else "legacy_fields" if not d["source_status"] and complete
                       else "partial_or_pending")
    d["eligible"] = int(d["media_type"]=="照片" and d["has_image"] and
        d["legacy_use"]!="留档" and d["index_tier"]!="partial_or_pending")
    return d

def read_snapshot(path):
    p=Path(path)
    if p.is_dir():
        rows=[]
        for f in sorted(p.glob("part-*.json")):
            rows.extend(json.loads(f.read_text(encoding="utf-8")))
        if not rows: raise ValueError("No part-*.json snapshot chunks")
        return rows, {}
    obj=json.loads(p.read_text(encoding="utf-8"))
    if isinstance(obj,list): return obj,{}
    if isinstance(obj,dict) and isinstance(obj.get("rows"),list): return obj["rows"],obj
    raise ValueError("Snapshot must be an array or an object with rows")

def read_conn(path):
    p=Path(path).resolve()
    if not p.is_file(): raise FileNotFoundError(p)
    c=sqlite3.connect(p.as_uri()+"?mode=ro",uri=True)
    c.row_factory=sqlite3.Row
    return c

def build(snapshot, db, markdown=None, expect_count=None, allow_partial=False, allow_shrink=False):
    raw, meta=read_snapshot(snapshot)
    if meta.get("pagination_complete") is False and not allow_partial:
        raise ValueError("Snapshot pagination is incomplete")
    if meta.get("row_count") is not None and len(raw)!=meta["row_count"]:
        raise ValueError("Snapshot declared row count disagrees with actual count")
    if expect_count is None:
        expect_count=meta.get("row_count")
    if expect_count is None and not allow_partial:
        raise ValueError("Provide --expect-count from the complete pagination, or a validated snapshot object")
    if expect_count is not None and len(raw)!=expect_count:
        raise ValueError(f"Expected {expect_count} rows; got {len(raw)}")
    rows=[normalize(r) for r in raw]
    for key in ("stable_id","notion_url"):
        if len({r[key] for r in rows})!=len(rows):
            raise ValueError(f"Duplicate {key} in snapshot")
    if len({(r["batch"],r["sequence"]) for r in rows})!=len(rows):
        raise ValueError("Duplicate batch/sequence")
    if not allow_partial and not BATCHES.issubset({r["batch"] for r in rows}):
        raise ValueError("Expected DEMO-01")
    rows.sort(key=lambda r:(r["batch"],r["sequence"],r["stable_id"]))
    dest=Path(db).resolve(); dest.parent.mkdir(parents=True,exist_ok=True)
    if dest.exists() and not allow_shrink:
        with read_conn(dest) as old:
            previous=old.execute("SELECT count(*) FROM materials").fetchone()[0]
            if len(rows)<previous:
                raise ValueError(f"Snapshot shrank from {previous} to {len(rows)}; verify before using --allow-shrink")
    # Build into a temporary database; never leave an incomplete replacement.
    fd,tmp=tempfile.mkstemp(prefix=".thv-build-",suffix=".sqlite",dir=dest.parent);os.close(fd)
    c=sqlite3.connect(tmp)
    try:
        text_cols=[k for k in FIELDS if k not in ("sequence","close_look")]+["source_stable_id","source_post_shortcode"]
        c.executescript("PRAGMA foreign_keys=ON; PRAGMA journal_mode=DELETE;"
           "CREATE TABLE metadata(key TEXT PRIMARY KEY, value TEXT NOT NULL);"
           "CREATE TABLE materials(id INTEGER PRIMARY KEY,"+
           ",".join(f"{k} TEXT NOT NULL"+(" UNIQUE" if k in ("stable_id","notion_url") else "") for k in text_cols)+
           ", sequence INTEGER NOT NULL, close_look INTEGER NOT NULL, has_image INTEGER NOT NULL,"
           " index_tier TEXT NOT NULL, eligible INTEGER NOT NULL, UNIQUE(batch,sequence));"
           "CREATE TABLE tags(material_id INTEGER REFERENCES materials(id), kind TEXT NOT NULL, tag TEXT NOT NULL,"
           " PRIMARY KEY(material_id,kind,tag)) WITHOUT ROWID;"
           "CREATE INDEX tags_lookup ON tags(kind,tag,material_id);"
           "CREATE INDEX materials_scene ON materials(eligible,scene,viewpoint);"
           "CREATE INDEX materials_group ON materials(continuity_group);"
           "CREATE INDEX materials_post ON materials(post_shortcode,sequence);")
        fts=True
        try:
            c.execute("CREATE VIRTUAL TABLE search_fts USING fts5(search_text, content='', tokenize='trigram')")
        except sqlite3.OperationalError:
            fts=False
        keys=list(FIELDS)+["source_stable_id","source_post_shortcode","has_image","index_tier","eligible"]
        for r in rows:
            rid=c.execute("INSERT INTO materials("+",".join(keys)+") VALUES("+",".join("?" for _ in keys)+")",
                          [r[k] for k in keys]).lastrowid
            tags=[(rid,k,v) for k in TAG_FIELDS for v in r[k]]
            c.executemany("INSERT INTO tags VALUES(?,?,?)",tags)
            if fts:
                doc=norm("\n".join([r["title"],r["details"],
                      " ".join([r["scene"],r["viewpoint"],r["mood_text"]]+[x for k in TAG_FIELDS for x in r[k]]),
                      r["plot_use"]+" "+r["plot_cue"],r["continuity_note"]+" "+r["continuity_group"]]))
                c.execute("INSERT INTO search_fts(rowid,search_text) VALUES(?,?)",(rid,doc))
        stamp=meta.get("exported_at") or dt.datetime.now(dt.timezone.utc).isoformat()
        source_hash=hashlib.sha256(json.dumps(raw,ensure_ascii=False,sort_keys=True,separators=(",",":")).encode()).hexdigest()
        c.executemany("INSERT INTO metadata VALUES(?,?)",{"schema_version":VERSION,"source":SOURCE,"source_view":VIEW,
          "source_snapshot_utc":stamp,"row_count":str(len(rows)),"snapshot_sha256":source_hash,
          "fts5_trigram":str(int(fts)),"complete_snapshot":str(int(not allow_partial))}.items())
        c.commit()
        c.execute("VACUUM")
        assert c.execute("PRAGMA integrity_check").fetchone()[0]=="ok"
        assert not c.execute("PRAGMA foreign_key_check").fetchall()
        assert c.execute("SELECT count(*) FROM materials").fetchone()[0]==len(rows)
        if fts: assert c.execute("SELECT count(*) FROM search_fts").fetchone()[0]==len(rows)
        c.close()
        os.replace(tmp,dest)
    finally:
        c.close()
        if os.path.exists(tmp): os.unlink(tmp)
    if markdown: write_markdown(dest,markdown)
    return stats(dest)

def stats(db):
    with read_conn(db) as c:
        m=dict(c.execute("SELECT key,value FROM metadata"))
        by=[dict(r) for r in c.execute("""SELECT batch, count(*) AS total,
          sum(media_type='照片') AS photos, sum(media_type='缺视频') AS missing_video,
          sum(media_type='仅封面') AS cover_only, sum(eligible) AS candidates,
          sum(eligible=1 AND index_tier='legacy_fields') AS legacy_candidates,
          sum(eligible=1 AND index_tier='verified_fields') AS analyzed_candidates
          FROM materials GROUP BY batch ORDER BY batch""")]
        return {"metadata":m,"batches":by,
                "total":sum(x["total"] for x in by),"photos":sum(x["photos"] for x in by),
                "candidates":sum(x["candidates"] for x in by),
                "missing_video":sum(x["missing_video"] for x in by),
                "cover_only":sum(x["cover_only"] for x in by)}

def get_tags(c,ids):
    if not ids: return {}
    # Query tags with one join-independent scan, avoid variable-count platform limits.
    wanted=set(ids); out=collections.defaultdict(lambda:collections.defaultdict(list))
    for rid,kind,tag in c.execute("SELECT material_id,kind,tag FROM tags ORDER BY material_id,kind,tag"):
        if rid in wanted: out[rid][kind].append(tag)
    return out

def token_list(values):
    return list(dict.fromkeys(norm(x) for v in (values or []) for x in re.split(r"[\s,，、;；]+",v) if norm(x)))

def clipped(s,n=340):
    return s if len(s)<=n else s[:n-1]+"…"

def result_row(r,t,score=None,matched=None):
    out={k:r[k] for k in ("stable_id","batch","sequence","post_shortcode","title","scene","viewpoint",
                            "post_date","index_tier","source_status","notion_url","source_url","continuity_group")}
    out.update({"scene_tags":t.get("scene_tag",[]),"moods":t.get("mood",[]),
                "channels":t.get("channel",[]),"interactions":t.get("interaction",[]),
                "details":clipped(r["details"]),"plot_use":r["plot_use"],"plot_cue":clipped(r["plot_cue"]),
                "continuity_note":clipped(r["continuity_note"])})
    if score is not None: out.update(score=round(score,3),matched=matched)
    return out

def search(db, args):
    start=time.perf_counter()
    with read_conn(db) as c:
        for kind, values in (("mood",args.mood),("interaction",args.interaction)):
            known={x[0] for x in c.execute("SELECT DISTINCT tag FROM tags WHERE kind=?",(kind,))}
            unknown=set(values)-known
            if unknown: return {"results":[],"reason":f"未知标签 {sorted(unknown)}；改用真实标签或 --q","elapsed_ms":round((time.perf_counter()-start)*1000,2)}
        where=["m.eligible=1"]; params=[]
        def add(sql,*p): where.append(sql);params.extend(p)
        def require_tag(kind,tag):
            add("EXISTS(SELECT 1 FROM tags t WHERE t.material_id=m.id AND t.kind=? AND t.tag=?)",kind,tag)
        for tag in args.tag: require_tag("scene_tag",tag)
        if args.scene:
            add("(scene=? OR EXISTS(SELECT 1 FROM tags t WHERE t.material_id=m.id AND t.kind='scene_tag' AND t.tag=?))",args.scene,args.scene)
        if args.channel:
            require_tag("channel",args.channel)
            if args.channel=="私聊随拍" and not args.allow_other_shot:
                add("viewpoint IN ('自拍','镜中','眼前')")
        if args.view: add("viewpoint IN ("+",".join("?" for _ in args.view)+")",*args.view)
        if args.batch: add("batch IN ("+",".join("?" for _ in args.batch)+")",*args.batch)
        if args.group_of:
            ref=c.execute("SELECT continuity_group FROM materials WHERE stable_id=?",(canonical_id(args.group_of),)).fetchone()
            if not ref or not ref[0]:
                return {"results":[],"reason":"ID has no confirmed continuity group; do not invent one.","elapsed_ms":round((time.perf_counter()-start)*1000,2)}
            if args.group and args.group!=ref[0]:
                raise ValueError("Conflicting group and group-of")
            args.group=ref[0]
            args.exclude_id.append(args.group_of)
        if args.group: add("continuity_group=?",args.group)
        if args.post: add("post_shortcode=?",canonical_id(args.post))
        if args.exclude_id: add("stable_id NOT IN ("+",".join("?" for _ in args.exclude_id)+")",*[canonical_id(x) for x in args.exclude_id])
        if args.strict_status: add("index_tier='verified_fields'")
        if args.require_mood:
            for t in args.mood: require_tag("mood",t)
        if args.require_interaction:
            for t in args.interaction: require_tag("interaction",t)
        candidates=list(c.execute("SELECT m.* FROM materials m WHERE "+" AND ".join(where),params))
        hard_count=len(candidates)
        terms=token_list(args.q)
        visible=token_list(args.visible)
        blocked=token_list(args.exclude_text)
        # Use trigram FTS to locate phrases >=3 chars. Short Chinese terms use exact substring.
        fts_available=c.execute("SELECT value FROM metadata WHERE key='fts5_trigram'").fetchone()[0]=="1"
        fts_hits={}
        if fts_available:
            for t in terms:
                if len(t)>=3:
                    phrase='"'+t.replace('"','""')+'"'
                    try:
                        fts_hits[t]={rid for (rid,) in c.execute("SELECT rowid FROM search_fts WHERE search_fts MATCH ?",(phrase,))}
                    except sqlite3.OperationalError as exc:
                        if "no such module" not in str(exc).lower() and "no such tokenizer" not in str(exc).lower(): raise
                        fts_available=False; fts_hits={}; break
        if fts_hits and args.all_terms:
            needed=set.intersection(*fts_hits.values())
            candidates=[r for r in candidates if r["id"] in needed]
        elif fts_hits and len(fts_hits)==len(terms):
            possible=set.union(*fts_hits.values())
            candidates=[r for r in candidates if r["id"] in possible]
        tags=get_tags(c,[r["id"] for r in candidates])
        scored=[]
        for r in candidates:
            t=tags[r["id"]]
            shown=norm(" ".join([r["title"],r["details"],r["scene"],r["viewpoint"]]+t.get("scene_tag",[])))
            if any(v not in shown for v in visible) or any(v in shown or v in norm(r["continuity_note"]) for v in blocked): continue
            fields=[(norm(r["title"]),5),(norm(r["details"]),4),
                    (norm(" ".join([r["scene"],r["viewpoint"],r["mood_text"]]+[x for k in TAG_FIELDS for x in t.get(k,[])])),3),
                    (norm(r["plot_use"]+" "+r["plot_cue"]),2),
                    (norm(r["continuity_note"]+" "+r["continuity_group"]),1)]
            found={}
            for term in terms:
                # FTS matches are candidate evidence; substring check is authoritative for both long and short terms.
                weights=[weight for txt,weight in fields if term in txt]
                if weights:
                    found[term]=max(weights)+0.15*(len(weights)-1)
            if terms and ((args.all_terms and len(found)!=len(terms)) or not found): continue
            matched_mood=[v for v in args.mood if v in t.get("mood",[])]
            matched_interaction=[v for v in args.interaction if v in t.get("interaction",[])]
            score=(sum(found.values()) + 2*len(matched_mood) + 2*len(matched_interaction)
                + (0.15 if r["index_tier"]=="verified_fields" else 0)
                + (0.15 if r["close_look"] else 0)
                + (0.10 if args.scene and args.scene==r["scene"] else 0)
                - (0.30 if r["viewpoint"]=="待补" else 0))
            scored.append((score,r,t,{"keywords":list(found),"moods":matched_mood,"interactions":matched_interaction}))
        scored.sort(key=lambda x:(-x[0],x[1]["batch"],x[1]["sequence"],x[1]["stable_id"]))
        selected=[]
        group_counts=collections.Counter()
        # Diversity on generic scans; explicit group/post searches keep all linked candidates.
        for score,r,t,m in scored:
            g=r["continuity_group"] or r["post_shortcode"]
            if not args.group and not args.post and not args.no_diversity and group_counts[g]>=2: continue
            selected.append(result_row(r,t,score,m));group_counts[g]+=1
            if len(selected)>=args.limit: break
        return {"source_snapshot_utc":c.execute("SELECT value FROM metadata WHERE key='source_snapshot_utc'").fetchone()[0],
                "fts5_trigram":fts_available,"hard_filter_count":hard_count,"fts_candidate_count":len(candidates),"match_count":len(scored),
                "returned":len(selected),"elapsed_ms":round((time.perf_counter()-start)*1000,2),
                "results":selected,"note":"候选仅基于文字索引；使用前打开 Notion 核对真实原图、拍摄视角与剧情连续性。不足时不凑数。"}

def lookup(db, stable_id):
    with read_conn(db) as c:
        r=c.execute("SELECT * FROM materials WHERE stable_id=?",(canonical_id(stable_id),)).fetchone()
        if not r: return {"found":False,"stable_id":stable_id}
        t=get_tags(c,[r["id"]])[r["id"]]
        out=result_row(r,t);out.update(found=True,eligible=bool(r["eligible"]),media_type=r["media_type"],has_image=bool(r["has_image"]),source_stable_id=r["source_stable_id"])
        return out

def md_escape(val):
    return str(val or "").replace("|","｜").replace("\n"," ").replace("\r"," ")

def write_markdown(db,path):
    report=stats(db)
    with read_conn(db) as c:
        rows=list(c.execute("SELECT * FROM materials WHERE eligible=1 ORDER BY batch,sequence"))
        tags=get_tags(c,[r["id"] for r in rows])
        lines=["# THV-Search｜轻量图库检索备选索引","",
              f"快照：{report['metadata']['source_snapshot_utc']}｜{report['total']} 格，{report['photos']} 张照片，{report['candidates']} 个常规检索候选。",
              f"合成数据，无真实图片或链接。缺视频、仅封面、留档及未完整标注的照片不进入下列候选列表，完整记录保存在 SQLite。",
              "", "## 使用说明",
              "- 仅叙事确有配图机会时检索。优先 demo.sqlite + search.py；无法使用 Python/SQLite 时，在本文件按关键词、场景、视角、用途和同场景组搜索，不必通读。",
              "- 先按场景、用途、连续性和视角硬筛，再按氛围与关键词排序。打开候选的 Notion 卡片核对实际图片；不修改原图、不虚构画面。短期重复用图通过稳定 ID 排除。",
              "- 首批缺少明确分析状态的完整字段标注以“旧版”区分，不等同于源库已标记完成。未核实相片视角不能当作即时自拍。",
              "- 标签缩写：随＝私聊随拍，转＝私聊转发，动＝动态，叙＝叙事插图。",
              "", "## 批次计数", "", "|批次|总格|照片|候选|缺视频|仅封面|","|---|---:|---:|---:|---:|---:|"]
        for b in report["batches"]:
            lines.append(f"|{b['batch']}|{b['total']}|{b['photos']}|{b['candidates']}|{b['missing_video']}|{b['cover_only']}|")
        prev=None
        abbr={"私聊随拍":"随","私聊转发":"转","动态":"动","叙事插图":"叙"}
        for r in rows:
            if r["batch"]!=prev:
                prev=r["batch"];lines.extend(["",f"## {prev}",""])
            t=tags[r["id"]]
            marker="；旧版" if r["index_tier"]=="legacy_fields" else ""
            parts=[r["scene"],r["viewpoint"],"、".join(t.get("scene_tag",[])), "、".join(t.get("mood",[])),
                   "用途:"+"".join(abbr.get(x,x) for x in t.get("channel",[])),
                   "互动:"+"、".join(t.get("interaction",[])), "剧情:"+r["plot_use"]]
            if r["continuity_group"]: parts.append("组:"+r["continuity_group"])
            lines.append(f"- [{r['stable_id']}]({r['notion_url']}) · {md_escape(r['title'])} ｜{md_escape('；'.join(parts))}{marker}")
        Path(path).write_text("\n".join(lines)+"\n",encoding="utf-8")

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db",default=str(DEFAULT_DB),help="SQLite path (default beside this script)")
    sub=parser.add_subparsers(dest="cmd",required=True)
    b=sub.add_parser("build",help="Atomically rebuild from a paginated complete Notion JSON snapshot")
    b.add_argument("snapshot");b.add_argument("--expect-count",type=int);b.add_argument("--markdown")
    b.add_argument("--allow-partial",action="store_true",help="Explicitly allow incomplete/test batches")
    b.add_argument("--allow-shrink",action="store_true",help="Allow verified intentional record deletion")
    sub.add_parser("stats")
    l=sub.add_parser("lookup",help="Find the stable photo/card ID, including noneligible inventory");l.add_argument("stable_id")
    q=sub.add_parser("search")
    q.add_argument("--q",action="append",default=[],help="Space-separated keywords, at least one by default")
    q.add_argument("--all-terms",action="store_true")
    q.add_argument("--visible",action="append",default=[],help="Required literal visual details (all words)")
    q.add_argument("--exclude-text",action="append",default=[],help="Exclude records containing these literal visible terms")
    q.add_argument("--scene");q.add_argument("--tag",action="append",default=[])
    q.add_argument("--mood",action="append",default=[]);q.add_argument("--interaction",action="append",default=[])
    q.add_argument("--require-mood",action="store_true");q.add_argument("--require-interaction",action="store_true")
    q.add_argument("--channel",choices=CHANNELS)
    q.add_argument("--view",action="append",default=[]);q.add_argument("--allow-other-shot",action="store_true")
    q.add_argument("--batch",action="append",default=[]);q.add_argument("--group");q.add_argument("--group-of")
    q.add_argument("--post");q.add_argument("--exclude-id",action="append",default=[])
    q.add_argument("--strict-status",action="store_true",help="Exclude legacy-field inferred candidates")
    q.add_argument("--no-diversity",action="store_true")
    q.add_argument("--limit",type=int,choices=range(1,11),default=5)
    a=parser.parse_args()
    if a.cmd=="build": out=build(a.snapshot,a.db,a.markdown,a.expect_count,a.allow_partial,a.allow_shrink)
    elif a.cmd=="stats": out=stats(a.db)
    elif a.cmd=="lookup": out=lookup(a.db,a.stable_id)
    else: out=search(a.db,a)
    print(json.dumps(out,ensure_ascii=False,indent=2))
if __name__=="__main__": main()
