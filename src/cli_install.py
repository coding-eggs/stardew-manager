"""Install from the active repository, collecting missing Nexus files interactively."""
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

import nexus_add as nx
import repository
import translation_delta
import update_sources as upstream
from download_watch import wait_for_download
from manager import MissingArchive, Problem, locked, token
from packs import _has_base


def _select(rows):
    # Prefer a unique primary main file. Never choose between editions by upload date.
    for candidates in ([r for r in rows if r['order'][:2] == (False, False)],
                       [r for r in rows if not r['order'][1]], rows):
        if len(candidates) == 1:
            return candidates[0]
        if candidates:
            break
    for row in rows:
        print(row['fileId'], row['version'], row['fileName'])
    raise Problem('有多个可选文件，请核对后用 --file-id 指定要安装的文件。')


class InstallSession:
    def __init__(self, m, args, name, expected):
        self.m = m
        self.args = args
        self.name = name
        self.expected = expected
        self.direct = True
        self.metadata = True
        self.auth = {}
        self.file_ids = {}
        self.added = set()
        self.collected = set()

    def check(self):
        repository.check_storage(self.m)
        if self.name is None:
            from game_directory import check_snapshot
            check_snapshot(self.m, self.expected)
        elif self.m.state(self.name)['current'] != self.expected:
            raise Problem('等待下载期间配置已经变化，请核对后重新执行安装。')

    def has_key(self):
        if self.metadata:
            try:
                upstream.api_key()
            except Problem:
                self.metadata = False
        return self.metadata

    def wait(self, record):
        self.check()
        return wait_for_download(nx.webpage(record['modId'], record.get('fileId')), record,
                                 directory=self.args.downloads, timeout=self.args.timeout, log=self.m.log)

    @contextmanager
    def download(self, record, auth=None):
        github = record.get('source') == 'github'
        if github or (record.get('fileId') and (self.direct or auth) and self.has_key()):
            with TemporaryDirectory(prefix='farmmods-install-') as folder:
                path = Path(folder) / ('package' + Path(record['fileName']).suffix)
                entry = dict(record, updateSource='GitHub' if github else 'Nexus',
                             updateFileId=record.get('fileId'), asset=record.get('asset') or record.get('url'))
                try:
                    upstream.fetch_upstream(entry, path, auth)
                except (upstream.PermissionDenied, upstream.RateLimited):
                    if github:
                        raise
                    self.direct = False
                    self.m.log('Nexus 未授权直接下载，切换到官网手动确认。')
                else:
                    yield path
                    return
        with self.wait(record) as path:
            yield path

    def add(self, mid, fid, auth):
        if self.args.offline and not self.args.archive:
            raise Problem(f'离线仓库未收录模组 {mid}，请联网安装或用 --archive 提供原包。')
        self.m.log(f'当前仓库未收录 Nexus 模组 {mid}。')
        record = None
        if not self.args.archive and self.has_key():
            try:
                record = _select(nx.discover_files(mid, fid))
            except (upstream.PermissionDenied, upstream.RateLimited):
                self.metadata = False
                self.m.log('无法读取 Nexus 文件列表，请在官网选择需要的文件。')

        if not record and fid:
            self.m.log(f'请核对官网文件编号 {fid}。无法独立验证文件编号，本次只记录模组编号和文件摘要。')

        def ingest(path):
            self.check()
            # A filename can identify the project, but a file ID needs an API match.
            choice = record or nx.offline_entry(str(mid), path)
            key = nx.ingest(self.m, str(mid), choice, manual=path)
            self.added.add(key)
            self.m.log(f'已入库 {key}  {self.m.lib.items[key]["name"]}')
            return key

        if self.args.archive:
            return ingest(self.args.archive)
        with self.download(record or dict(modId=mid, fileId=fid), auth) as path:
            return ingest(path)

    def resolve(self):
        args, m = self.args, self.m
        if args.timeout <= 0:
            raise Problem('--timeout 需要指定大于零的秒数。')
        if (args.file_id is not None or args.archive) and len(args.mods) != 1:
            raise Problem('--file-id 和 --archive 仅适用于单个模组。')
        if args.archive and args.offline and m.cache.storage.s3:
            raise Problem('离线模式无法向 S3 入库，请先切换到本地仓库。')
        requests = []
        refresh = False
        for value in args.mods:
            raw = value.strip()
            if not raw.isdecimal() and '://' not in raw:
                key = m.lib.resolve(raw)
                if args.file_id is None:
                    requests.append((key, None, None, None))
                    continue
                raw = str(m.lib.items[key]['modId'])
            mid, fid, auth = nx.parse_link(raw)
            if args.file_id is not None:
                if not 0 < args.file_id < 2**32 or (fid and fid != args.file_id):
                    raise Problem('文件编号无效或与网址不一致。')
                fid = args.file_id
            known = m.lib.items.get(str(mid))
            if not known or known.get('custom'):
                refresh = True
            requests.append((None, mid, fid, auth))

        # A different PC may have added the mod since this client last listed the bucket.
        if refresh and m.cache.storage.s3 and not args.offline:
            with locked(m.home):
                self.check()
                repository.commit_catalog(m, repository.read_remote(m.cache)[0], False, replace=True)
        keys = []
        for key, mid, fid, auth in requests:
            if mid:
                # A published update keeps its original catalog token. Validate the
                # requested file ID against the resolved Profile version below.
                if fid and fid not in m.lib.by_file and str(mid) in m.lib.items:
                    entry = m.lib.items[str(mid)]
                else:
                    entry = nx.existing(m.lib, mid, fid)
                if entry and entry['group'] == 'loader':
                    raise Problem('SMAPI 请直接安装到游戏目录。')
                if entry and entry['group'] == 'zh-CN':
                    raise Problem('这是汉化包，请安装对应的主模组并启用自动汉化。')
                if not entry or entry.get('unavailable'):
                    key = self.add(mid, fid, auth)
                    if not m.lib.items[key].get('fileId'):
                        fid = None
                else:
                    key = token(entry)
                if fid:
                    if self.file_ids.setdefault(key, fid) != fid:
                        raise Problem('同一模组选择了不同版本，请只指定一个文件。')
                if auth:
                    self.auth[key] = auth
            keys.append(key)
        return keys

    def store(self, entry, path):
        with locked(self.m.home):
            self.check()
            if repository.put_archive(self.m.cache, entry, path):
                self.m.log('已入库  ' + entry['name'])

    def collect(self, entry):
        key = token(entry)
        identity = (key, entry['sha256'])
        if identity in self.collected:
            raise Problem('入库后仍无法读取，请检查当前仓库。' + entry['name'])
        self.collected.add(identity)
        self.check()
        self.m.log(f'补齐归档  {entry["name"]}  {entry["version"]}  {entry["fileName"]}')
        if entry['source'] == 'local':
            rule = translation_delta.rules().get(entry['fileId'])
            if not rule:
                raise Problem('缺少本地汉化，请导入对应资源包或使用 --no-zh。')
            verified = {}
            for fid in rule['inputs']:
                source = self.m.lib.by_file[int(fid)]
                if not _has_base(self.m.cache, source, include_seed=True):
                    self.collect(source)
                verified[int(fid)] = source
            with TemporaryDirectory(prefix='farmmods-zh-') as folder:
                path = Path(folder) / 'translation.zip'
                path.write_bytes(translation_delta.generate(self.m.cache, entry, rule, verified))
                self.store(entry, path)
        elif entry['source'] in ('nexus', 'github'):
            record = dict(entry, fileId=entry.get('updateFileId', entry.get('fileId')))
            with self.download(record, self.auth.get(key)) as path:
                self.store(entry, path)
        else:
            raise Problem('请导入对应的资源包。' + entry['name'])

    def apply(self, plan, current):
        while True:
            try:
                return self.m.apply(self.name, plan, self.args.offline, self.expected, repository_plan=True)
            except MissingArchive as missing:
                first = missing.entry
            # The failed stage is gone and the Profile lock has been released. Collect the
            # rest of the new files together so we don't rebuild once per browser prompt.
            self.collect(first)
            for entry in plan.files:
                if current.get('hashes', {}).get(token(entry)) == entry['sha256']:
                    continue
                if (token(entry), entry['sha256']) in self.collected:
                    continue
                if not _has_base(self.m.cache, entry, include_seed=True):
                    self.collect(entry)


