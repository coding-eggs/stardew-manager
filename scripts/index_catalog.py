"""Build the legacy profile integrity manifest offline from verified catalog archives."""
import gzip
import json
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from incremental import Deployment
from manager import APP, PIN, NO_INSTALL, Manager, Plan, apply_translation, token, unpack


def build():
    with tempfile.TemporaryDirectory() as root:
        home=Path(root)
        manager=Manager(home=home,log=lambda _:None)
        lib=manager.lib
        mods=home/'mods'
        deployment=Deployment(lib,Plan([],True),None,None)
        patches={}
        for k,entry in lib.items.items():
            if k in NO_INSTALL:continue
            for z in lib.plan([k]).patches:patches[token(z)]=z
            with manager.cache.archive(entry,offline=True) as (path,_):unpack(path,mods/k)
            deployment.record_package(entry,mods/k)
        # Capture the original paths before overlaying any translations.
        data=dict(catalog=PIN,packages={k:dict(r,files=r['files'].copy()) for k,r in deployment.packages.items()})
        for key,z in patches.items():
            src=home/key
            base=mods/token(lib.by_file[z['targetFileId']])
            with manager.cache.archive(z,offline=True) as (path,_):unpack(path,src)
            results=[]
            if not apply_translation(z,src,base,[p.parent for p in base.rglob('manifest.json')],mods,results):
                raise ValueError('No translation outputs for '+key)
            deployment.record_translation(z,src,mods,results)
        data['patches']=deployment.patches
        payload=json.dumps(data,sort_keys=True,separators=(',',':'),ensure_ascii=False).encode()
        (APP/'catalog_files.json.gz').write_bytes(gzip.compress(payload,mtime=0))
        print(len(data['packages']),'packages and',len(patches),'translations indexed.')


if __name__=='__main__':
    build()
