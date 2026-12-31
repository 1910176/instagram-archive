"""Time the local search CLI, excluding DB provisioning and any image fetch."""
from pathlib import Path
import argparse, json, math, platform, sqlite3, statistics, subprocess, sys, time

QUERIES = [
    ('夜街', ['--scene','街头','--tag','夜景','--channel','叙事插图','--q','路灯 散步 街道','--mood','安静','--mood','电影感']),
    ('夜街排除军装', ['--scene','街头','--tag','夜景','--channel','叙事插图','--q','路灯 散步 街道','--mood','安静','--mood','电影感','--exclude-text','军装 迷彩']),
    ('转发麦克风', ['--channel','私聊转发','--q','麦克风']),
    ('早安自拍', ['--channel','私聊随拍','--view','自拍','--interaction','道早安','--q','头发 睡醒']),
    ('随拍要求他拍', ['--channel','私聊随拍','--view','他拍']),
    ('不存在的地点', ['--q','火星殖民基地']),
]
def run(script, db, opts):
    start = time.perf_counter()
    raw = subprocess.check_output([sys.executable,str(script),'--db',str(db),'search',*opts,'--limit','5'])
    wall = (time.perf_counter()-start)*1000
    return json.loads(raw),wall

def summarize(values):
    return {'median_ms':round(statistics.median(values),2),
            'p95_ms':round(sorted(values)[math.ceil(len(values)*.95)-1],2)}

if __name__=='__main__':
    p=argparse.ArgumentParser()
    p.add_argument('script',type=Path)
    p.add_argument('db',type=Path)
    p.add_argument('--runs',type=int,default=20)
    args=p.parse_args()
    if args.runs<1: p.error('runs must be positive')
    timings=[]
    for name,opts in QUERIES:
        ref,_=run(args.script,args.db,opts)
        elapsed=[]; wall=[]
        for _ in range(args.runs):
            r,t=run(args.script,args.db,opts)
            if r['results']!=ref['results']: raise RuntimeError('Non-deterministic top results')
            elapsed.append(r['elapsed_ms']); wall.append(t)
        report={k:ref[k] for k in ['hard_filter_count','fts_candidate_count','match_count','returned']}
        report.update(name=name,search=summarize(elapsed),cli=summarize(wall))
        timings.append(report)
    print(json.dumps(dict(python=platform.python_version(),sqlite=sqlite3.sqlite_version,
        platform=platform.system(),warmup_per_query=1,runs_per_query=args.runs,
        queries=timings),ensure_ascii=False,indent=2))
