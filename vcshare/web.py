import importlib.util
import json
import os
import secrets
import subprocess
import sys
import threading
import urllib.parse
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from . import auth, collect, notes, state, obsidian, organization

ROOT=Path(__file__).resolve().parent.parent


def safe_error(error):
    if isinstance(error, ValueError):return str(error)[:300]
    message=str(error).lower()
    if 'sign in' in message or 'bot' in message:return '平台要求登录或人工验证，请完成独立窗口登录后重试。'
    if '429' in message:return '平台暂时限制请求，请稍后重试。'
    if '403' in message:return '平台拒绝访问，会话或网络可能需要重新确认。'
    return f'操作未完成（{type(error).__name__}）。原有笔记未被覆盖，可检查网络、登录状态或依赖后重试。'


class Tasks:
    def __init__(self):self.data={};self.lock=threading.Lock()
    def start(self,fn):
        key=secrets.token_hex(12)
        with self.lock:self.data[key]={'status':'running'}
        def run():
            try:result={'status':'done','result':fn()}
            except Exception as e:result={'status':'failed','error':safe_error(e)}
            with self.lock:self.data[key]=result
        threading.Thread(target=run,daemon=True).start()
        return key
    def get(self,key):
        with self.lock:return self.data.get(key,{'status':'unknown'})


def install_component(home,kind):
    if Path(sys.prefix).resolve()!=(ROOT/'.venv').resolve():raise ValueError('请通过仓库启动文件进入本工具独立环境，再安装组件；不会向其他工具的环境安装。')
    env=dict(os.environ,PLAYWRIGHT_BROWSERS_PATH=str(home/'browsers'))
    if kind=='browser':cmd=[sys.executable,'-m','playwright','install','chromium']
    elif kind=='asr':cmd=[sys.executable,'-m','pip','install','-r',str(ROOT/'requirements-asr.txt')]
    else:raise ValueError('未知组件。')
    result=subprocess.run(cmd,env=env,capture_output=True,text=True,timeout=900)
    if result.returncode:raise ValueError('组件下载未完成，请检查网络后重试；现有工具环境保持不变。')
    if kind=='asr':
        from faster_whisper import WhisperModel
        WhisperModel('small',device='cpu',compute_type='int8',download_root=str(home/'models'))
        cfg=state.load_config(home);cfg['asr_enabled']=True;state.write_json(home/'config.json',cfg)
    return {'installed':kind}


def make_server(home=None,port=0,token=None):
    home=state.private_dir(home or state.app_home());logins=auth.LoginManager(home);tasks=Tasks()
    token=token or secrets.token_urlsafe(32)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*_):pass
        def allowed(self):
            origin=f'http://127.0.0.1:{self.server.server_port}'
            host=self.headers.get('Host','')
            if host not in (f'127.0.0.1:{self.server.server_port}',f'localhost:{self.server.server_port}'):return False
            if self.headers.get('Origin') not in (None,origin,f'http://localhost:{self.server.server_port}'):return False
            if self.headers.get('Sec-Fetch-Site')=='cross-site':return False
            return secrets.compare_digest(self.headers.get('X-VC-Token',''),token)
        def send(self,code,body,mime='application/json; charset=utf-8'):
            if not isinstance(body,bytes):body=json.dumps(body,ensure_ascii=False).encode()
            self.send_response(code);self.send_header('Content-Type',mime);self.send_header('Content-Length',str(len(body)))
            self.send_header('Cache-Control','no-store');self.send_header('X-Content-Type-Options','nosniff')
            self.send_header('Content-Security-Policy',"default-src 'self'; script-src 'self'; style-src 'self'; connect-src 'self'; frame-ancestors 'none'; base-uri 'none'")
            self.end_headers();self.wfile.write(body)
        def do_GET(self):
            path=urllib.parse.urlsplit(self.path).path
            files={'/':('index.html','text/html; charset=utf-8'),'/app.js':('app.js','application/javascript'),'/style.css':('style.css','text/css')}
            if path in files:
                name,mime=files[path];return self.send(200,(ROOT/'web'/name).read_bytes(),mime)
            if not self.allowed():return self.send(403,{'error':'请从本工具启动的向导窗口访问。'})
            try:
                if path=='/api/status':
                    cfg=state.read_json(home/'config.json')
                    return self.send(200,{'config':cfg,'vaults':state.discover_vaults(),'logins':logins.status(),
                        'notes':notes.list_notes(cfg) if cfg else [],'browser_installed':(home/'browsers').exists(),
                        'asr_installed':importlib.util.find_spec('faster_whisper') is not None,
                        'obsidian':obsidian.detect(),'organization':organization.describe((cfg or {}).get('goals',''))})
                if path=='/api/obsidian-release':
                    target=urllib.parse.parse_qs(urllib.parse.urlsplit(self.path).query).get('target',[''])[0]
                    return self.send(200,obsidian.release(target))
                if path.startswith('/api/tasks/'):return self.send(200,tasks.get(path.rsplit('/',1)[-1]))
                self.send(404,{'error':'Not found'})
            except Exception as e:self.send(400,{'error':safe_error(e)})
        def do_POST(self):
            if not self.allowed():return self.send(403,{'error':'未授权的向导请求。'})
            if self.headers.get('Content-Type','').split(';')[0]!='application/json':return self.send(415,{'error':'需要JSON请求。'})
            try:
                length=int(self.headers.get('Content-Length','0'))
                if not 0<length<=1_000_000:raise ValueError('请求大小无效。')
                data=json.loads(self.rfile.read(length));path=urllib.parse.urlsplit(self.path).path
                if path=='/api/config':
                    cfg=state.save_config(home,data.get('vault',''),data.get('folder','视频摘录（分享版）'),data.get('read_property','状态'),data.get('proxy',''),data.get('goals',''))
                    return self.send(200,{'config':cfg})
                if path=='/api/vault/pick':return self.send(200,{'task':tasks.start(obsidian.pick_folder)})
                if path=='/api/vault/create':
                    cfg=state.create_vault(home,data.get('vault',''),data.get('folder','视频摘录（分享版）'),data.get('read_property','状态'),data.get('proxy',''),data.get('goals',''))
                    return self.send(200,{'config':cfg})
                if path=='/api/login/start':logins.start(data.get('platform'));return self.send(200,{'ok':True})
                if path=='/api/login/finish':logins.finish(data.get('platform'));return self.send(200,{'ok':True})
                if path=='/api/components':return self.send(200,{'task':tasks.start(lambda:install_component(home,data.get('kind')))})
                if path=='/api/prepare':
                    cfg=state.load_config(home);collect.identify_url(data.get('url',''))
                    return self.send(200,{'task':tasks.start(lambda:collect.prepare(data['url'],cfg))})
                if path=='/api/refresh':return self.send(200,{'notes':notes.refresh_index(state.load_config(home))})
                self.send(404,{'error':'Not found'})
            except Exception as e:self.send(400,{'error':safe_error(e)})
    server=ThreadingHTTPServer(('127.0.0.1',port),Handler)
    server.token=token
    return server


def run(home=None,port=0,open_browser=True):
    server=make_server(home,port)
    url=f'http://127.0.0.1:{server.server_port}/#token={server.token}'
    print('首次配置向导已启动；关闭终端即可停止。',flush=True)
    print('若浏览器未自动打开，请在本机打开下面地址（含临时访问令牌，请勿分享）：\n'+url,flush=True)
    if open_browser:webbrowser.open(url)
    try:server.serve_forever()
    finally:server.server_close()
