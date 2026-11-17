"""API-returned identity binding, including drafts absent from release listings."""
import copy,hashlib,importlib.util,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch

spec=importlib.util.spec_from_file_location('publication',Path(__file__).resolve().parents[1]/'scripts/qualify_immutable_release.py')
publication=importlib.util.module_from_spec(spec);spec.loader.exec_module(publication)

class PublicationIdentity(unittest.TestCase):
    def setUp(self):
        self.tmp=tempfile.TemporaryDirectory();self.addCleanup(self.tmp.cleanup)
        self.root=Path(self.tmp.name);self.bundle=self.root/'qualification.zip';self.bundle.write_bytes(b'retained-qualification-bytes')
        self.notes=self.root/'notes.txt';self.notes.write_text('Project-controlled qualification')
        self.repo='JROChub/model-gate-action';self.commit='a'*40;self.tag='qualification-case'
        self.release={'id':312,'draft':True,'tag_name':self.tag,'target_commitish':self.commit,
            'upload_url':'https://uploads.github.com/repos/'+self.repo+'/releases/312/assets{?name,label}'}
        self.asset={'id':817,'name':self.bundle.name,'size':self.bundle.stat().st_size,
            'digest':'sha256:'+hashlib.sha256(self.bundle.read_bytes()).hexdigest()}
    def create(self):return publication.create_draft(self.repo,self.tag,self.commit,self.bundle,self.notes)
    def test_creation_and_upload_use_returned_ids_without_listing_or_tag_lookup(self):
        calls=[]
        def api(*args):
            calls.append(args)
            if len(calls)==1:
                body=json.loads(Path(args[-1]).read_bytes())
                self.assertIs(body['draft'],True);self.assertEqual(body['target_commitish'],self.commit)
                return json.dumps(self.release)
            self.assertTrue(args[3].startswith('https://uploads.github.com/repos/'+self.repo+'/releases/312/assets?'))
            self.assertEqual(Path(args[-1]).read_bytes(),self.bundle.read_bytes())
            return json.dumps(self.asset)
        with patch.object(publication,'gh',side_effect=api):
            release,asset=self.create()
        self.assertEqual((release['id'],asset['id']),(312,817));self.assertEqual(len(calls),2)
    def test_wrong_release_or_upload_authority_deny_before_sending_artifact(self):
        for field,value in [('id',True),('draft',False),('tag_name','other'),('target_commitish','b'*40),
                ('upload_url','https://untrusted.example/assets'),
                ('upload_url','https://uploads.github.com/repos/other/repository/releases/312/assets{?name,label}')]:
            bad={**self.release,field:value}
            with self.subTest(field=field),patch.object(publication,'gh',return_value=json.dumps(bad)) as api:
                with self.assertRaises(ValueError):self.create()
                self.assertEqual(api.call_count,1)
    def test_returned_asset_must_match_actual_uploaded_bytes(self):
        for field,value in [('id',False),('name','other.zip'),('size',1),('digest','sha256:'+'0'*64)]:
            with self.subTest(field=field),patch.object(publication,'gh',side_effect=[json.dumps(self.release),json.dumps({**self.asset,field:value})]):
                with self.assertRaises(ValueError):self.create()

if __name__=='__main__':unittest.main()
