"""User-facing mod families and selection rules for the pinned FarmMods catalog."""
import json


DEFAULT_CATEGORY = {
    'expansion':'大型扩展', 'optional':'大型扩展', 'visual':'外观美化',
    'utility':'实用功能', 'dependency':'实用功能'
}
CATEGORIES = ('大型扩展','实用功能','外观美化','剧情人物')


class Relationships:
    def __init__(self,lib,path):
        from manager import Problem

        def check(condition,message):
            if not condition:raise Problem(f'{path.name} 中的模组关系无效，{message}')

        def unique(pairs):
            obj={}
            for name,value in pairs:
                check(name not in obj,'重复字段 '+name)
                obj[name]=value
            return obj

        try:
            data=json.loads(path.read_text(encoding='utf-8-sig'),object_pairs_hook=unique)
        except (OSError,ValueError) as exc:
            raise Problem(f'无法读取模组关系文件 {path}，{exc}') from exc
        check(isinstance(data,dict) and set(data)=={'groups','categories','hidden','extra','conflicts','risky'},
              '请核对 groups、categories、hidden、extra、conflicts、risky 字段')
        for name in ('groups','categories','extra'):
            check(isinstance(data[name],dict),name+' 应是对象')

        def keys(values,label,minimum=0):
            check(isinstance(values,list) and len(values)>=minimum,label+' 需要有效的模组编号列表')
            for k in values:
                check(isinstance(k,str) and k in lib.items,f'{label} 的编号 {k} 不在清单内')
            check(len(set(values))==len(values),label+' 含重复编号')
            return set(values)

        self.hidden=keys(data['hidden'],'hidden') | {k for k,e in lib.items.items() if e['group']=='dependency'}
        self.risky=keys(data['risky'],'risky')
        self.category={k:DEFAULT_CATEGORY[e['group']] for k,e in lib.items.items()}
        assigned=set()
        for label,items in data['categories'].items():
            check(label in CATEGORIES,'未知分类 '+label)
            overrides=keys(items,label)
            check(not assigned.intersection(overrides),label+' 和其他分类的覆盖项重复')
            assigned.update(overrides)
            self.category.update(dict.fromkeys(items,label))

        self.extra=data['extra']
        keys(list(self.extra),'extra')
        for k,items in self.extra.items():keys(items,k+' 的额外依赖')
        check(isinstance(data['conflicts'],list),'conflicts 应是列表')
        self.conflicts=[keys(items,'互斥组',2) for items in data['conflicts']]
        self.groups=data['groups']
        self.parent={}
        self._single={}
        for owner,groups in self.groups.items():
            check(owner in lib.items and owner not in self.hidden,'无效的主模组 '+owner)
            check(isinstance(groups,list) and groups,owner+' 缺少分组')
            titles=set()
            for group in groups:
                check(isinstance(group,dict) and set(group)=={'title','single','items'},owner+' 分组字段有误')
                title=group['title']
                check(isinstance(title,str) and title.strip() and title not in titles,owner+' 分组名为空或重复')
                titles.add(title)
                check(isinstance(group['single'],bool),title+' 的 single 应是布尔值')
                children=keys(group['items'],title,1)
                for k in group['items']:
                    check(k not in self.hidden and k not in self.groups and k not in self.parent,
                          k+' 不能是隐藏项、主模组或重复的子项')
                    self.parent[k]=owner
                if group['single']:
                    self.conflicts.append(children)
                    self._single.update(dict.fromkeys(children,children))

        # Include archive dependencies when checking cycles through edited rules.
        visiting=set()
        done=set()
        def visit(k):
            if k in done:return
            check(k not in visiting,'存在循环依赖 '+k)
            visiting.add(k)
            for dep in lib.items[k]['requiresModIds']:
                if str(dep) in lib.items:visit(str(dep))
            for dep in self.extra.get(k,[]):visit(dep)
            if k in self.parent:visit(self.parent[k])
            visiting.remove(k)
            done.add(k)
        for k in lib.items:visit(k)

    def change(self,roots,key):
        """Return explicit choices. Only a single-choice group replaces siblings."""
        result=list(dict.fromkeys(roots))
        if key in self.parent:
            owner=self.parent[key]
            # Legacy profiles may have listed only a child as an explicit root.
            if owner not in result:result.append(owner)
            if key in result:
                result.remove(key)
                return result
            siblings=self._single.get(key,())
            return [k for k in result if k not in siblings]+[key]
        if key in result or any(self.parent.get(k)==key for k in result):
            return [k for k in result if k!=key and self.parent.get(k)!=key]
        return result+[key]
