import html
import http.cookiejar
import json
import re
import urllib.parse
import urllib.request
import uuid
import datetime
import shutil
from pathlib import Path
from . import state

YOUTUBE = {'youtube.com', 'www.youtube.com', 'm.youtube.com', 'youtu.be'}
XHS = {'xiaohongshu.com', 'www.xiaohongshu.com', 'xhslink.com', 'www.xhslink.com', 'xhslink.cn', 'www.xhslink.cn'}
UA = 'Mozilla/5.0 VideoCollectShare/0.1'


def identify_url(url):
    p = urllib.parse.urlparse(url)
    if p.scheme != 'https' or p.username or p.password or p.port not in (None, 443):
        raise ValueError('请使用 YouTube 或小红书的 https 分享链接。')
    host = (p.hostname or '').lower()
    if host in YOUTUBE:
        vid = p.path.strip('/').split('/')[0] if host == 'youtu.be' else (p.path.split('/')[2] if p.path.startswith(('/shorts/', '/embed/', '/live/')) else urllib.parse.parse_qs(p.query).get('v', [''])[0])
        if not re.fullmatch(r'[A-Za-z0-9_-]{11}', vid): raise ValueError('未找到有效 YouTube 视频ID。')
        return 'youtube', vid
    if host in XHS:
        m = re.search(r'/(?:explore|discovery/item)/([a-fA-F0-9]{24})', p.path)
        return 'xiaohongshu', m[1] if m else ''
    raise ValueError('目前只支持 YouTube 和小红书分享链接。')


def parse_vtt(text):
    def sec(t):
        values=t.replace(',', '.').split(':')
        return sum(float(v)*60**i for i,v in enumerate(reversed(values)))
    text=text.replace('\r\n','\n');rows=[]
    timings=list(re.finditer(r'^((?:\d+:)?\d\d:\d\d[.,]\d+)\s*-->\s*((?:\d+:)?\d\d:\d\d[.,]\d+)[^\n]*(?:\n|$)',text,re.M))
    for i,m in enumerate(timings):
        body=text[m.end():timings[i+1].start() if i+1<len(timings) else len(text)].strip()
        body=re.split(r'\n[ \t]*\n',body,maxsplit=1)[0]
        content=html.unescape(re.sub(r'<[^>]+>','',body)).strip()
        if content:rows.append({'start':sec(m[1]),'end':sec(m[2]),'text':content})
    rolling=bool(re.search(r'<(?:\d+:)?\d\d:\d\d[.,]\d+>',text)) and any(0<r['end']-r['start']<=0.021 for r in rows)
    if rolling:
        cleaned=[];previous=[]
        for row in rows:
            lines=[line.strip() for line in row['text'].splitlines() if line.strip()]
            overlap=0
            for n in range(1,min(len(previous),len(lines))+1):
                if previous[-n:]==lines[:n]:overlap=n
            keep=lines
            if overlap and (len(lines)>overlap or row['end']-row['start']<=0.021):keep=lines[overlap:]
            if keep:cleaned.append({**row,'text':'\n'.join(keep)})
            previous=lines
        rows=cleaned
    return rows


class SilentLogger:
    def debug(self, *_): pass
    def warning(self, *_): pass
    def error(self, *_): pass


def validate_asset_url(url):
    p=urllib.parse.urlparse(url);host=p.hostname or ''
    domains=('youtube.com','ytimg.com','googlevideo.com','google.com','xhscdn.com','xiaohongshu.com','xhsimg.com')
    if p.scheme!='https' or p.username or p.password or p.port not in (None,443) or not any(host==d or host.endswith('.'+d) for d in domains):
        raise ValueError('素材地址不是支持的平台域名，未发起请求。')


def download(url, path, headers=None, proxy='', limit=1_000_000_000):
    validate_asset_url(url)
    req=urllib.request.Request(url,headers=headers or {'User-Agent':UA})
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self,req,fp,code,msg,response_headers,newurl):
            validate_asset_url(newurl)
            return super().redirect_request(req,fp,code,msg,response_headers,newurl)
    handlers=[Redirect()]
    if proxy:handlers.append(urllib.request.ProxyHandler({'https':proxy,'http':proxy}))
    opener=urllib.request.build_opener(*handlers)
    total=0
    with opener.open(req,timeout=40) as response, Path(path).open('wb') as out:
        while True:
            chunk=response.read(512*1024)
            if not chunk: break
            total+=len(chunk)
            if total>limit: raise ValueError('文件超过本次采集上限，已停止。')
            out.write(chunk)
    return Path(path)


