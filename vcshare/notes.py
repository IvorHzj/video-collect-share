import contextlib
import datetime
import hashlib
import json
import os
import re
import math
from pathlib import Path
from . import state, organization


def contained(root,path):
    root=root.resolve();path=Path(path)
    if not path.resolve().is_relative_to(root):raise ValueError('摘录目录内存在指向外部的符号链接，停止以保护原文件。')
    relative=path.relative_to(root)
    cursor=root
    for part in relative.parts:
        cursor=cursor/part
        if cursor.is_symlink():raise ValueError('分享版不通过符号链接读写摘录子目录。')


def validate_source(source):
    if source.get('platform') not in ('youtube', 'xiaohongshu') or not re.fullmatch(r'[A-Za-z0-9_-]{5,100}', str(source.get('id', ''))):
        raise ValueError('来源平台或 ID 无效。')
    rows = source.get('segments')
    from .collect import identify_url
    platform,vid=identify_url(source.get('url',''))
    if platform!=source['platform'] or (vid and vid!=source['id']):raise ValueError('来源链接和视频ID不一致。')
    if not isinstance(rows, list) or not rows: raise ValueError('没有实际文字稿，不能入库。')
    previous = -1
    for row in rows:
        start, end = row.get('start'), row.get('end')
        if not isinstance(start, (int, float)) or not isinstance(end, (int, float)) or not math.isfinite(start) or not math.isfinite(end) or start < 0 or start < previous or end < start:
            raise ValueError('文字稿起止时间无效。')
        if not isinstance(row.get('text'), str) or not row['text'].strip(): raise ValueError('文字稿含空片段。')
        previous = start


def validate_draft(source, draft):
    validate_source(source)
    for key in ('title', 'grade_reason', 'summary'):
        if not isinstance(draft.get(key), str) or not draft[key].strip(): raise ValueError(f'请补齐 {key}。')
    if draft.get('grade') not in ('A', 'B'): raise ValueError('分级只能是 A 或 B。')
    takeaways = draft.get('takeaways')
    if not isinstance(takeaways, list) or not 1 <= len(takeaways) <= 5: raise ValueError('请提供1–5条有依据的核心启示，通常3–5条。')
    for item in takeaways:
        if any(not isinstance(item.get(k), str) or not item[k].strip() for k in ('point', 'application', 'action')):
            raise ValueError('每条启示需包含判断、适用范围与下一步。')
    position = 0
    for c in draft.get('chapters', []):
        if not c.get('title') or type(c.get('first')) is not int or type(c.get('last')) is not int:
            raise ValueError('每章需有标题、first和last片段序号。')
        if c['first'] != position or c['last'] < position or c['last'] >= len(source['segments']):
            raise ValueError('章节必须按顺序完整覆盖文字稿，不得遗漏或重叠。')
        breaks = c.get('paragraph_starts', [c['first']])
        if not breaks or breaks[0] != c['first'] or any(type(i) is not int for i in breaks) or breaks != sorted(set(breaks)) or breaks[-1] > c['last']:
            raise ValueError('语义分段序号无效。')
        position = c['last'] + 1
    if position != len(source['segments']): raise ValueError('章节未覆盖全部文字稿。')


def stamp(t):
    n = int(t); return f'{n//3600:02d}:{n%3600//60:02d}:{n%60:02d}' if n >= 3600 else f'{n//60:02d}:{n%60:02d}'


def field(text, name):
    block=re.match(r'\A---\r?\n(.*?)\r?\n---(?:\r?\n|$)',text,re.S)
    fm=block[1] if block else ''
    m = re.search(r'^' + re.escape(name) + r':\s*(.+)$', fm, re.M)
    if not m: return None
    try: return json.loads(m[1])
    except ValueError: return m[1].strip()


def list_notes(cfg):
    root = state.managed_root(cfg)
    result = []
    for grade in ('A', 'B'):
        folder=root/(grade+'级');contained(root,folder)
        for p in folder.glob('*.md'):
            contained(root,p)
            text = p.read_text(encoding='utf-8')
            result.append({'path': str(p), 'relative': p.relative_to(root).as_posix(), 'grade': grade,
                           'title': field(text, '标题') or p.stem,
                           'key': field(text, '来源标识'), 'read': field(text, cfg['read_property']) is True})
    return result


def replace_block(old, block):
    start, end = '<!-- vcshare:start -->', '<!-- vcshare:end -->'
    if start in old and end in old:
        return old[:old.index(start)] + block + old[old.index(end)+len(end):]
    return old.rstrip() + '\n\n' + block + '\n'


