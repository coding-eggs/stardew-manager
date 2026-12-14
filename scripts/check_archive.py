"""Slow archive integration check. Builds only in a private temporary directory."""
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'src'))
from manager import Manager, HOME, NO_INSTALL, token

with tempfile.TemporaryDirectory(dir=HOME if HOME.exists() else None) as tmp:
    m=Manager(home=tmp,log=lambda s:print(s,flush=True) if s.startswith(('提示','已就绪')) and ('跳过' in s or '就绪' in s) else None)
    m.create('测试')
    rest={'20599','7000','f135999','f136000'}
    cases=[[k for k in m.lib.items if k not in NO_INSTALL and k not in rest],['20599','7000','f135999'],['f136000']]
    seen=set()
    for keys in cases:
        plan=m.lib.plan(keys)
        seen.update(token(e) for e in plan.packages)
        data=m.apply('测试',plan,True)
        print('components',len(data['components']),'translations',len(data['translations']),len(plan.patches),flush=True)
        assert len(data['translations'])==len(plan.patches)
    assert seen==set(m.lib.items)-set(NO_INSTALL)
    print(len(seen),'packages OK')
