"""Exercise public release checks without invoking git or gh."""
import importlib.util
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch
import json

script = Path(__file__).resolve().parents[1] / 'skills/instagram-archive/scripts/publish.py'
spec = importlib.util.spec_from_file_location('publisher', script)
pub = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pub)
public = dict(id=1516857758, full_name='1910176/visual-archive-search',
              private=False, visibility='public', permissions={'push': True})


class PublishTest(TestCase):
    def test_public_only(self):
        with patch.object(pub, 'api', return_value=public):
            pub.require_public()
        for change in [dict(private=True), dict(visibility='private'), dict(id=1),
                       dict(full_name='other/project'), dict(permissions={'push': False})]:
            with self.subTest(change=change), patch.object(pub, 'api', return_value=public | change):
                with self.assertRaises(ValueError):
                    pub.require_public()

    def test_release_checks(self):
        with TemporaryDirectory() as folder:
            stage = Path(folder)
            f = stage / 'thv-11.zip'
            f.write_bytes(b'offline example')
            checksum = pub.digest(f)
            pub.save(stage / 'batches/11/assets.json',
                     [dict(name=f.name, bytes=f.stat().st_size, sha256=checksum)])
            release = dict(tag_name='thv-11', id=2, assets=[], draft=True, html_url='mock')
            def api(path, *args):
                if not path:
                    return public
                self.assertIn(path, ('/releases', '/releases/2'))
                if 'PATCH' in args:
                    self.assertEqual(len(release['assets']), 1)
                    release['draft'] = False
                return release

            def gh(*args):
                if args[0]=='api':
                    return json.dumps([[release]] if release['assets'] else [[]])
                self.assertEqual(args, ('release','upload','thv-11',str(f),'-R',pub.REPO))
                self.assertTrue(release['draft'])
                release['assets'].append(dict(name=f.name, state='uploaded', size=f.stat().st_size,
                                              digest='sha256:'+checksum))

            with patch.object(pub, 'api', api), patch.object(pub, 'gh', gh):
                pub.publish(11, [f], stage)
                self.assertFalse(release['draft'])
                pub.publish(11, [f], stage)
                self.assertEqual(len(release['assets']), 1)
                release['assets'][0]['digest']='sha256:wrong'
                with self.assertRaisesRegex(ValueError,'digest mismatch'):
                    pub.publish(11, [f], stage)

    def test_next_batch_after_restore(self):
        """A restored URL may omit the account prefix. Preserve historical queue rows."""
        import sqlite3
        import zipfile
        with TemporaryDirectory() as folder:
            root = Path(folder)
            state, data, stage = root/'state', root/'ig-thv', root/'staged'
            data.mkdir()
            historical = [dict(position=i, shortcode=f'Example{i}',
                               url=f'https://www.instagram.com/thv/p/Example{i}/')
                          for i in range(1,11)]
            pub.save(state/'queue.json',historical)
            pub.save(state/'completed.json',[
                dict(position=i,shortcode=f'Example{i}',batch=i) for i in range(1,11)])
            db = sqlite3.connect(data/'archive.sqlite')
            db.execute('CREATE TABLE posts(pos,id,url,status,batch)')
            db.execute('CREATE TABLE deferred(id)')
            db.executemany('INSERT INTO posts VALUES (?,?,?,?,?)', [
                (i,f'Example{i}',f'https://www.instagram.com/p/Example{i}/',
                 'remote' if i<11 else 'done',i) for i in range(1,12)])
            db.commit()
            db.close()
            archive=data/'thv-11.zip'
            with zipfile.ZipFile(archive,'w') as z:
                z.writestr('posts.jsonl',json.dumps(dict(id='Example11',grid_position=11)))
            pub.save(data/'thv-11.verify.json',dict(
                verification_scope='original_only',account='thv',posts=1,
                packages=[dict(zip=archive.name,sha256=pub.digest(archive),bytes=archive.stat().st_size)]))
            with patch.object(pub,'STATE',state):
                pub.snapshot(data,11,None,stage)
                self.assertEqual(pub.load(stage/'queue.json')[:10],historical)
                self.assertEqual(pub.load(stage/'progress.json')['complete'],11)
                self.assertEqual(pub.load(state/'queue.json'),historical)
                historical[0]['url']=historical[0]['url'].replace('/p/','/reel/')
                pub.save(state/'queue.json',historical)
                with self.assertRaisesRegex(ValueError,'queue divergence'):
                    pub.snapshot(data,11,None,stage)