def index_block(records,prefix=''):
    guide=(prefix.rstrip('/')+'/' if prefix else '')+'使用与分类说明'
    lines = ['<!-- vcshare:start -->', '# 视频摘录', '', '> A级：近期有明确用途；B级：参考储备。已读状态另行勾选。', '',f'[[{guide}|分类、目录和阅读方法]]','', '> 在笔记属性中勾选已读；运行“刷新目录”可更新下方状态。', '']
    for grade in ('A', 'B'):
        group = [r for r in records if r['grade'] == grade]
        lines += [f'## {grade}级 · {len(group)}条', '']
        for r in sorted(group, key=lambda r: r['relative'], reverse=True):
            label = r['title'].replace('|', ' ').replace(']', '')
            path=(prefix.rstrip('/')+'/' if prefix else '')+r['relative'][:-3]
            lines.append(f'- [[{path}|{label}]] · {"已读" if r["read"] else "未读"}')
        lines.append('')
    return '\n'.join(lines + ['<!-- vcshare:end -->'])


def checked_write(path, content, expected):
    current = path.read_bytes() if path.exists() else None
    if current != expected: raise RuntimeError('文件在保存期间被其他程序修改，已停止，未覆盖该变更。')
    state.atomic_write(path, content)


def publish(cfg, source, draft):
    validate_draft(source, draft)
    if draft['grade']=='A':
        basis=draft.get('classification_basis')
        if basis not in ('configured_use','user_request') or not draft.get('use_case','').strip():
            raise ValueError('A级需注明 classification_basis（configured_use或user_request）和具体 use_case；用途未知先作B级参考。')
        if basis=='configured_use' and not cfg.get('goals'):
            raise ValueError('尚未配置应用方向，不能推定A级近期用途；可补充方向或明确指定分类。')
    state.validate_read_property(cfg['read_property'])
    root = state.managed_root(cfg)
    marker = root / '.video-collect-share.json'
    if root.exists() and not marker.is_file(): raise ValueError('目标目录不属于分享版，停止写入。')
    root.mkdir(parents=True, exist_ok=True)
    if not marker.exists(): state.write_json(marker, {'owner': 'video-collect-share', 'schema': 1})
    lock = root / '.write.lock'
    try: fd = os.open(lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError: raise RuntimeError('另一个写入任务尚未结束，请稍后重试。')
    os.close(fd)
    try:
        records = list_notes(cfg); key = source['platform'] + ':' + source['id']
        found = [r for r in records if r['key'] == key]
        if found:
            if len(found) > 1: raise ValueError('已有多个相同来源记录，请先人工检查。')
            return {'duplicate': True, 'note': found[0]['path'], 'grade': found[0]['grade'], 'read': found[0]['read']}
        title = re.sub(r'[\x00-\x1f\\/:*?"<>|\[\]#^]', '-', draft['title']).strip(' .-')[:90] or source['id']
        date = source.get('published') or '日期未知'
        if not re.fullmatch(r'\d{4}-\d{2}-\d{2}', date): date = '日期未知'
        slug = f'{date}-{title}-{source["id"]}'
        note = root / (draft['grade']+'级') / (slug+'.md')
        transcript = root / '文字稿' / (slug+'-全文.md')
        raw = transcript.with_suffix('.json')
        relative_tr = transcript.relative_to(Path(cfg['vault'])).as_posix()[:-3]
        fields = {'标题': draft['title'], '链接': source['url'], '作者': source.get('author', '未知'),
                  '发布时间': source.get('published') or '未知', '采集时间': datetime.date.today().isoformat(),
                  '平台': source['platform'], '来源标识': key, '分级': draft['grade'], cfg['read_property']: False}
        front = '---\n'+'\n'.join(k+': '+json.dumps(v, ensure_ascii=False) for k,v in fields.items())+'\n---\n\n'
        sections, toc = [], []
        for c in draft['chapters']:
            rows = source['segments']; heading = f'{stamp(rows[c["first"]]["start"])}–{stamp(rows[c["last"]]["end"])} {c["title"]}'
            starts = c.get('paragraph_starts', [c['first']]); limits = starts[1:] + [c['last']+1]
            paragraphs = [' '.join(r['text'] for r in rows[a:b]) for a,b in zip(starts, limits)]
            sections.append('### '+heading+'\n\n'+'\n\n'.join(paragraphs))
            toc.append(f'- [[{relative_tr}#{heading}|{heading}]]')
        source_kind = source.get('subtitle_kind', '未知')
        full = f'# {draft["title"]}｜全文\n\n[原视频]({source["url"]})\n\n> 文字稿来源：{source_kind}。章节与语义分段由整理者根据源片段编排；保留全部片段与起止时间，原始记录另存JSON。\n\n'+'\n\n'.join(sections)+'\n'
        takeaways = '\n\n'.join(f'{i+1}. **{t["point"]}** {t["application"]}；下一步：{t["action"]}'+(f'（依据：{t["basis"]}）' if t.get('basis') else '') for i,t in enumerate(draft['takeaways']))
        body = front + '## 摘要\n\n'+draft['summary']+'\n\n## 核心启示 / Takeaways\n\n'+takeaways
        body += '\n\n## 分章文字稿\n\n'+'\n'.join(toc)+'\n\n## 分级理由\n\n'+draft['grade_reason']
        if draft['grade']=='A':body+='\n\n具体用途：'+draft['use_case']+'（'+('本人明确指定' if draft['classification_basis']=='user_request' else '依据已配置的应用方向')+'）。'
        body += '\n\n## 我的备注\n\n'+draft.get('notes', '')+f'\n\n> 阅读状态：勾选属性栏“{cfg["read_property"]}”表示已读。\n'
        new_record = {'relative': note.relative_to(root).as_posix(), 'title': draft['title'], 'grade': draft['grade'], 'read': False}
        index = root / '索引.md'
        contained(root,index)
        old_index = index.read_text(encoding='utf-8') if index.exists() else ''
        changes = {note: body.encode(), transcript: full.encode(), raw: (json.dumps(source,ensure_ascii=False,indent=2)+'\n').encode(),
                   index: replace_block(old_index, index_block(records+[new_record],cfg['folder'])).encode()}
        guide=root/'使用与分类说明.md'
        if not guide.exists():changes[guide]=organization.guide(cfg).encode()
        cover=Path(source.get('cover',''))
        jobs=(Path(cfg['home'])/'jobs').resolve()
        if cover.is_file() and not cover.is_symlink() and cover.resolve().is_relative_to(jobs):
            data=cover.read_bytes()
            ext='jpg' if data.startswith(b'\xff\xd8') else 'png' if data.startswith(b'\x89PNG') else 'webp' if data[:4]==b'RIFF' and data[8:12]==b'WEBP' else None
            if ext:
                cover_dest=root/'封面图目录'/(slug+'.'+ext)
                cover_rel=cover_dest.relative_to(Path(cfg['vault'])).as_posix()
                changes[cover_dest]=data
                changes[note]=(front+f'![[{cover_rel}|640]]\n\n'+body[len(front):]).encode()
        subtitle=Path(source.get('raw_subtitle') or '')
        if subtitle.is_file() and not subtitle.is_symlink() and subtitle.resolve().is_relative_to(jobs):
            changes[transcript.with_suffix('.vtt')]=subtitle.read_bytes()
        base=root/'阅读列表.base'
        if not base.exists():
            definition={'filters':{'and':[f'file.inFolder({json.dumps(cfg["folder"],ensure_ascii=False)})','file.ext == "md"','note["来源标识"] != null']},
                        'properties':{cfg['read_property']:{'displayName':'已读'}},
                        'views':[{'type':'table','name':'阅读列表','order':[cfg['read_property'],'file.name','分级','作者']}]}
            changes[base]=(json.dumps(definition,ensure_ascii=False,indent=2)+'\n').encode()
        before = {p: p.read_bytes() if p.exists() else None for p in changes}
        for p in changes:contained(root,p)
        if any(value is not None for p,value in before.items() if p!=index): raise ValueError('输出文件已存在，停止以免覆盖。')
        written = []
        try:
            for p, content in changes.items():
                contained(root,p)
                checked_write(p, content, before[p]); written.append(p)
            if any(p.read_bytes() != b for p,b in changes.items()): raise RuntimeError('写入核验未通过。')
        except Exception:
            for p in reversed(written):
                if p.exists() and p.read_bytes() == changes[p]:
                    if before[p] is None: p.unlink()
                    else: state.atomic_write(p, before[p])
            raise
        return {'duplicate': False, 'note': str(note), 'transcript': str(transcript), 'source': str(raw),
                'grade': draft['grade'], 'read': False, 'chapters': len(draft['chapters']), 'takeaways': len(draft['takeaways'])}
    finally:
        with contextlib.suppress(FileNotFoundError): lock.unlink()


def refresh_index(cfg):
    root=state.managed_root(cfg);p=root/'索引.md'
    if not (root/'.video-collect-share.json').is_file(): return []
    contained(root,p)
    records=list_notes(cfg);old=p.read_bytes() if p.exists() else None
    checked_write(p, replace_block((old or b'').decode(),index_block(records,cfg['folder'])), old)
    return records
