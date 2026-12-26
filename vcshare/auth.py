import os
import threading
import time
from pathlib import Path
from . import state

SITES={'xiaohongshu':'https://www.xiaohongshu.com/','youtube':'https://www.youtube.com/'}


def site_cookies(platform,cookies):
    suffix='.xiaohongshu.com' if platform=='xiaohongshu' else '.youtube.com'
    return [c for c in cookies if c.get('domain','').lstrip('.')==suffix[1:] or c.get('domain','').endswith(suffix)]


def save_cookies(home,platform,cookies,user_agent=''):
    selected=site_cookies(platform,cookies)
    if not selected:raise ValueError('没有该站点会话，请先在打开的独立窗口完成登录。')
    auth=state.private_dir(Path(home)/'auth')
    state.write_json(auth/(platform+'.json'),{'cookies':selected,'user_agent':user_agent,'saved_at':time.time()})
    if platform=='youtube':
        lines=['# Netscape HTTP Cookie File']
        for c in selected:
            domain=c['domain'];expires=int(max(0,c.get('expires',0)))
            name,value=c['name'],c['value']
            if any('\t' in s or '\n' in s or '\r' in s for s in (domain,name,value)):continue
            lines.append('\t'.join([domain,'TRUE' if domain.startswith('.') else 'FALSE',c.get('path','/'),
                                   'TRUE' if c.get('secure') else 'FALSE',str(expires),name,value]))
        state.atomic_write(auth/'youtube.txt','\n'.join(lines)+'\n')
    return len(selected)


class LoginManager:
    def __init__(self,home):
        self.home=Path(home);self.states={};self.events={};self.lock=threading.Lock()

    def status(self):
        with self.lock:
            return {site:{'status':self.states.get(site,{}).get('status','saved' if (self.home/'auth'/f'{site}.json').exists() else 'not_connected'),
                          'message':self.states.get(site,{}).get('message','')} for site in SITES}

    def start(self,platform):
        if platform not in SITES:raise ValueError('不支持的登录平台。')
        with self.lock:
            if self.states.get(platform,{}).get('status') in ('opening','waiting'):return
            self.events[platform]=threading.Event();self.states[platform]={'status':'opening','message':'正在打开独立登录窗口'}
        threading.Thread(target=self._worker,args=(platform,),daemon=True).start()

    def finish(self,platform):
        with self.lock:
            event=self.events.get(platform)
            if not event:raise ValueError('请先点击登录。')
            event.set()

    def _worker(self,platform):
        context=None
        try:
            os.environ['PLAYWRIGHT_BROWSERS_PATH']=str(self.home/'browsers')
            from playwright.sync_api import sync_playwright
            with sync_playwright() as p:
                profile=state.private_dir(self.home/'browser'/platform)
                context=p.chromium.launch_persistent_context(str(profile),headless=False,
                            args=['--no-default-browser-check'],viewport={'width':1100,'height':800})
                page=context.pages[0] if context.pages else context.new_page()
                page.goto(SITES[platform],wait_until='domcontentloaded',timeout=45000)
                with self.lock:self.states[platform]={'status':'waiting','message':'请本人完成扫码或登录，再点击“保存此会话”'}
                while not self.events[platform].is_set():
                    if not context.pages:raise ValueError('登录窗口已关闭，请重新打开。')
                    page.wait_for_timeout(400)
                cookies=context.cookies([SITES[platform]])
                save_cookies(self.home,platform,cookies,page.evaluate('navigator.userAgent'))
                with self.lock:self.states[platform]={'status':'saved','message':'会话已保存；请测试采集确认是否可用'}
                context.close()
        except Exception as e:
            message='登录窗口未能打开。请先安装登录浏览器组件，再重试。' if 'Executable' in str(e) or isinstance(e,ImportError) else '未能保存会话，请完成登录或重新打开窗口后重试。'
            with self.lock:self.states[platform]={'status':'error','message':message}
            if context:
                try:context.close()
                except Exception:pass
