"""Personal FarmMods archive sync. No changes to Profiles, saves or game files."""
import argparse
from getpass import getpass
import os
from pathlib import Path
import sys

if not getattr(sys, 'frozen', False):
    sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))

from app_version import VERSION
from manager import Cache, Library, Problem, runtime_paths, token
from member_sync import execute, scan, selection
import nexus_credentials
from presets import PRESETS


def default_home():
    if os.environ.get('SDV_HOME'):
        return Path(os.environ['SDV_HOME']).resolve()
    base = Path(sys.executable).parent if getattr(sys, 'frozen', False) else Path(__file__).resolve().parents[1]
    if (base / 'FarmMods.exe').is_file():
        return runtime_paths(base / 'FarmMods.exe', os.environ)[1]
    if os.environ.get('LOCALAPPDATA'):
        return Path(os.environ['LOCALAPPDATA']) / 'FarmMods'
    return base / 'local'


def prompt_key():
    if nexus_credentials.source():
        return nexus_credentials.api_key()
    if not sys.stdin.isatty():
        raise Problem('请先在 FarmMods 设置中保存 Nexus 密钥，或配置 NEXUS_API_KEY。')
    print('在 Nexus 账号设置中的 API Access 获取自己的个人密钥。请勿分享密钥。')
    return getpass('粘贴 Nexus API Key 后回车（输入不显示，不保存） ').strip()


def sync(home, cache, rows, *, jobs=3, dry_run=False, yes=False):
    storage = cache.storage
    print('目标仓库', storage.label, storage.endpoint + '/' + storage.bucket if storage.s3 else storage.folder)
    print('核对', len(rows), '个清单文件，已有文件将复用。', flush=True)
    batch = scan(cache, rows)
    pending, private, errors = batch.pending, batch.missing, batch.errors
    existing, nx = batch.existing, batch.nexus
    generated = sum(e['source'] == 'local' for e in pending)
    size = sum(e['bytes'] for e in pending if e['source'] != 'local') / 2**20
    print(f'已有 {existing} 个，待下载 Nexus {nx} 个、GitHub {len(pending)-nx-generated} 个，共 {size:.1f} MiB。')
    if generated:
        print(f'将用原包补全 {generated} 个本地汉化，保留原文件。')
    if private:
        print(f'{len(private)} 个本地汉化没有上游地址，需另行导入。')
        print('、'.join(e['name'] for e in private))
        print('创建预设时若提示缺少这些补丁，请先取消「自动安装安全汉化」。')
    for entry, reason in errors:
        print('仓库异常，未覆盖', entry['name'], reason)
    if dry_run or not pending:
        if not dry_run:
            print('没有需要从上游下载的文件。')
        return 1 if errors else 0
    if not yes and input('确认开始同步到上述仓库？[Y/n] ').strip().lower() not in ('', 'y', 'yes'):
        print('已取消。')
        return 0
    credential = prompt_key() if nx else None
    def report(status, n, total, name):
        print(f'[{n}/{total}] {name}  {status}', flush=True)
    execute(home, cache, batch, credential, jobs=jobs, progress=report)
    print(batch.summary())
    for e, reason in errors:
        print('需检查', token(e), e['name'], reason, e.get('url', ''))
    print('回到 FarmMods，在仓库面板点「刷新清单」。同步不会安装或修改任何 Profile。')
    if errors or batch.skipped:
        print('稍后重新运行可补齐失败项，已成功入库的文件不会重复下载。')
        return 1
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description='FarmMods 个人会员同步工具，默认同步内置清单。')
    parser.add_argument('--home', type=Path, help='FarmMods 数据目录，非仓库的 archives 目录')
    parser.add_argument('--preset', help='只同步一个预设，可用编号或中文名')
    parser.add_argument('--list', action='store_true', help='列出预设')
    parser.add_argument('--jobs', type=int, choices=(1, 2, 3, 4), default=3, help='并发数，默认 3')
    parser.add_argument('--dry-run', action='store_true', help='只核对仓库，不从上游下载')
    parser.add_argument('--yes', action='store_true', help='跳过整批确认')
    args = parser.parse_args(argv)
    print('FarmMods', VERSION, '个人会员同步工具')
    if args.list or (not args.preset and not args.yes and not args.dry_run and sys.stdin.isatty()):
        print('0  全部内置资源')
        for number, p in enumerate(PRESETS, 1):
            print(number, p.name, p.key)
        if args.list:
            return 0
        choice = input('选择同步范围（直接回车同步全部） ').strip()
        if choice and choice != '0':
            args.preset = next((p.key for n,p in enumerate(PRESETS,1) if str(n)==choice), choice)
    home = (args.home or default_home()).expanduser().resolve()
    print('数据目录', home)
    cache = Cache(home, seed=None)
    rows = selection(Library(), args.preset)
    return sync(home, cache, rows, jobs=args.jobs, dry_run=args.dry_run, yes=args.yes)


if __name__ == '__main__':
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, 'reconfigure'):
            stream.reconfigure(encoding='utf-8', errors='replace')
    pause = len(sys.argv) == 1 and sys.stdin.isatty()
    try:
        code = main()
    except (KeyboardInterrupt, EOFError):
        print('\n已停止，已入库的包会保留。')
        code = 130
    except Exception as exc:
        print('同步停止', str(exc) if isinstance(exc, Problem) else type(exc).__name__, file=sys.stderr)
        code = 1
    if pause:
        try:
            input('按回车退出…')
        except (KeyboardInterrupt, EOFError):
            pass
    sys.exit(code)
