"""Create only this checkout's environment, then open the local wizard."""
import os
import subprocess
import sys
import venv
import argparse
from pathlib import Path

ROOT=Path(__file__).resolve().parent


def environment_ready(exe):
    if not exe.is_file():return False
    try:
        result=subprocess.run([str(exe),'-I','-c','import encodings, pip'],capture_output=True,timeout=20)
        return result.returncode==0
    except (OSError,subprocess.TimeoutExpired):return False


def ensure_environment(root=ROOT):
    env=root/'.venv';exe=env/('Scripts/python.exe' if os.name=='nt' else 'bin/python')
    if env.is_symlink():raise RuntimeError('请使用本工具自己的 .venv，不连接其他工具的环境。')
    if not environment_ready(exe):
        if env.exists():
            import uuid
            backup=root/'runtime'/('incomplete-env-'+uuid.uuid4().hex)
            backup.parent.mkdir(parents=True,exist_ok=True)
            env.rename(backup)
            print('检测到上次未完成的环境，正在重新准备；原目录已保留。',flush=True)
        print('正在建立分享版独立环境…',flush=True)
        venv.EnvBuilder(with_pip=True,symlinks=os.name!='nt').create(env)
        if not environment_ready(exe):raise RuntimeError('独立Python环境未能初始化，请检查Python安装后再次启动。')
    return env,exe


def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--install-only',action='store_true',help='只准备独立环境，不打开向导')
    args=parser.parse_args()
    if sys.version_info<(3,10):raise SystemExit('需要 Python 3.10 或更新版本，建议3.12。请从 python.org 安装后重试。')
    env,exe=ensure_environment()
    marker=env/'.vcshare-ready'
    requirement=(ROOT/'requirements.txt').read_bytes()
    import hashlib
    digest=hashlib.sha256(requirement).hexdigest()
    if not marker.exists() or marker.read_text()!=digest:
        print('首次准备依赖，可能需要几分钟…',flush=True)
        subprocess.run([str(exe),'-m','pip','install','-r',str(ROOT/'requirements.txt')],check=True)
        marker.write_text(digest)
    return subprocess.call([str(exe),'-m','vcshare','doctor' if args.install_only else 'wizard'],cwd=ROOT)


if __name__=='__main__':
    try:raise SystemExit(main())
    except Exception as e:
        print('启动未完成：'+str(e),file=sys.stderr)
        if sys.stdin.isatty():input('按回车关闭…')
        raise SystemExit(1)