def asr(audio, home, model_name='small', allow_download=False):
    try:
        from faster_whisper import WhisperModel
    except ImportError: raise ValueError('尚未安装本地转写组件，请按README安装ASR依赖。')
    model=WhisperModel(model_name,device='cpu',compute_type='int8',cpu_threads=4,
                      download_root=str(Path(home)/'models'),local_files_only=not allow_download)
    segments,info=model.transcribe(str(audio),beam_size=5,vad_filter=True)
    rows=[{'start':s.start,'end':s.end,'text':s.text.strip()} for s in segments if s.text.strip()]
    if not rows: raise ValueError('未识别到可用语音，不生成摘要。')
    return rows, info.language


def youtube(url, job, cfg):
    import yt_dlp
    params={'quiet':True,'no_warnings':True,'noplaylist':True,'logger':SilentLogger(),
            'socket_timeout':25,'retries':1,'extractor_retries':1}
    node=shutil.which('node')
    if not node:
        try:
            import playwright
            candidate=Path(playwright.__file__).parent/'driver'/('node.exe' if __import__('os').name=='nt' else 'node')
            if candidate.is_file():node=str(candidate)
        except ImportError:pass
    if node:params['js_runtimes']={'node':{'path':node}}
    if cfg.get('proxy'):params['proxy']=cfg['proxy']
    cookie=Path(cfg['home'])/'auth/youtube.txt'
    if cookie.exists():params['cookiefile']=str(cookie)
    with yt_dlp.YoutubeDL(params) as ydl: info=ydl.extract_info(url,download=False)
    rows=[];kind='';language='';subtitle_path=None
    for category, label in [('subtitles','uploaded'),('automatic_captions','automatic')]:
        available=info.get(category) or {}
        langs=sorted(available,key=lambda n:(0 if n in ('zh-CN','zh-Hans','zh') else 1 if n.startswith('zh') else 2 if n.startswith('en') else 3,n))
        for lang in langs[:5]:
            candidates=[f for f in available[lang] if f.get('ext')=='vtt']
            if not candidates:continue
            try:
                p=download(candidates[0]['url'],job/'source.vtt',proxy=cfg.get('proxy',''),limit=12_000_000)
                rows=parse_vtt(p.read_text(encoding='utf-8'))
                if rows:kind=label;language=lang;subtitle_path=str(p);break
            except Exception:continue
        if rows:break
    media=[]
    if not rows:
        if not cfg.get('asr_enabled'): raise ValueError('未取得可用字幕。可先在向导启用本地转写，或由AI客户端在获准后读取网页文字稿。')
        params.update({'format':'bestaudio/best','outtmpl':str(job/'audio.%(ext)s')})
        with yt_dlp.YoutubeDL(params) as ydl: ydl.download([url])
        audio=next(job.glob('audio.*'));media=[str(audio)]
        rows,language=asr(audio,cfg['home'],cfg.get('asr_model','small'))
        kind='local-asr'
    published=info.get('upload_date') or ''
    if re.fullmatch(r'\d{8}',published):published=f'{published[:4]}-{published[4:6]}-{published[6:]}'
    source={'platform':'youtube','id':info['id'],'url':f'https://www.youtube.com/watch?v={info["id"]}',
            'title':info.get('title') or info['id'],'author':info.get('uploader') or '未知',
            'published':published,'duration':info.get('duration'),'subtitle_kind':kind,
            'language':language,'segments':rows,'chapters':info.get('chapters') or [],
            'temporary_media':media,'raw_subtitle':subtitle_path,
            'subtitle_processing':'保留原始VTT；清理可确认的滚动字幕显示重复，不改写原话。'}
    if info.get('thumbnail'):
        try:source['cover']=str(download(info['thumbnail'],job/'cover.jpg',proxy=cfg.get('proxy',''),limit=20_000_000))
        except Exception:pass
    return source


def parse_xhs(html_text):
    m=re.search(r'window\.__INITIAL_STATE__\s*=\s*(\{[\s\S]*?\})\s*</script>',html_text)
    if not m:raise ValueError('未取得笔记正文，可能需要登录、验证或平台页面已改变。')
    pattern=r'"(?:\\.|[^"\\])*"|\bundefined\b|\bNaN\b|new Map\(\[\]\)'
    raw=re.sub(pattern,lambda x:x[0] if x[0].startswith('"') else 'null',m[1])
    data=json.loads(raw)
    for value in data.get('note',{}).get('noteDetailMap',{}).values():
        if value.get('note'):return value['note']
    raise ValueError('页面未返回可用笔记，不能根据简介生成视频摘要。')


def xhs_cookie_jar(cookies):
    jar=http.cookiejar.CookieJar()
    from .auth import site_cookies
    for c in site_cookies('xiaohongshu',cookies):
        expires=c.get('expires',-1)
        jar.set_cookie(http.cookiejar.Cookie(version=0,name=c['name'],value=c['value'],port=None,port_specified=False,
            domain=c['domain'],domain_specified=True,domain_initial_dot=c['domain'].startswith('.'),
            path=c.get('path','/'),path_specified=True,secure=bool(c.get('secure',True)),
            expires=int(expires) if expires and expires>0 else None,discard=not expires or expires<=0,
            comment=None,comment_url=None,rest={}))
    return jar


