"""Run from any folder using python3 tests/test_search.py. No network or downloads."""
import contextlib,hashlib,json,sqlite3,subprocess,sys,tempfile,unittest
from pathlib import Path
HERE=Path(__file__).resolve().parents[1]
class Demo(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.db=Path(self.tmp.name)/'index.sqlite'
        self.stats=self.cmd('build',HERE/'examples/sample.json')
    def cmd(self,*args):
        out=subprocess.check_output([sys.executable,HERE/'retrieval/search.py','--db',self.db,*args],stderr=subprocess.STDOUT)
        return json.loads(out)
    def find(self,*args):
        return [x['stable_id'] for x in self.cmd('search',*args)['results']]
    def test_counts(self):
        self.assertEqual((self.stats['total'],self.stats['candidates']),(12,9))
        self.assertFalse(self.cmd('lookup','IG-Sample01-02')['eligible'])
        self.assertTrue(self.cmd('lookup','IG-Sample01-03')['eligible'])
        self.assertFalse(self.cmd('lookup','IG-Sample02-03-C')['eligible'])
        self.assertFalse(self.cmd('lookup','IG-Sample03-02')['eligible'])
    def test_constraints(self):
        self.assertEqual(self.find('--channel','私聊随拍','--view','他拍'),[])
        self.assertEqual(self.find('--q','火星殖民基地'),[])
        self.assertEqual(self.find('--channel','私聊转发','--q','麦克风'),['IG-Sample02-01'])
        self.assertEqual(self.find('--view','自拍','--strict-status'),[])
        self.assertEqual(self.find('--view','自拍'),['IG-Sample03-01'])
    def test_continuity(self):
        opts=['--scene','街头','--tag','夜景','--q','路灯 街道 散步']
        self.assertEqual(self.find(*opts)[0],'IG-Sample01-01')
        self.assertEqual(len(self.find(*opts,'--exclude-text','迷彩')),2)
        self.assertEqual(self.find('--group-of','IG-Sample01-03','--exclude-id','IG-Sample01-04'),['IG-Sample01-05'])
    def test_notion_snapshot(self):
        data=json.loads((HERE/'examples/sample.json').read_text(encoding='utf-8'))
        data['expected_batches']=['ARCHIVE-11']
        for row in data['rows']:
            row['批次']='ARCHIVE-11'
            row['url']=row['url'].replace('example.invalid','www.notion.so')
        src=self.db.with_suffix('.json')
        src.write_text(json.dumps(data),encoding='utf-8')
        with self.assertRaises(subprocess.CalledProcessError):
            self.cmd('build',src)
        self.db=self.db.with_name('archive.sqlite')
        self.assertEqual(self.cmd('build',src)['candidates'],9)
        self.assertEqual(self.find('--batch','ARCHIVE-11','--view','自拍'),['IG-Sample03-01'])

    def test_snapshot(self):
        original=hashlib.sha256(self.db.read_bytes()).hexdigest()
        for defect in ['duplicate','incomplete','shrink','missing_batch','invalid_domain']:
            data=json.loads((HERE/'examples/sample.json').read_text(encoding='utf-8'))
            if defect=='missing_batch': data['expected_batches']=['OTHER-02']
            if defect=='invalid_domain': data['rows'][0]['url']='https://notion.so.invalid/card'
            if defect=='duplicate': data['rows'][0]['编号']=data['rows'][2]['编号']
            if defect=='incomplete': data['pagination_complete']=False
            if defect=='shrink':
                data['rows'].pop()
                data['row_count']-=1
            bad=self.db.with_suffix('.json')
            bad.write_text(json.dumps(data),encoding='utf-8')
            with self.assertRaises(subprocess.CalledProcessError): self.cmd('build',bad)
            self.assertEqual(original,hashlib.sha256(self.db.read_bytes()).hexdigest())
if __name__=='__main__': unittest.main(verbosity=2)
