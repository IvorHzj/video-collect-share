import argparse
import importlib.util
import json
import sys
from pathlib import Path
from . import collect, notes, state, web, obsidian, organization


def main(argv=None):
    ap=argparse.ArgumentParser(description='Video Collect Share: 独立视频摘录Skill与首次配置向导')
    ap.add_argument('--home',type=Path,default=None,help='独立配置目录（通常无需设置）')
    sub=ap.add_subparsers(dest='command',required=True)
    p=sub.add_parser('wizard');p.add_argument('--port',type=int,default=0);p.add_argument('--no-open',action='store_true')
    for command in ('configure','create-vault'):
        p=sub.add_parser(command);p.add_argument('vault');p.add_argument('--folder',default='视频摘录（分享版）');p.add_argument('--read-property',default='状态');p.add_argument('--proxy',default='');p.add_argument('--goals',default='')
    p=sub.add_parser('prepare');p.add_argument('url')
    p=sub.add_parser('publish');p.add_argument('job');p.add_argument('--draft',required=True,type=Path)
    sub.add_parser('doctor');sub.add_parser('list');sub.add_parser('refresh')
    p=sub.add_parser('asr-setup')
    p=sub.add_parser('import-source');p.add_argument('source',type=Path)
    args=ap.parse_args(argv);home=state.private_dir(args.home or state.app_home())
    try:
        if args.command=='wizard':return web.run(home,args.port,not args.no_open)
        if args.command in ('configure','create-vault'):
            fn=state.save_config if args.command=='configure' else state.create_vault
            result=fn(home,args.vault,args.folder,args.read_property,args.proxy,args.goals)
        elif args.command=='doctor':result={'home':str(home),'configured':(home/'config.json').exists(),
                'dependencies':{n:importlib.util.find_spec(n) is not None for n in ['yt_dlp','playwright','faster_whisper']},'browser_installed':(home/'browsers').exists(),
                'obsidian':obsidian.detect(),'organization':organization.describe(state.read_json(home/'config.json',{}).get('goals',''))}
        elif args.command=='prepare':result=collect.prepare(args.url,state.load_config(home))
        elif args.command in ('list','refresh'):
            cfg=state.load_config(home);result=notes.list_notes(cfg) if args.command=='list' else notes.refresh_index(cfg)
        elif args.command=='asr-setup':result=web.install_component(home,'asr')
        elif args.command=='import-source':
            import uuid
            source=state.read_json(args.source);notes.validate_source(source)
            source['temporary_media']=[]
            job=state.private_dir(home/'jobs'/uuid.uuid4().hex);state.write_json(job/'source.json',source)
            result={'job':str(job),'source':str(job/'source.json'),'segments':len(source['segments'])}
        elif args.command=='publish':
            job=Path(args.job).expanduser().resolve()
            if not job.is_relative_to((home/'jobs').resolve()) or not (job/'source.json').is_file():raise ValueError('请选择本工具任务目录，不读取其他工具的缓存。')
            source=state.read_json(job/'source.json');draft=state.read_json(args.draft)
            result=notes.publish(state.load_config(home),source,draft)
            result['removed_temporary_media']=collect.clean_owned_media(job)
        print(json.dumps(result,ensure_ascii=False,indent=2))
    except Exception as e:
        print(json.dumps({'error':web.safe_error(e),'type':type(e).__name__},ensure_ascii=False),file=sys.stderr)
        return 1
    return 0


if __name__=='__main__':sys.exit(main())
