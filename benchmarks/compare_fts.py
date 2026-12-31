"""Compare the actual search function with and without FTS prefiltering on two temporary copies."""
import argparse,contextlib,gc,importlib.util,sqlite3,sys,tempfile,json,shutil
from pathlib import Path
from benchmark import QUERIES,summarize
def compare(script,db,runs):
    spec=importlib.util.spec_from_file_location('thv_local',script)
    mod=importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    with tempfile.TemporaryDirectory() as folder:
        paths=[Path(folder)/f'{n}.sqlite' for n in [0,1]]
        for i,path in enumerate(paths):
            shutil.copyfile(db,path)
            with contextlib.closing(sqlite3.connect(path)) as c:
                if c.execute("SELECT value FROM metadata WHERE key='fts5_trigram'").fetchone()[0]!='1':
                    raise RuntimeError("This comparison requires a trigram index")
                if not i:
                    c.execute("UPDATE metadata SET value='0' WHERE key='fts5_trigram'")
                    c.commit()
        args=argparse.Namespace(scene=None,tag=[],channel='私聊转发',view=[],allow_other_shot=False,batch=[],group_of=None,group=None,post=None,exclude_id=[],strict_status=False,require_mood=False,mood=[],require_interaction=False,interaction=[],q=['麦克风'],visible=[],exclude_text=[],all_terms=False,no_diversity=False,limit=5)
        times=[[],[]]
        for iteration in range(runs+1):
            rs=[None,None]
            for i in ([0,1] if iteration%2==0 else [1,0]):
                gc.collect()
                rs[i]=mod.search(paths[i],args)
                if iteration: times[i].append(rs[i]['elapsed_ms'])
            if not rs[1]['fts5_trigram'] or rs[0]['results']!=rs[1]['results'] or rs[0]['match_count']!=rs[1]['match_count']:
                raise RuntimeError("Comparison failed")
        gc.collect()
        return dict(runs_per_mode=runs,warmup_per_mode=1,query=QUERIES[2][1],matches=rs[1]['match_count'],same_top5=True,off=summarize(times[0]),on=summarize(times[1]))
if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('script',type=Path)
    p.add_argument('db',type=Path)
    p.add_argument('--runs',type=int,default=30)
    args=p.parse_args()
    if args.runs<1: p.error('runs must be positive')
    print(json.dumps(compare(args.script,args.db,args.runs),ensure_ascii=False,indent=2))