def install(m, args, name, expected, current):
    if name is None:
        if not (m.game / 'StardewModdingAPI.exe').is_file():
            raise Problem('游戏目录未找到 SMAPI，请检查 SDV_GAME。')
        m.saves.check_idle(external=True)
    session = InstallSession(m, args, name, expected)
    keys = session.resolve()
    chinese = current['chinese'] if args.zh is None else args.zh
    plan = m.lib.plan([*current['roots'], *keys], chinese)
    plan = m.install_plan(plan, current, refresh=not args.offline)
    for entry in plan.packages:
        fid = session.file_ids.get(token(entry))
        if fid and fid != entry.get('updateFileId', entry.get('fileId')):
            raise Problem('指定的文件与配置版本不同，请使用「历史版本」选择。')
        if name is not None and entry.get('missing'):
            raise Problem('缺少前置 ' + ', '.join(entry['missing']) + '。请先按作者说明安装前置，再重试。')
    if args.archive and not session.added:
        session.store(next(e for e in plan.packages if token(e) == keys[0]), args.archive)
    if name is None:
        import game_directory
        plan = game_directory.additions(m, plan, expected)
        if not plan.packages:
            print('游戏目录已有所选组件，未覆盖任何文件。')
            return
        if not args.offline:
            for entry in plan.files:
                if not _has_base(m.cache, entry, include_seed=True):
                    session.collect(entry)
        destination = game_directory.install(m, plan, expected, args.offline)
        print('已安装到', destination)
        return
    if plan.matches(current):
        print('已是目标配置。')
        return
    print('本体及前置', len(plan.packages), '汉化包', len(plan.patches))
    session.apply(plan, current)
    print('已安装到', m.release(name) / 'Mods')
