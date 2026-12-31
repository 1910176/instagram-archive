"""Offline test using synthetic posts only."""
from pathlib import Path
import unittest, subprocess, sys, tempfile, socket, sqlite3, zipfile, hashlib, importlib.util, shutil, json
def blocked(*args):raise AssertionError('network attempted')
ROOT=Path(__file__).resolve().parents[1]
here=ROOT/'skills/instagram-archive/scripts'
spec=importlib.util.spec_from_file_location('archive',here/'archive.py')
module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
Archive=module.Archive
from PIL import Image
class Fake:
    def __init__(self):self.calls=[];self.stop=True
    def post(self,code,url):
        assert code.startswith('example')
        ty=['image','video','image'] if code=='example00' else ['image']
        media=[dict(asset_id=f'IG-{code}-{i:02}',type=t,sequence=i,path=None,platform_id=i,source_url=url,status='pending') for i,t in enumerate(ty,1)]
        return (dict(id=code,source_url=url,author='@testonly',collaborators=[],text_original='测试\n🌱',text_zh=None,published_at='2026-01-01T03:00:00Z',card_path=f'posts/instagram/2026/{code}/post.md',media=media,media_expected=len(media),image_count=ty.count('image'),video_count=ty.count('video')), [m['asset_id'] for m in media])
    def image(self,aid,path):
        if self.stop and aid.endswith('-03'):
            self.stop=False
            raise InterruptedError('simulated')
        self.calls.append(aid);Image.new('RGB',(32,32),'navy').save(path,format='JPEG')
def run():
    with tempfile.TemporaryDirectory() as tmp:
        root=Path(tmp)
        checks=root/'workspace/data/ig-testonly';a=Archive(checks,None,'testonly');reader=Fake()
        with a.db:
            for i in range(21):assert a.add(f'https://www.instagram.com/p/example{i:02}/')
            assert not a.add('https://www.instagram.com/reel/example00/')
        try:a.run(1,reader)
        except InterruptedError:pass
        else:raise AssertionError('not interrupted')
        assert len(reader.calls)==1
        a.db.close()
        a=Archive(checks,None,'testonly')
        a.run(1,reader)
        assert len(reader.calls)==len(set(reader.calls))==21
        assert a.report()['planned_ids']==['example20']
        try:a.run(1,reader)
        except ValueError:pass
        else:raise AssertionError('crossed batch')
        assert len(reader.calls)==21
        assert a.db.execute('pragma integrity_check').fetchone()[0]=='ok'
        with zipfile.ZipFile(checks/'testonly-01.zip') as z:
            posts=list(map(json.loads,z.read('posts.jsonl').decode().splitlines()))
            assert len(posts)==20 and posts[0]['media'][1]['path'] is None
            for p in posts:
                for m in p['media']:
                    if m['path']:assert hashlib.sha256(z.read(m['path'])).hexdigest()==m['sha256']
        (checks/'batch-01/translations.json').write_text(json.dumps({p['id']:'测试' for p in posts}),encoding='utf8')
        a.export(1);a.report();a.db.close()
        sys.path.insert(0,str(here))
        import deliver, checkpoint
        deliver.ROOT=root/'workspace'
        deliver.build('testonly',1,root/'stage')
        shutil.copyfile(root/'stage/testonly-01.verify.json',checks/'testonly-01.verify.json')
        report=checkpoint.inspect(deliver.ROOT,'testonly',True)
        assert not report['review'] and report['complete']==20 and report['remaining']==1
        print('PASS: one interruption, exact restart, no image redownload, ZIP and 20-post stop')
        importer=ROOT/'skills/notion-archive-import/scripts/archive.py'
        cmd=[sys.executable,importer,'prepare',root/'import','--archive',checks/'testonly-01.zip',
             '--batch','SAMPLE-01','--start','1']
        summary=json.loads(subprocess.check_output(cmd))
        assert summary['positions']==22 and summary['counts']['照片']==21
        assert summary['counts']['缺视频']==1
        assert summary==json.loads(subprocess.check_output(cmd))
        row=json.loads((root/'import/manifest.json').read_text(encoding='utf-8'))['rows'][2]
        assert row['short']=='01-01.03' and row['order']==103

class ArchiveTest(unittest.TestCase):
    def test_resume_and_import(self):
        from unittest.mock import patch
        with patch.object(socket.socket,'connect',blocked):
            run()

if __name__=='__main__': unittest.main()
