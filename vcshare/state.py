import json
import os
import re
import sys
import tempfile
import urllib.parse
from pathlib import Path

RESERVED_PROPERTIES={'标题','链接','作者','发布时间','采集时间','平台','来源标识','分级','视频ID','tags'}


def validate_read_property(name):
    if not re.fullmatch(r'[\w\u4e00-\u9fff -]{1,40}',name) or name in RESERVED_PROPERTIES:
        raise ValueError('请选择独立的已读属性名，例如“状态”或“视频已读”，不要使用标题或来源标识等字段。')


def app_home():
    if os.environ.get('VC_SHARE_HOME'):
        return Path(os.environ['VC_SHARE_HOME']).expanduser().resolve()
    if sys.platform == 'darwin':
        return Path.home() / 'Library/Application Support/VideoCollectShare'
    if os.name == 'nt':
        return Path(os.environ.get('LOCALAPPDATA', Path.home())) / 'VideoCollectShare'
    return Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'video-collect-share'


def private_dir(path):
    path = Path(path)
    path.mkdir(parents=True, exist_ok=True, mode=0o700)
    if os.name != 'nt': path.chmod(0o700)
    return path


def atomic_write(path, data, mode=0o600):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, name = tempfile.mkstemp(prefix='.vcshare-', dir=path.parent)
    try:
        with os.fdopen(fd, 'wb') as out:
            out.write(data.encode('utf-8') if isinstance(data, str) else data)
            out.flush(); os.fsync(out.fileno())
        os.chmod(name, mode)
        os.replace(name, path)
    finally:
        if os.path.exists(name): os.unlink(name)


def read_json(path, default=None):
    p = Path(path)
    return json.loads(p.read_text(encoding='utf-8')) if p.exists() else default


def write_json(path, data):
    atomic_write(path, json.dumps(data, ensure_ascii=False, indent=2) + '\n')


def load_config(home=None):
    home = Path(home or app_home())
    cfg = read_json(home / 'config.json')
    if not cfg: raise ValueError('请先打开首次配置向导，选择 Obsidian 库。')
    return cfg


def managed_root(cfg):
    vault = Path(cfg['vault']).resolve()
    root = (vault / cfg['folder']).resolve()
    if root == vault or not root.is_relative_to(vault):
        raise ValueError('摘录目录必须位于所选库内。')
    return root


def save_config(home, vault, folder='视频摘录（分享版）', read_property='状态', proxy='', goals=''):
    home = private_dir(home)
    vault = Path(vault).expanduser().resolve()
    if not (vault / '.obsidian').is_dir():
        raise ValueError('请选择已有 Obsidian 库的根文件夹，其中应有 .obsidian 目录。')
    parts = Path(folder).parts
    if not folder.strip() or Path(folder).is_absolute() or '..' in parts or any(p.startswith('.') for p in parts):
        raise ValueError('请填写库内独立子文件夹，不使用绝对路径或上级目录。')
    if '\\' in folder or re.search(r'[\x00-\x1f:*?"<>|]', folder):
        raise ValueError('目录名含不支持的字符。')
    validate_read_property(read_property)
    if proxy and (not re.match(r'^https?://[^\s]+$', proxy) or urllib.parse.urlparse(proxy).username):
        raise ValueError('代理须为 http:// 或 https:// 地址，也可以留空。')
    previous=read_json(home/'config.json',{})
    if not isinstance(goals,str) or len(goals)>2000:raise ValueError('应用方向请填写2000字以内的文字。')
    cfg = {'schema': 1, 'vault': str(vault), 'folder': folder, 'read_property': read_property,'goals':goals.strip(),
           'proxy': proxy, 'asr_model': 'small', 'home': str(home)}
    for key in ['asr_enabled','asr_model']:
        if key in previous:cfg[key]=previous[key]
    root = managed_root(cfg)
    if root.exists() and not (root / '.video-collect-share.json').is_file():
        raise ValueError('该子文件夹已被其他内容使用，请选择新的目录名，以保留原有链路。')
    p = vault / '.obsidian/types.json'
    types = read_json(p, {'types': {}})
    if not isinstance(types, dict) or not isinstance(types.get('types', {}), dict):
        raise ValueError('库的属性配置格式异常，未修改。')
    current = types.setdefault('types', {}).get(read_property)
    if current not in (None, 'checkbox'):
        raise ValueError('该库同名属性不是勾选类型，请换一个属性名，保留原有字段。')
    # New boolean frontmatter is natively typed by Obsidian; never rewrite shared settings.
    write_json(home / 'config.json', cfg)
    return cfg


def create_vault(home, vault, folder='视频摘录（分享版）', read_property='状态', proxy='', goals=''):
    target=Path(vault).expanduser().resolve()
    if target.exists():raise ValueError('新库目录已存在，请选择已有库或换一个新名称。')
    if not target.parent.is_dir():raise ValueError('请选择已经存在的上级文件夹，再创建新库。')
    if any((p/'.obsidian').is_dir() for p in target.parents):raise ValueError('不要在已有Obsidian库内创建另一个库。')
    target.mkdir(mode=0o700)
    try:
        (target/'.obsidian').mkdir(mode=0o700)
        cfg=save_config(home,str(target),folder,read_property,proxy,goals)
    except Exception:
        # Only remove the empty folders this call created; never delete user content.
        try:(target/'.obsidian').rmdir()
        except OSError:pass
        try:target.rmdir()
        except OSError:pass
        raise
    return cfg


def discover_vaults():
    if sys.platform == 'darwin': base = Path.home() / 'Library/Application Support/obsidian'
    elif os.name == 'nt': base = Path(os.environ.get('APPDATA', Path.home())) / 'obsidian'
    else: base = Path(os.environ.get('XDG_CONFIG_HOME', Path.home() / '.config')) / 'obsidian'
    try:
        data = read_json(base / 'obsidian.json', {})
        return [{'name': Path(v['path']).name, 'path': v['path']}
                for v in data.get('vaults', {}).values() if isinstance(v, dict) and v.get('path')]
    except (ValueError, OSError, TypeError): return []
