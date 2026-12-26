import json
import tempfile
import threading
import unittest
import urllib.request
import urllib.error
from pathlib import Path
from unittest.mock import patch
from vcshare import auth, collect, notes, state, web
import test_core


class Boundaries(unittest.TestCase):
    setUp=test_core.CoreTests.setUp
    cfg=test_core.CoreTests.cfg
    source=test_core.CoreTests.source
    draft=test_core.CoreTests.draft

    def test_config_update_keeps_asr_preference(self):
        cfg=self.cfg();cfg['asr_enabled']=True;cfg['asr_model']='small'
        state.write_json(self.home/'config.json',cfg)
        updated=self.cfg()
        self.assertTrue(updated['asr_enabled'])

    def test_index_links_resolve_from_vault_root(self):
        cfg=self.cfg();result=notes.publish(cfg,self.source(),self.draft())
        index=state.managed_root(cfg)/'索引.md'
        import re
        targets=re.findall(r'\[\[([^|]+)\|',index.read_text())
        self.assertIn(Path(result['note']).relative_to(self.vault.resolve()).as_posix()[:-3],targets)
        for target in targets:self.assertTrue((self.vault/(target+'.md')).is_file())

    def test_asset_download_rejects_other_hosts(self):
        for url in ['https://127.0.0.1/image','https://unrelated.test/a','https://i.ytimg.com.evil.test/a']:
            with self.assertRaises(ValueError):collect.validate_asset_url(url)
        collect.validate_asset_url('https://i.ytimg.com/vi/example/image.jpg')

    def test_symlinked_grade_folder_never_writes_outside(self):
        cfg=self.cfg();root=state.managed_root(cfg);root.mkdir()
        state.write_json(root/'.video-collect-share.json',{'owner':'video-collect-share'})
        outside=self.base/'outside';outside.mkdir()
        (root/'B级').symlink_to(outside,target_is_directory=True)
        with self.assertRaises(ValueError):notes.publish(cfg,self.source(),self.draft())
        self.assertEqual(list(outside.iterdir()),[])

    def test_reserved_read_property_rejected(self):
        with self.assertRaises(ValueError):state.save_config(self.home,str(self.vault),'摘录','来源标识')

    def test_config_never_rewrites_obsidian_types(self):
        self.cfg()
        self.assertFalse((self.vault/'.obsidian/types.json').exists())

    def test_hyphens_in_title_keep_read_and_duplicate_identity(self):
        cfg=self.cfg();d=self.draft();d['title']='example---part'
        result=notes.publish(cfg,self.source(),d);p=Path(result['note'])
        p.write_text(p.read_text().replace('状态: false','状态: true'))
        self.assertTrue(notes.list_notes(cfg)[0]['read'])
        d['title']='another title'
        result=notes.publish(cfg,self.source(),d)
        self.assertTrue(result['duplicate'])

    def test_xhs_cookie_jar_does_not_leak_to_shortlink(self):
        jar=collect.xhs_cookie_jar([{'domain':'.xiaohongshu.com','path':'/','name':'example','value':'private-test','secure':True,'expires':-1}])
        for url in ['https://xhslink.com/o/example','https://www.youtube.com/']:
            req=urllib.request.Request(url);jar.add_cookie_header(req)
            self.assertIsNone(req.get_header('Cookie'))
        req=urllib.request.Request('https://www.xiaohongshu.com/explore/example');jar.add_cookie_header(req)
        self.assertIn('example=private-test',req.get_header('Cookie'))

    def test_video_description_cannot_replace_missing_audio(self):
        from unittest.mock import MagicMock
        cfg=self.cfg();job=self.home/'jobs/video';job.mkdir(parents=True)
        response=MagicMock()
        response.__enter__.return_value=response
        response.geturl.return_value='https://www.xiaohongshu.com/explore/0123456789abcdef01234567'
        response.read.return_value=b'example page'
        opener=MagicMock();opener.open.return_value=response
        note={'noteId':'0123456789abcdef01234567','type':'video','desc':'Only a description'}
        with patch('urllib.request.build_opener',return_value=opener),patch('vcshare.collect.parse_xhs',return_value=note):
            with self.assertRaisesRegex(ValueError,'不能用简介'):
                collect.xiaohongshu(response.geturl.return_value,job,cfg)

    def test_component_install_rejects_other_environment(self):
        with patch('vcshare.web.sys.prefix',str(self.base/'other-env')),patch('vcshare.web.subprocess.run') as run:
            with self.assertRaisesRegex(ValueError,'独立环境'):
                web.install_component(self.home,'browser')
            run.assert_not_called()

    def test_cookie_capture_only_keeps_chosen_site(self):
        cookies=[{'domain':'.youtube.com','name':'test','value':'example','path':'/','secure':True,'expires':-1},
                 {'domain':'.unrelated.test','name':'other','value':'never-save','path':'/'}]
        auth.save_cookies(self.home,'youtube',cookies)
        text=(self.home/'auth/youtube.txt').read_text()
        self.assertNotIn('never-save',text)
        self.assertIn('youtube.com',text)

    def test_cleanup_never_deletes_external_or_symlinked_media(self):
        job=self.home/'jobs/one';job.mkdir(parents=True)
        external=self.base/'original.m4a';external.write_bytes(b'original')
        own=job/'audio.m4a';own.write_bytes(b'temp')
        alias=job/'audio.mp4';alias.symlink_to(external)
        state.write_json(job/'source.json',{'temporary_media':[str(external),str(own),str(alias)]})
        self.assertEqual(collect.clean_owned_media(job),['audio.m4a'])
        self.assertEqual(external.read_bytes(),b'original')
        self.assertTrue(alias.is_symlink())

    def test_failed_transaction_rolls_back_own_files(self):
        cfg=self.cfg();original=notes.checked_write;calls=[]
        def fail(path,content,expected):
            calls.append(path)
            if len(calls)==3:raise OSError('simulated disk error')
            original(path,content,expected)
        with patch('vcshare.notes.checked_write',side_effect=fail):
            with self.assertRaises(OSError):notes.publish(cfg,self.source(),self.draft())
        self.assertEqual(notes.list_notes(cfg),[])
        self.assertFalse((state.managed_root(cfg)/'索引.md').exists())

    def test_concurrent_index_edit_is_kept(self):
        cfg=self.cfg();root=state.managed_root(cfg);root.mkdir()
        state.write_json(root/'.video-collect-share.json',{'owner':'video-collect-share'})
        idx=root/'索引.md';idx.write_text('我的目录\n')
        original=notes.checked_write
        def race(path,content,expected):
            if path==idx:idx.write_text('另一个程序的新内容\n')
            original(path,content,expected)
        with patch('vcshare.notes.checked_write',side_effect=race):
            with self.assertRaises(RuntimeError):notes.publish(cfg,self.source(),self.draft())
        self.assertEqual(idx.read_text(),'另一个程序的新内容\n')
        self.assertEqual(notes.list_notes(cfg),[])

    def test_web_rejects_missing_token_and_cross_origin(self):
        server=web.make_server(self.home,port=0,token='test-token')
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        self.addCleanup(server.server_close);self.addCleanup(server.shutdown)
        base=f'http://127.0.0.1:{server.server_port}'
        with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(base+'/api/status')
        self.assertEqual(error.exception.code,403)
        req=urllib.request.Request(base+'/api/status',headers={'X-VC-Token':'test-token'})
        with urllib.request.urlopen(req) as r:self.assertIn('vaults',json.load(r))
        req=urllib.request.Request(base+'/api/config',data=b'{}',headers={'X-VC-Token':'test-token','Content-Type':'application/json','Origin':'https://evil.test'})
        with self.assertRaises(urllib.error.HTTPError) as error:urllib.request.urlopen(req)
        self.assertEqual(error.exception.code,403)


if __name__=='__main__':unittest.main()
