"""Detect desktop software and resolve official installer links on request."""
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import urllib.parse
import urllib.request
from pathlib import Path

OFFICIAL_DOWNLOAD='https://obsidian.md/download'
RELEASE_API='https://api.github.com/repos/obsidianmd/obsidian-releases/releases/latest'
CHOICES={'mac':'macOS · 通用DMG','windows':'Windows · 通用EXE',
         'linux-x64':'Linux · x64 AppImage','linux-arm64':'Linux · ARM64 AppImage'}


def recommended(system,machine):
    if system=='Darwin':return 'mac'
    if system=='Windows':return 'windows'
    if system=='Linux':
        return 'linux-arm64' if machine.lower() in ('aarch64','arm64') else 'linux-x64' if machine.lower() in ('x86_64','amd64') else ''
    return ''


def detect():
    system=platform.system();machine=platform.machine();paths=[]
    if system=='Darwin':paths=[Path('/Applications/Obsidian.app'),Path.home()/'Applications/Obsidian.app']
    elif system=='Windows':
        for env,tail in [('LOCALAPPDATA','Obsidian/Obsidian.exe'),('LOCALAPPDATA','Programs/Obsidian/Obsidian.exe'),('PROGRAMFILES','Obsidian/Obsidian.exe')]:
            if os.environ.get(env):paths.append(Path(os.environ[env])/tail)
    else:paths=[Path('/opt/Obsidian/obsidian'),Path('/opt/obsidian/obsidian')]
    exe=shutil.which('obsidian')
    found=next((str(p) for p in paths if p.exists()),exe)
    documents=Path.home()/'Documents';parent=documents if documents.is_dir() else Path.home()
    return {'system':system,'machine':machine,'recommended':recommended(system,machine),
            'detected':bool(found),'choices':[{'id':k,'label':v} for k,v in CHOICES.items()],
            'official_url':OFFICIAL_DOWNLOAD,'default_vault':str(parent/'视频笔记库')}


def select_release(data,target):
    if target not in CHOICES:raise ValueError('请选择支持的桌面系统版本。')
    if data.get('draft') or data.get('prerelease'):raise ValueError('未取得正式稳定版本，请使用官方下载页。')
    patterns={'mac':r'Obsidian-[0-9.]+\.dmg','windows':r'Obsidian-[0-9.]+\.exe',
              'linux-x64':r'Obsidian-[0-9.]+\.AppImage','linux-arm64':r'Obsidian-[0-9.]+-arm64\.AppImage'}
    for asset in data.get('assets',[]):
        name=asset.get('name','');url=asset.get('browser_download_url','');p=urllib.parse.urlparse(url)
        if re.fullmatch(patterns[target],name) and p.scheme=='https' and p.netloc=='github.com' and p.path.startswith('/obsidianmd/obsidian-releases/releases/download/') and not p.query and not p.fragment:
            return {'name':name,'url':url,'version':data.get('tag_name',''),'target':target,'bytes':asset.get('size')}
    raise ValueError('官方发布源没有匹配的安装包，请在官方下载页选择版本。')


def release(target):
    if target not in CHOICES:raise ValueError('请选择支持的桌面系统版本。')
    request=urllib.request.Request(RELEASE_API,headers={'User-Agent':'VideoCollectShare','Accept':'application/vnd.github+json'})
    with urllib.request.urlopen(request,timeout=25) as response:raw=response.read(2_000_001)
    if len(raw)>2_000_000:raise ValueError('官方版本响应异常，请使用官方下载页。')
    return select_release(json.loads(raw),target)


def pick_folder():
    if sys.platform=='darwin':
        cmd=['osascript','-e','POSIX path of (choose folder with prompt "选择 Obsidian 库，或新库的上级文件夹")']
    elif os.name=='nt':
        script='[Console]::OutputEncoding=New-Object System.Text.UTF8Encoding($false); Add-Type -AssemblyName System.Windows.Forms; $d=New-Object System.Windows.Forms.FolderBrowserDialog; if($d.ShowDialog() -eq "OK"){[Console]::Write($d.SelectedPath)}'
        cmd=['powershell','-NoProfile','-STA','-Command',script]
    elif shutil.which('zenity'):cmd=['zenity','--file-selection','--directory','--title=选择 Obsidian 文件夹']
    else:
        script='import tkinter as t; from tkinter import filedialog; r=t.Tk(); r.withdraw(); print(filedialog.askdirectory(title="选择 Obsidian 文件夹")); r.destroy()'
        cmd=[sys.executable,'-c',script]
    result=subprocess.run(cmd,capture_output=True,text=True,encoding='utf-8',timeout=180)
    if result.returncode:raise ValueError('未选择文件夹或本机未提供选择器，也可直接粘贴路径。')
    path=result.stdout.strip()
    return {'path':str(Path(path).resolve()) if path else ''}
