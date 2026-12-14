"""A native Treeview for the mod families. Package IDs stay unchanged in profiles."""
from tkinter import ttk

from manager import NO_AUTO, NO_INSTALL, token


def translation_source(lib,entry,stock=None):
    ids=entry.get('translationFileIds',[])
    if stock is not None and ids:
        ids=[i for i in ids if token(lib.by_file[i]) in stock]
        if not ids and 'embedded' not in entry['zhStatus']:return '未入库'
    if 'embedded' in entry['zhStatus']:
        return '内置＋独立' if ids else '内置中文'
    if ids:
        return '手动汉化' if all(lib.by_file[i]['modId'] in NO_AUTO for i in ids) else '独立汉化'
    return '未见文本' if entry['zhStatus']=='no-player-text-found' else '未检测到'


class ModTree(ttk.Treeview):
    def __init__(self,table,ui):
        self.lib=ui.lib
        self.ui=ui
        self.rules=ui.lib.relations
        self.context=None
        self.expanded={}
        self.clear_rows={}
        self.singles=set()
        self.owners=[k for k in self.lib.guide_order if k not in self.rules.hidden and k not in self.rules.parent]
        self.families={k:[c for g in groups for c in g['items']] for k,groups in self.rules.groups.items()}
        px=ui.px
        table.rowconfigure(0,weight=1)
        table.columnconfigure(0,weight=1)
        scroll=ttk.Scrollbar(table)
        scroll.grid(row=0,column=1,sticky='ns')
        horizontal=ttk.Scrollbar(table,orient='horizontal')
        def scroll_x(start,end):
            horizontal.set(start,end)
            if float(start)<=0 and float(end)>=1:horizontal.grid_remove()
            else:horizontal.grid(row=1,column=0,sticky='ew')
        super().__init__(table,columns=('original','id','version','zh','state'),show='tree headings',
                         selectmode='browse',yscrollcommand=scroll.set,xscrollcommand=scroll_x,
                         style='Catalog.Treeview')
        scroll.config(command=self.yview)
        horizontal.config(command=self.xview)
        for key,label,width,minimum in [('#0','中文名称',258,222),('original','Mod 原名',274,225),
                                        ('id','编号',86,86),('version','版本',92,88),
                                        ('zh','汉化来源',100,98),('state','选择',72,70)]:
            flex=key in ('#0','original')
            anchor='w' if flex else 'center'
            self.column(key,width=px(width),minwidth=px(minimum),stretch=flex,anchor=anchor)
            self.heading(key,text=label,anchor=anchor)
        self.tag_configure('alt',background='#f8faf6')
        self.tag_configure('enabled',foreground='#236c4f',font=ui.font(15,'bold'))
        self.tag_configure('section',background='#eaf1ea',foreground='#416756',font=ui.font(14,'bold'))
        self.tag_configure('nested',background='#f6faf6')
        self.tag_configure('default',foreground='#526b60')
        self.grid(row=0,column=0,sticky='nsew')

    def remember(self):
        if self.context:
            name,tab,query=self.context
            if not query:
                self.expanded[name,tab]={k:bool(self.item(k,'open')) for k in self.get_children()
                                         if self.get_children(k)}

    def collapse(self):
        for owner in self.get_children():self.item(owner,open=False)
        if self.selection():
            row=self.selection()[0]
            while self.parent(row):row=self.parent(row)
            self.selection_set(row)
            self.focus(row)
            self.see(row)

    def _insert_mod(self,key,parent,selected,label,tags):
        e=self.lib.items[key]
        if key in selected:
            tags+=('enabled',)
        if key in self.singles:
            state='●' if key in selected else '○'
        else:
            state='已选' if key in selected else '手动' if key in NO_INSTALL else '＋'
        available=self.ui.versions.get(key,e)['version']
        self.insert(parent,'end',iid=key,text=label,tags=tags,
                    values=(e['name'],key,self.ui.saved['packages'].get(key,available),translation_source(self.lib,e,self.ui.stock),state))

    def _insert_group(self,owner,index,group,children,selected,query,only,opened):
        gid=f'group:{owner}:{index}'
        single=group['single']
        title=group['title']+('  ·  单选' if single else '  ·  多选' if len(group['items'])>1 else '  ·  可选')
        self.insert(owner,'end',iid=gid,text=title,open=opened,tags=('section',))
        if single:
            self.singles.update(group['items'])
            if not only and not query:
                # This UI-only choice never becomes a package or a profile root.
                empty=f'clear:{owner}:{index}'
                chosen=next((c for c in group['items'] if c in selected),None)
                self.clear_rows[empty]=chosen
                text='不替换农场' if self.rules.risky.intersection(group['items']) else '不选择'
                self.insert(gid,'end',iid=empty,text=text,tags=('nested','default'),
                            values=('','','','','○' if chosen else '●'))
        for child in children:
            self._insert_mod(child,gid,selected,self.lib.info[child][0],('nested',))

    def populate(self,profile,tab,query,selected,preferred):
        query=query.strip().casefold()
        self.remember()
        previous=self.context
        self.context=(profile,tab,query)
        previous_row=self.focus()
        open_groups={g:bool(self.item(g,'open')) for k in self.get_children() for g in self.get_children(k)}
        self.delete(*self.get_children())
        self.clear_rows.clear()
        self.singles.clear()
        only=tab=='已选择'
        matches=set(self.lib.search(query)) if query else set()
        if len(query.split())>1:
            # Support combined searches such as "SVE 爷爷" and "东斯卡普 艾利".
            for child,owner in self.rules.parent.items():
                words=self.lib.words[child]+' '+self.lib.words[owner]
                if all(term in words for term in query.split()):matches.add(child)
        expanded=self.expanded.get((profile,tab),{})
        candidates=[]
        def allowed(k):
            return k in selected if only else tab=='全部模组' or self.rules.category[k]==tab
        visible=selected if only else self.ui.stock
        for owner in self.owners:
            if owner not in visible:continue
            family=[c for c in self.families.get(owner,[]) if c in visible]
            match_owner=allowed(owner) and (not query or owner in matches)
            children=[]
            for child in family:
                if match_owner or (allowed(child) and (not query or child in matches)):
                    children.append(child)
            if not match_owner and not children:continue
            if match_owner:candidates.append(owner)
            candidates.extend(children)
            label=self.lib.info[owner][0]
            if family:
                count=len(selected.intersection(family))
                label+=f'   ·  {count}/{len(family)}' if count else f'   ·  {len(family)} 项'
            self._insert_mod(owner,'',selected,label,('alt',) if len(self.get_children())%2 else ())
            if not children:continue
            opened=bool(query) or expanded.get(owner,only or not match_owner)
            self.item(owner,open=opened)
            for index,group in enumerate(self.rules.groups[owner]):
                keys=[k for k in group['items'] if k in children]
                if not keys:continue
                gid=f'group:{owner}:{index}'
                show_group=previous!=self.context or open_groups.get(gid,True)
                self._insert_group(owner,index,group,keys,selected,query,only,show_group)
        if not candidates:return 0,0
        if query and previous!=self.context:
            # Prefer a child title/ID over an incidental hit in its parent's description.
            def score(k):
                if query in (k,str(self.lib.items[k]['fileId']),self.lib.info[k][0].casefold(),
                             self.lib.items[k]['name'].casefold()):return 0
                if query in ' '.join(self.lib.info[k][:2]).casefold():return 1
                return 2 if k in matches else 3
            focus=min(candidates,key=score)
        elif previous==self.context and previous_row and self.exists(previous_row):
            focus=previous_row
        elif preferred and self.exists(preferred) and (preferred not in self.rules.parent or query):
            focus=preferred
        else:focus=candidates[0]
        self.selection_set(focus)
        self.focus(focus)
        self.see(focus)
        children=sum(k in self.rules.parent for k in candidates)
        return len(candidates)-children,children
