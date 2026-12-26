"""Exercise only the local wizard with synthetic data and a temporary vault."""
import argparse
import json
import tempfile
import threading
from pathlib import Path
from unittest.mock import patch
from playwright.sync_api import sync_playwright
from vcshare import state, web, obsidian


def main():
    p=argparse.ArgumentParser();p.add_argument('--output',required=True,type=Path);args=p.parse_args()
    args.output.mkdir(parents=True,exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='vcshare-ui-') as tmp:
        base=Path(tmp);home=base/'app';vault=base/'演示笔记库';(vault/'.obsidian').mkdir(parents=True)
        def sample(url,cfg):
            job=state.private_dir(home/'jobs'/'demo')
            return {'job':str(job),'title':'演示：先定义问题，再验证结果','segments':2,'subtitle_kind':'synthetic-test'}
        installer={'name':'Obsidian-1.2.3.exe','url':'https://github.com/obsidianmd/obsidian-releases/releases/download/v1.2.3/Obsidian-1.2.3.exe','version':'v1.2.3'}
        with patch('vcshare.state.discover_vaults',return_value=[{'name':'演示笔记库','path':str(vault)}]),patch('vcshare.collect.prepare',side_effect=sample),patch('vcshare.obsidian.release',return_value=installer),patch('vcshare.obsidian.pick_folder',return_value={'path':str(vault)}):
            server=web.make_server(home,token='ui-test-only')
            threading.Thread(target=server.serve_forever,daemon=True).start()
            try:
                with sync_playwright() as pw:
                    browser=pw.chromium.launch(headless=True)
                    context=browser.new_context(viewport={'width':1280,'height':1000},permissions=['clipboard-read','clipboard-write'])
                    page=context.new_page();errors=[];page.on('pageerror',lambda e:errors.append(str(e)))
                    page.goto(f'http://127.0.0.1:{server.server_port}/#token=ui-test-only')
                    page.locator('#vault-list option').nth(1).wait_for(state='attached')
                    page.locator('#download-options').evaluate('(el)=>el.open=true')
                    page.select_option('#install-target','windows')
                    page.locator('#resolve-installer').click()
                    page.locator('#installer-link').wait_for(state='visible')
                    assert page.locator('#installer-link').get_attribute('href')==installer['url']
                    page.locator('#download-options').evaluate('(el)=>el.open=false')
                    page.locator('#pick-vault').click()
                    page.get_by_role('status').filter(has_text='已选择库').wait_for(timeout=15000)
                    page.select_option('#vault-list',str(vault))
                    page.locator('#goals').fill('准备产品演示')
                    page.get_by_role('button',name='保存位置',exact=True).click()
                    page.get_by_role('status').filter(has_text='保存位置已就绪').wait_for()
                    assert state.load_config(home)['vault']==str(vault.resolve())
                    assert state.load_config(home)['goals']=='准备产品演示'
                    page.locator('#url').fill('https://www.youtube.com/watch?v=abcdefghijk')
                    page.get_by_role('button',name='测试并准备文字稿').click()
                    page.locator('#result').filter(has_text='synthetic-test').wait_for(timeout=15000)
                    page.locator('#copy-prompt').click()
                    page.get_by_role('status').filter(has_text='已复制').wait_for()
                    assert 'video-collect-share' in page.evaluate('navigator.clipboard.readText()')
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=str(args.output/'wizard-desktop.png'),full_page=True)
                    page.set_viewport_size({'width':390,'height':844})
                    assert page.evaluate('document.documentElement.scrollWidth <= innerWidth')
                    page.screenshot(path=str(args.output/'wizard-mobile.png'),full_page=True)
                    page.locator('#new-vault').evaluate('(el)=>el.closest("details").open=true')
                    new_vault=base/'新建独立库'
                    page.locator('#new-vault').fill(str(new_vault))
                    page.locator('#create-vault').click()
                    page.get_by_role('status').filter(has_text='新库已创建并配置').wait_for()
                    assert (new_vault/'.obsidian').is_dir()
                    assert state.load_config(home)['vault']==str(new_vault.resolve())
                    assert not errors,errors
                    browser.close()
            finally:server.shutdown();server.server_close()
    result={'wizard_interactions':'passed','installer_selection':'passed','folder_picker_mock':'passed','new_vault_creation':'passed','synthetic_prepare':'passed','copy_next_prompt':'passed',
            'desktop_overflow':False,'mobile_overflow':False,'browser_console_errors':0,
            'real_platform_login_tested':False,'real_vaults_used':False}
    (args.output/'ui-result.json').write_text(json.dumps(result,indent=2)+'\n')
    print(json.dumps(result))


if __name__=='__main__':main()