def xiaohongshu(url, job, cfg):
    auth=state.read_json(Path(cfg['home'])/'auth/xiaohongshu.json',{})
    header={'User-Agent':auth.get('user_agent') or 'Mozilla/5.0','Referer':'https://www.xiaohongshu.com/'}
    cookies=auth.get('cookies',[])
    class Redirect(urllib.request.HTTPRedirectHandler):
        def redirect_request(self, req, fp, code, msg, headers, newurl):
            platform,_=identify_url(newurl)
            if platform!='xiaohongshu':raise ValueError('小红书分享链接跳转到了其他平台，停止请求。')
            return super().redirect_request(req,fp,code,msg,headers,newurl)
    handlers=[Redirect(),urllib.request.HTTPCookieProcessor(xhs_cookie_jar(cookies))]
    if cfg.get('proxy'):handlers.append(urllib.request.ProxyHandler({'http':cfg['proxy'],'https':cfg['proxy']}))
    req=urllib.request.Request(url,headers=header)
    with urllib.request.build_opener(*handlers).open(req,timeout=35) as response:
        resolved=response.geturl();text=response.read(12_000_001)
    if len(text)>12_000_000:raise ValueError('页面过大，停止解析。')
    note=parse_xhs(text.decode('utf-8',errors='replace'))
    vid=note.get('noteId') or identify_url(resolved)[1]
    source={'platform':'xiaohongshu','id':vid,'url':resolved,'title':note.get('title') or '小红书摘录',
            'author':note.get('user',{}).get('nickname') or '未知','subtitle_kind':'local-asr','temporary_media':[]}
    ts=note.get('time')
    if isinstance(ts,(int,float)):source['published']=datetime.datetime.fromtimestamp(ts/1000).date().isoformat()
    stream=note.get('video',{}).get('media',{}).get('stream',{})
    videos=stream.get('h264') or stream.get('h265') or []
    if videos:
        if not cfg.get('asr_enabled'):raise ValueError('该小红书视频需要语音转写，请先启用本地ASR组件。')
        media_url=videos[0].get('masterUrl') or (videos[0].get('backupUrls') or [''])[0]
        media_header={k:v for k,v in header.items() if k!='Cookie'}
        media=download(media_url.replace('http://','https://'),job/'audio-source.mp4',media_header,cfg.get('proxy',''))
        rows,lang=asr(media,cfg['home'],cfg.get('asr_model','small'))
        source.update(segments=rows,language=lang,duration=rows[-1]['end'],temporary_media=[str(media)])
    else:
        if note.get('type')!='normal':raise ValueError('这是视频笔记，但未取得可用音轨，不能用简介冒充视频全文。')
        body=note.get('desc','').strip()
        if not body:raise ValueError('没有取得视频音轨或图文正文。')
        source.update(subtitle_kind='note-text',segments=[{'start':0,'end':0,'text':body}],timing_available=False)
    images=note.get('imageList') or []
    cover=(images[0].get('urlDefault') or images[0].get('url')) if images else None
    if cover:
        try:source['cover']=str(download(cover.replace('http://','https://'),job/'cover.jpg',{k:v for k,v in header.items() if k!='Cookie'},cfg.get('proxy',''),20_000_000))
        except Exception:pass
    return source


def prepare(url, cfg):
    platform,_=identify_url(url)
    job=state.private_dir(Path(cfg['home'])/'jobs'/uuid.uuid4().hex)
    state.write_json(job/'status.json',{'status':'running','platform':platform})
    try:
        source=(youtube if platform=='youtube' else xiaohongshu)(url,job,cfg)
        from .notes import validate_source
        validate_source(source)
        state.write_json(job/'source.json',source)
        state.write_json(job/'status.json',{'status':'ready','title':source['title']})
        draft={'title':source['title'],'grade':'B','grade_reason':'','summary':'','takeaways':[],
               'chapters':[{'title':'请按实际内容划分章节','first':0,'last':len(source['segments'])-1,'paragraph_starts':[0]}]}
        state.write_json(job/'draft.example.json',draft)
        return {'job':str(job),'source':str(job/'source.json'),'draft_example':str(job/'draft.example.json'),
                'title':source['title'],'segments':len(source['segments']),'subtitle_kind':source['subtitle_kind']}
    except Exception as error:
        state.write_json(job/'status.json',{'status':'failed','reason':type(error).__name__})
        raise


def clean_owned_media(job):
    job=Path(job).resolve();source=state.read_json(job/'source.json',{})
    removed=[]
    for name in source.get('temporary_media',[]):
        p=Path(name)
        if p.is_file() and not p.is_symlink() and p.resolve().parent==job and p.name.startswith(('audio.','audio-source.')):
            p.unlink();removed.append(p.name)
    return removed
