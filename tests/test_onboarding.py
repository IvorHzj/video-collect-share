import unittest
from vcshare import obsidian, state, notes
import test_core


class Onboarding(unittest.TestCase):
    setUp=test_core.CoreTests.setUp
    cfg=test_core.CoreTests.cfg
    source=test_core.CoreTests.source
    draft=test_core.CoreTests.draft

    def test_installer_matches_system_and_architecture(self):
        for system,machine,expected in [('Darwin','arm64','mac'),('Darwin','x86_64','mac'),
                ('Windows','ARM64','windows'),('Linux','aarch64','linux-arm64'),
                ('Linux','x86_64','linux-x64'),('Linux','armv7l','')]:
            self.assertEqual(obsidian.recommended(system,machine),expected)

    def test_official_release_selection_never_uses_other_repo(self):
        url='https://github.com/obsidianmd/obsidian-releases/releases/download/v1.2.3/'
        data={'tag_name':'v1.2.3','assets':[{'name':'Obsidian-1.2.3.dmg','browser_download_url':url+'Obsidian-1.2.3.dmg'},
            {'name':'Obsidian-1.2.3-arm64.AppImage','browser_download_url':url+'Obsidian-1.2.3-arm64.AppImage'}]}
        self.assertTrue(obsidian.select_release(data,'linux-arm64')['url'].endswith('-arm64.AppImage'))
        data['assets'][0]['browser_download_url']='https://github.com/unrelated/fake/releases/download/v1.2.3/app.dmg'
        with self.assertRaises(ValueError):obsidian.select_release(data,'mac')
        data['prerelease']=True
        with self.assertRaises(ValueError):obsidian.select_release(data,'linux-arm64')

    def test_new_vault_is_created_and_configured(self):
        target=self.base/'new-vault'
        cfg=state.create_vault(self.home,target,goals='准备本月的产品演示')
        self.assertTrue((target/'.obsidian').is_dir())
        self.assertEqual(cfg['goals'],'准备本月的产品演示')
        self.assertEqual(state.load_config(self.home)['vault'],str(target.resolve()))

    def test_new_vault_never_takes_existing_or_nested_directory(self):
        marker=self.vault/'human.md';marker.write_text('keep')
        for target in [self.vault,self.vault/'nested']:
            with self.assertRaises(ValueError):state.create_vault(self.home,target)
        self.assertEqual(marker.read_text(),'keep')
        self.assertFalse((self.vault/'nested').exists())

    def test_failed_new_vault_configuration_removes_only_empty_creation(self):
        target=self.base/'invalid-config'
        with self.assertRaises(ValueError):state.create_vault(self.home,target,folder='../outside')
        self.assertFalse(target.exists())
        self.assertFalse((self.home/'config.json').exists())

    def test_grade_a_needs_declared_basis_and_specific_use(self):
        cfg=self.cfg();draft=self.draft();draft['grade']='A'
        with self.assertRaises(ValueError):notes.publish(cfg,self.source(),draft)
        draft.update(classification_basis='configured_use',use_case='在产品演示中校验需求')
        with self.assertRaises(ValueError):notes.publish(cfg,self.source(),draft)
        cfg=state.save_config(self.home,self.vault,'视频摘录',goals='准备产品演示')
        result=notes.publish(cfg,self.source(),draft)
        from pathlib import Path
        self.assertEqual(result['grade'],'A')
        self.assertIn(draft['use_case'],Path(result['note']).read_text())
        guide=state.managed_root(cfg)/'使用与分类说明.md'
        self.assertIn(cfg['goals'],guide.read_text())

    def test_explicit_user_grade_a_does_not_require_configured_goals(self):
        cfg=self.cfg();draft=self.draft();draft.update(grade='A',classification_basis='user_request',use_case='本人要求本条放A级供近期讨论')
        self.assertEqual(notes.publish(cfg,self.source(),draft)['grade'],'A')


if __name__=='__main__':unittest.main()
