"""Choose an archived version for the active profile."""
import tkinter as tk
from tkinter import ttk

from manager import Problem,token
from profile_dialog import Modal,dialog_styles,WHITE,GREEN,INK,MUTED,RED
from versions import history_options,load_history


class VersionWindow(Modal):
    def __init__(self,ui,key):
        self.name,self.rev=ui.active,ui.rev
        self.storage=ui.m.cache.storage
        self.history=None
        self.loading=False
        self.rows={}
        self.notice=''
        self.entries=[ui.lib.items[key]]
        self.labels=[ui.lib.info[key][0]+'  ·  '+self.entries[0]['name']]
        if key in ui.saved['packages']:
            plan=ui.lib.plan([key],ui.saved['chinese'],requirements=ui.saved.get('overrides'))
            for entry in plan.patches+plan.packages:
                k=token(entry)
                if k==key or k not in ui.saved.get('hashes',{}):continue
                if entry['group']=='zh-CN':
                    if entry['fileId'] not in ui.saved['translations']:continue
                    label='汉化  ·  '+entry['name']
                elif k in ui.rules.hidden:label='前置  ·  '+ui.lib.info[k][0]
                else:continue
                self.entries.append(entry)
                self.labels.append(label+'  ('+k+')')
        super().__init__(ui,'历史版本',f'{self.storage.label}    /    当前配置「{self.name}」',602)
        px=ui.px
        style=dialog_styles(ui)
        self.package=ttk.Combobox(self.panel,state='readonly',values=self.labels,
                                  font=ui.font(15,'bold'),width=1)
        self.package.current(0)
        self.package.bind('<<ComboboxSelected>>',self.populate)
        if len(self.entries)>1:
            self.package.pack(fill='x',pady=(px(17),px(10)))
        else:
            tk.Label(self.panel,text=self.labels[0],anchor='w',bg=WHITE,fg=INK,width=1,
                     font=ui.font(16,'bold')).pack(fill='x',pady=(px(17),px(10)))
        table=tk.Frame(self.panel,width=px(602),height=px(200),bg=WHITE)
        table.pack(fill='x')
        table.pack_propagate(False)
        self.tree=ttk.Treeview(table,columns=('version','state','id','size'),show='headings',selectmode='browse')
        for col,label,width in [('version','版本',116),('state','状态',202),('id','文件 ID',126),('size','大小',119)]:
            self.tree.heading(col,text=label,anchor='w')
            self.tree.column(col,width=px(width),minwidth=px(40),anchor='w')
        scroll=ttk.Scrollbar(table,command=self.tree.yview)
        self.tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.tree.pack(fill='both',expand=True)
        self.tree.bind('<<TreeviewSelect>>',self.describe)
        self.tree.tag_configure('installed',foreground=GREEN,font=ui.font(15,'bold'))
        self.file=tk.Label(self.panel,width=1,bg=WHITE,fg=MUTED,anchor='w',font=ui.font(13))
        self.file.pack(fill='x',pady=(px(7),px(5)))
        self.note=tk.Label(self.panel,width=1,anchor='w',justify='left',wraplength=px(594),
                           bg=WHITE,fg=INK,font=ui.font(14))
        self.note.pack(fill='x',pady=(0,px(14)))
        actions=tk.Frame(self.panel,bg=WHITE)
        actions.pack(fill='x')
        self.install_btn=ttk.Button(actions,command=self.install,text='安装此版本',state='disabled',
                                    style=style+'Confirm.TButton',cursor='hand2')
        self.install_btn.pack(side='right')
        self.cancel_btn=ttk.Button(actions,text='取消',command=self.close,style=style+'Cancel.TButton',cursor='hand2')
        self.cancel_btn.pack(side='right',padx=(0,px(10)))
        self.refresh_btn=ttk.Button(actions,text='刷新版本',command=self.refresh,style=style+'Cancel.TButton',cursor='hand2')
        self.refresh_btn.pack(side='left')
        self.present(self.tree)
        self.refresh()

    def enter(self,event):
        if event.widget in (self.cancel_btn,self.refresh_btn,self.install_btn):event.widget.invoke()
        return 'break'

    def refresh(self):
        if self.loading or self.saving or self.ui.busy:return
        self.notice=''
        if not self.storage.s3:
            try:self.history=load_history(self.ui.m.cache)
            except Problem as exc:self.error(str(exc));return
            self.ui.replan()
            self.populate()
            return
        self.loading=True
        self.refresh_btn.configure(state='disabled')
        self.install_btn.configure(state='disabled')
        self.note.configure(text='正在读取 S3 版本清单…',fg=MUTED)
        def fetch():
            self.history=load_history(self.ui.m.cache,refresh=True)
        def finish(error=''):
            if not self.win.winfo_exists():return
            self.loading=False
            self.refresh_btn.configure(state='normal')
            if error:
                self.notice='无法刷新 S3，显示本机记录。'
                try:self.history=load_history(self.ui.m.cache)
                except Problem as exc:self.error(str(exc));return
            self.ui.replan()
            self.populate()
            self.ui.status.set(self.notice or '已刷新仓库版本。')
        self.ui.work(fetch,finish,finish)
        self.ui.status.set('正在读取 S3 版本清单…')

    def error(self,message):
        self.install_btn.configure(state='disabled')
        self.note.configure(text=message[:160],fg=RED)

    def populate(self,_=None):
        if self.loading or self.saving or self.history is None:return
        self.tree.delete(*self.tree.get_children())
        self.rows={}
        self.base=base=self.entries[self.package.current()]
        self.key=key=token(base)
        saved=self.ui.saved
        current=saved.get('hashes',{}).get(key)
        if not current and key in saved['packages']:
            current=saved.get('overrides',{}).get(key,base)['sha256']
        self.current=current
        try:options=history_options(self.history,base)
        except Problem as exc:self.error(str(exc));return
        entries=[pin or base for pin in options]
        default=self.history['packages'].get(key,{}).get('defaultSha256',entries[0]['sha256'])
        if current and not any(e['sha256']==current for e in entries) and key in saved.get('overrides',{}):
            entries.insert(0,saved['overrides'][key])
        selected=None
        for i,e in enumerate(entries):
            sha=e['sha256']
            flags=[]
            if sha==current:flags.append('已安装')
            if sha==default:flags.append('默认')
            if e is base and len(entries)>1:flags.append('初始版')
            size=e['bytes']
            label=f'{size/1024:.1f} KB' if size<1024**2 else f'{size/1024**2:.1f} MB'
            row=str(i)
            self.rows[row]=e
            self.tree.insert('','end',iid=row,values=(e['version'],' · '.join(flags) or '历史版',
                e.get('updateFileId',e.get('fileId')) or '—',label),tags=('installed',) if sha==current else ())
            if sha==current:selected=row
        selected=selected or '0'
        self.tree.selection_set(selected)
        self.tree.focus(selected)
        self.tree.see(selected)
        self.describe()

    def selected(self):
        selection=self.tree.selection()
        return self.rows.get(selection[0]) if selection else None

    def describe(self,_=None):
        if self.loading or self.saving:return
        entry=self.selected()
        if not entry:return
        self.file.configure(text=entry['fileName'])
        same=entry['sha256']==self.current
        text='已安装' if same else '安装此版本'
        self.install_btn.configure(text=text,state='disabled' if same else 'normal')
        if self.ui.dirty():
            self.error('请先应用或撤销主界面的更改，再安装指定版本。')
            return
        if self.base.get('missing'):
            self.error('请先补齐缺少的前置模组。')
            return
        if same:
            tip='当前配置正在使用此版本。' if len(self.rows)>1 else '仓库中只有这一个版本，当前配置已安装。'
        elif self.current:
            old=next((e['version'] for e in self.rows.values() if e['sha256']==self.current),'已安装版本')
            tip=f'将从 {old} 切换至 {entry["version"]}，保留上一版清单供回滚。'
        else:tip=f'将加入当前配置并安装 {entry["version"]}，自动补齐所需前置。'
        self.note.configure(text=self.notice+tip+'\n仅更改当前配置，其他配置和仓库默认版本保持不变。',fg=INK)

    def install(self):
        ui=self.ui
        if (self.loading or self.saving or ui.busy or ui.dirty() or self.install_btn.instate(['disabled'])):return
        entry=self.selected()
        if not entry or entry['sha256']==self.current:return
        key=self.key
        version=entry['version']
        self.saving=True
        self.tree.state(['disabled'])
        self.dismiss.configure(state='disabled')
        for button in (self.refresh_btn,self.cancel_btn,self.install_btn,self.package):button.configure(state='disabled')
        self.note.configure(text=f'正在校验并安装 {version}，请勿启动游戏…',fg=GREEN)
        def work():
            ui.m.install_version(self.name,key,version,sha256=entry['sha256'],expected=self.rev,storage=self.storage)
        def finish():
            self.win.destroy()
            ui.load(self.name)
            ui.status.set(f'已安装 {self.base["name"]} {version} · {ui.m.last_install}。')
        def failure(message):
            self.saving=False
            self.tree.state(['!disabled'])
            self.dismiss.configure(state='normal')
            self.package.configure(state='readonly')
            for button in (self.refresh_btn,self.cancel_btn):button.configure(state='normal')
            self.describe()
            self.note.configure(text='安装失败。'+message[:156],fg=RED)
        ui.work(work,finish,failure)

