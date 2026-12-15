"""Repository, bundle and Nexus controls, using the same in-window panels as Profiles."""
from pathlib import Path
import tkinter as tk
from tkinter import filedialog,ttk
import webbrowser

from manager import Problem,token,NO_INSTALL
from profile_dialog import Modal,dialog_styles,GREEN,WHITE,INK,MUTED,RED
from repository import Storage,configure,refresh
from settings_window import switch_image
from presets import stocked_presets
import nexus_add
import packs
import s3_credentials

PACKS=[('FarmMods 资源包','*.fmpack')]


class Sheet(Modal):
    def __init__(self,ui,title,hint,width=658):
        super().__init__(ui,title,hint,width)
        self.px=ui.px
        self.prefix=dialog_styles(ui)
        self.controls=[self.dismiss]
        self.width=width
        self.footer=tk.Frame(self.panel,bg=WHITE)
        self.footer.pack(side='bottom',fill='x',pady=(ui.px(8),0))
        self.feedback=tk.Label(self.panel,fg=MUTED,bg=WHITE,bd=0,padx=0,font=ui.font(14),height=2,
                                anchor='w',justify='left',wraplength=ui.px(width-2))
        self.feedback.pack(side='bottom',fill='x',pady=(ui.px(9),0))

    def row(self,parent=None,margin=10):
        parent=parent or self.panel
        f=tk.Frame(parent,bg=WHITE,width=self.px(self.width),height=self.px(42))
        f.pack_propagate(False)
        f.pack(fill='x',pady=(self.px(margin),0))
        return f

    def label(self,parent,text,bold=False,width=0):
        a=tk.Label(parent,text=text,bg=WHITE,fg=INK if bold else MUTED,anchor='w',justify='left',bd=0,padx=0,
                   width=width,font=self.ui.font(15,'bold') if bold else self.ui.font(14))
        a.pack(side='left',padx=(0,self.px(10)))
        return a

    def btn(self,row,text,fn,primary=False,left=False):
        b=ttk.Button(row,text=text,command=fn,cursor='hand2',
                     style=self.prefix+('Confirm' if primary else 'Cancel')+'.TButton')
        b.pack(side='left' if left else 'right',padx=(0,self.px(8)) if left else (self.px(8),0))
        self.controls.append(b)
        return b

    def field(self,row,value):
        b=ttk.Entry(row,textvariable=value,font=self.ui.font(15),width=6)
        b.pack(side='left',expand=True,fill='x')
        self.controls.append(b)
        return b

    def combo(self,row,values,fn):
        b=ttk.Combobox(row,values=values,font=self.ui.font(15),state='readonly',width=8)
        if values:b.current(0)
        b.pack(side='left',expand=True,fill='x')
        b.bind('<<ComboboxSelected>>',fn)
        self.controls.append(b)
        return b

    def check(self,row,text,var):
        self.images=[switch_image(self.ui,on) for on in (False,True)]
        b=tk.Checkbutton(row,text='  '+text,variable=var,indicatoron=False,compound='left',
             image=self.images[0],selectimage=self.images[1],fg=INK,bg=WHITE,selectcolor=WHITE,
             activebackground=WHITE,font=self.ui.font(14),bd=0,relief='flat',padx=0,pady=0,
             cursor='hand2',highlightbackground=WHITE,highlightcolor=GREEN)
        b.pack(side='left')
        self.controls.append(b)

    def note(self,text,bad=False):
        self.feedback.configure(textvariable='',text=text[:145],fg=RED if bad else MUTED)

    def enter(self,event):
        if not self.saving and isinstance(event.widget,(tk.Button,ttk.Button,tk.Checkbutton)):event.widget.invoke()
        return 'break'

    def run(self,fn,finish,text):
        if self.saving or self.ui.busy:return
        self.saving=True
        original=[b.cget('state') for b in self.controls]
        for b in self.controls:b.configure(state='disabled')
        self.feedback.configure(textvariable=self.ui.status,fg=GREEN)
        result=[]
        def restore():
            self.saving=False
            for b,state in zip(self.controls,original):b.configure(state=state)
            self.note('')
            if self.ui.m.lib is not self.ui.lib:self.ui.refresh_library()
        def done():
            restore()
            finish(result[0])
        def fail(msg):
            restore()
            self.note(msg,True)
        self.ui.work(lambda:result.append(fn()),done,fail)
        self.ui.status.set(text)


class Warehouse(Sheet):
    def __init__(self,ui):
        self.m=ui.m
        s=self.m.cache.storage
        super().__init__(ui,'模组仓库','切换仓库不会移动原文件或改变已应用的配置。')
        row=self.row(margin=18)
        self.label(row,'存储方式',True,10)
        self.save_btn=self.btn(row,'保存设置',self.save)
        self.test_btn=self.btn(row,'测试连接',self.test_connection)
        self.mode=self.combo(row,['本地文件夹','S3 兼容仓库'],self.changed)
        self.mode.current(int(s.s3))
        self.folder=tk.StringVar(self.win,value=s.folder)
        self.endpoint=tk.StringVar(self.win,value=s.endpoint)
        self.bucket=tk.StringVar(self.win,value=s.bucket)
        self.location=tk.Frame(self.panel,bg=WHITE)
        self.location.pack(fill='x')
        self.local=tk.Frame(self.location,bg=WHITE)
        row=self.row(self.local)
        self.label(row,'仓库目录',False,10)
        self.btn(row,'选择…',self.pick)
        self.field(row,self.folder)
        self.remote=tk.Frame(self.location,bg=WHITE)
        self.access=tk.StringVar(self.win)
        self.secret=tk.StringVar(self.win)
        self.forget=False
        for title,var in [('服务地址',self.endpoint),('桶名称',self.bucket),
                          ('Access Key',self.access),('Secret Key',self.secret)]:
            row=self.row(self.remote,5)
            row.configure(height=ui.px(36))
            self.label(row,title,False,11)
            entry=self.field(row,var)
            if var is self.access:self.access_input=entry
            if var is self.secret:
                self.secret_input=entry
                entry.configure(show='●',exportselection=False)
        hint=tk.Frame(self.remote,bg=WHITE)
        hint.pack(fill='x',pady=(ui.px(5),0))
        self.clear_btn=tk.Button(hint,text='移除已存密钥',command=self.toggle_forget,bg=WHITE,
                    activebackground=WHITE,fg=GREEN,activeforeground=INK,relief='flat',bd=0,
                    padx=0,pady=0,cursor='hand2',font=ui.font(13))
        self.controls.append(self.clear_btn)
        self.key_hint=tk.Label(hint,bg=WHITE,fg=MUTED,font=ui.font(13),anchor='w',bd=0,padx=0)
        self.key_hint.pack(side='left')
        tk.Frame(self.panel,bg='#deebe3',height=max(1,ui.px(1))).pack(fill='x',pady=(ui.px(14),0))
        row=self.row()
        self.label(row,'资源包',True,10)
        self.member_btn=self.btn(row,'会员同步…',self.member,True)
        self.export_btn=self.btn(row,'导出…',self.export)
        self.scope=self.combo(row,['整个仓库','当前 Profile  ·  '+ui.active],self.estimate)
        row=self.row(margin=5)
        self.delta=tk.BooleanVar(self.win)
        self.check(row,'增量导出（选择基包）',self.delta)
        self.size=self.label(row,'')
        self.size.pack_configure(side='right')
        self.import_btn=self.btn(self.footer,'导入资源包…',self.choose_pack,True)
        self.btn(self.footer,'关闭',self.close)
        self.verify_btn=self.btn(self.footer,'检查完整性',self.verify,left=True)
        self.sync_btn=self.btn(self.footer,'刷新清单',self.sync,left=True)
        for v in (self.folder,self.endpoint,self.bucket,self.access,self.secret):v.trace_add('write',self.changed)
        self.changed()
        self.estimate()
        self.present(self.mode)

    def settings(self):
        old=self.m.cache.storage
        if self.mode.current()!=1:
            return Storage('local',self.folder.get().strip(),old.endpoint,old.bucket,old.sealed)
        endpoint=self.endpoint.get().strip().rstrip('/')
        bucket=self.bucket.get().strip()
        same=(old.endpoint.rstrip('/').lower(),old.bucket)==(endpoint.lower(),bucket)
        return Storage('s3',self.folder.get().strip(),endpoint,bucket,old.sealed if same and not self.forget else '')

    def toggle_forget(self):
        self.forget=not self.forget
        self.access.set('')
        self.secret.set('')
        self.changed()

    def key_settings(self):
        s=self.settings().validate()
        if s.s3 and (self.access.get() or self.secret.get()):
            return s3_credentials.seal(s,self.access.get(),self.secret.get())
        return s

    def test_connection(self):
        try:s=self.key_settings()
        except Problem as exc:
            self.note(str(exc),True)
            return
        def done(msg):
            self.note(msg+' 测试不会保存设置。')
            self.ui.status.set('已完成只读连接测试。')
        self.run(lambda:s3_credentials.probe(s),done,'正在测试 S3 连接…')

    def changed(self,*args):
        s=self.settings()
        if getattr(self,'show_s3',None)!=s.s3:
            self.show_s3=s.s3
            self.local.pack_forget()
            self.remote.pack_forget()
            (self.remote if s.s3 else self.local).pack(fill='x')
            if s.s3:self.test_btn.pack(side='right',before=self.mode,padx=(self.px(8),0))
            else:self.test_btn.pack_forget()
        typed=s.s3 and bool(self.access.get() or self.secret.get())
        changed=typed or s!=self.m.cache.storage
        if typed:hint='保存时由 Windows 加密，桌面和命令行共用。'
        elif s.sealed:hint='已加密保存。两项留空可保留原密钥，填写两项可更换。'
        elif self.forget:hint='保存后移除界面密钥，恢复读取本机环境变量或凭据文件。'
        else:hint='填写两项以加密保存。留空时读取本机环境变量或桌面 Nexus 文件。'
        self.key_hint.configure(text=hint)
        if s.sealed or self.forget:
            self.clear_btn.configure(text='撤销移除' if self.forget else '移除已存密钥')
            self.clear_btn.pack(side='right')
        else:self.clear_btn.pack_forget()
        self.save_btn.configure(state='normal' if changed else 'disabled')
        for b in (self.verify_btn,self.sync_btn,self.import_btn,self.export_btn,self.member_btn):
            b.configure(state='disabled' if changed else 'normal')
        if not self.ui.stock:self.export_btn.configure(state='disabled')
        if changed and s.s3:self.note('建议使用 HTTPS。可先测试连接，再点「保存设置」。')
        else:self.note('请先保存仓库设置。' if changed else '资源包会包含原始模组文件。仅分享获得分发许可的内容，请从可信来源导入。')

    def close(self):
        if not self.saving:
            self.access.set('')
            self.secret.set('')
        return super().close()

    def pick(self):
        f=filedialog.askdirectory(parent=self.ui.root,title='选择独立的本地仓库目录',mustexist=True)
        if f:self.folder.set(str(Path(f)))

    def save(self):
        try:s=self.key_settings()
        except Problem as exc:
            self.note(str(exc),True)
            return
        clearing=s.s3 and self.forget and not s.sealed
        def commit():
            if s.s3 and not s.sealed and not clearing:s3_credentials.credentials(s)
            configure(self.m,s)
        def saved(_):
            self.forget=False
            self.access.set('')
            self.secret.set('')
            self.changed()
            self.estimate()
            if s.s3 and not clearing:self.ui.read_shared_mods()
            self.note('已移除界面保存的密钥。' if clearing else '仓库设置已保存。可点「刷新清单」读取新增模组和已确认的版本。')
            self.ui.status.set('已切换至'+s.label+'。')
        self.run(commit,saved,'正在保存仓库设置…')

    def selection(self):
        n=self.scope.current()
        if n==0:return 'all',None
        if n==1:return 'profile',self.ui.active
        return 'preset',self.presets[n-2].key

    def estimate(self,*args):
        self.presets=stocked_presets(self.ui.stock)
        options=['整个仓库','当前 Profile  ·  '+self.ui.active]+['预设  ·  '+p.name for p in self.presets]
        self.scope.configure(values=options)
        if self.scope.get() not in options:self.scope.current(0)
        if not self.ui.stock:
            self.size.configure(text=self.ui.stock_message or '仓库暂无资源包')
            self.export_btn.configure(state='disabled')
            return
        if not self.saving and self.settings()==self.m.cache.storage and not self.access.get() and not self.secret.get():
            self.export_btn.configure(state='normal')
        try:
            rows,_=packs.contents(self.m,*self.selection())
            if any(token(x) not in self.ui.stock for x in rows):
                self.size.configure(text=f'仓库已有 {len(self.ui.stock)} 个包，导出范围内有缺包')
            else:self.size.configure(text=f'预计 {len(rows)} 个包  ·  {sum(x["bytes"] for x in rows)/1e6:.1f} MB')
        except Problem as exc:self.size.configure(text=str(exc)[:25])

    def export(self):
        base=None
        if self.delta.get():
            base=filedialog.askopenfilename(parent=self.ui.root,title='选择之前导出的基包',filetypes=PACKS)
            if not base:return
        mode,name=self.selection()
        path=filedialog.asksaveasfilename(parent=self.ui.root,title='保存资源包',filetypes=PACKS,
                  initialfile='FarmMods-'+('Delta' if base else name or 'All')+'.fmpack',defaultextension='.fmpack')
        if not path:return
        def done(n):
            self.note(f'已导出 {n} 个文件。'+str(path))
            self.ui.status.set('资源包导出完成。')
        self.run(lambda:packs.export_pack(self.m,path,mode,name,base),done,'正在准备导出…')

    def member(self):
        if self.saving or self.member_btn.instate(['disabled']):return
        from sync_window import MemberSync
        self.close()
        return MemberSync(self.ui)

    def choose_pack(self):
        path=filedialog.askopenfilename(parent=self.ui.root,title='选择受信任的资源包',filetypes=PACKS)
        if path:self.preview(path)

    def preview(self,path):
        def show(info):
            self.close()
            ImportPack(self.ui,path,info)
        self.run(lambda:packs.inspect_pack(path),show,'正在读取资源包…')

    def verify(self):
        self.run(lambda:packs.audit(self.m),self.note,'正在检查仓库，仅统计仓库内的文件…')

    def sync(self):
        def done(lib):
            self.estimate()
            self.note('已刷新仓库清单。' if self.m.cache.storage.s3 else f'已刷新，仓库中有 {len(self.ui.stock)} 个包。')
            self.ui.status.set('已刷新仓库。')
        self.run(lambda:refresh(self.m),done,'正在读取新增模组清单…')


class ImportPack(Sheet):
    def __init__(self,ui,path,info):
        super().__init__(ui,'导入资源包',Path(path).name[:58])
        row=self.row(margin=20)
        count=len(set(info['files'].values()))
        self.label(row,f'{count} 个包  ·  需复用 {len(info["reuse"])} 个  ·  目标为{ui.m.cache.storage.label}',True)
        self.name=tk.StringVar(self.win)
        if info.get('recipe'):
            row=self.row()
            self.label(row,'新建 Profile（可选）')
            self.field(row,self.name)
            self.label(self.row(margin=0),'留空只导入模组及版本记录，填写新名称可同时还原组合。')
        self.note('模组可能含有可执行代码，请确认来源可信。不会切换或覆盖当前配置。')
        self.go=self.btn(self.footer,'确认导入',lambda:self.submit(path),True)
        self.cancel=self.btn(self.footer,'取消',self.close)
        self.present(self.cancel)

    def submit(self,path):
        create=self.name.get().strip()
        def done(n):
            self.close()
            self.ui.refresh_targets()
            self.ui.status.set(f'导入完成，新增 {n} 个文件。'+('已新建 '+create if create else '已有文件已复用。'))
        self.run(lambda:packs.import_pack(self.ui.m,path,create),done,'正在校验资源包…')



class AddMod(Sheet):
    def __init__(self,ui):
        self.m=ui.m
        super().__init__(ui,'新增模组',f'从 Nexus 添加到{self.m.cache.storage.label}，所有 Profile 都能使用。')
        self.value=tk.StringVar(self.win)
        self.add=tk.BooleanVar(self.win,value=not ui.mode)
        self.manual=None
        self.records=[]
        row=self.row(margin=18)
        self.label(row,'模组地址或 ID',True)
        self.resolve_btn=self.btn(row,'解析模组',self.resolve)
        self.input=self.field(row,self.value)
        self.value.trace_add('write',self.reset)
        self.input.bind('<Return>',lambda e:self.enter_input())
        self.label(self.row(margin=0),'支持星露谷 Nexus 地址、数字 ID 和从官网获得的 NXM 授权链接。')
        row=self.row(margin=4)
        self.label(row,'安装文件',True,10)
        self.files=self.combo(row,[],self.select)
        self.desc=self.label(self.row(margin=0),'')
        self.desc.configure(wraplength=self.px(630))
        row=self.row()
        self.btn(row,'原站下载 ↗',self.original,left=True)
        self.btn(row,'选择已下载的文件…',self.attach,left=True)
        self.attachment=self.label(row,'')
        if ui.mode:
            self.label(self.row(),'确认入库后，请到「游戏默认目录」的「从仓库安装」中选择模组。')
        else:self.check(self.row(),'加入当前 Profile 的待应用列表',self.add)
        self.submit_btn=self.btn(self.footer,'确认入库',self.submit,True)
        self.btn(self.footer,'取消',self.close)
        self.reset()
        self.present(self.input)

    def enter_input(self):
        self.resolve()
        return 'break'

    def reset(self,*args):
        self.records=[]
        self.manual=None
        self.files.set('')
        self.files['values']=()
        self.desc.configure(text='解析后可核对版本和文件大小。')
        self.attachment.configure(text='')
        self.submit_btn.configure(state='disabled')
        self.note('支持会员直下。需要手动授权时可到原站下载，然后选择已下载的原包。仅安装可信作者的文件。')

    def original(self):
        try:
            mid,fid,_=nexus_add.parse_link(self.value.get())
            if self.records:fid=self.records[self.files.current()]['fileId']
            webbrowser.open(nexus_add.webpage(mid,fid))
        except Problem as ex:self.note(str(ex),True)

    def resolve(self):
        raw=self.value.get()
        self.reset()
        self.run(lambda:nexus_add.discover(self.m,raw),self.display,'正在核对仓库和 Nexus 文件…')

    def display(self,entries):
        self.records=entries
        self.files['values']=[f'{e.get("variant",e.get("name",e["fileName"]))}  ·  {e.get("version","手动")}'
                              +(f'  ·  #{e["fileId"]}' if e.get('fileId') else '') for e in entries]
        self.files.current(0)
        self.select()

    def select(self,*args):
        if not self.records:return
        self.manual=None
        self.attachment.configure(text='')
        e=self.records[self.files.current()]
        self.desc.configure(text=f'{e["fileName"][:61]}  ·  {e["bytes"]/1e6:.2f} MB')
        self.submit_btn.configure(state='normal')
        if e.get('sha256'):self.note('该版本已收录。会优先复用原包并核对 SHA-256。')
        else:self.note('入库时解析 SMAPI 前置和内置中文。请核对版本，独立汉化与纯贴图无法单独作为新模组安装。')

    def attach(self):
        raw=self.value.get()
        try:nexus_add.parse_link(raw)
        except Problem as ex:
            self.note(str(ex),True)
            return
        path=filedialog.askopenfilename(parent=self.ui.root,title='选择从 Nexus 下载的原包',
                                       filetypes=[('模组压缩包','*.zip *.7z *.rar')])
        if not path:return
        try:
            if not self.records:self.display([nexus_add.offline_entry(raw,Path(path))])
            self.manual=Path(path)
            self.attachment.configure(text=self.manual.name[:26])
            self.note('将使用选中的压缩包。首次导入只记录本机校验值，请确认下载来源和文件编号。')
        except (Problem,OSError) as exc:self.note(str(exc),True)

    def submit(self):
        i=self.files.current()
        if i<0:return
        ui=self.ui
        raw=self.value.get()
        record=self.records[i]
        path=self.manual
        select=self.add.get()
        def finish(key):
            self.close()
            e=ui.lib.items[key]
            msg='已入库 '+e['name']+'。'
            if ui.mode:
                ui.game_view.tab.set('从仓库安装')
                ui.game_view.term.set(key)
                ui.status.set(msg+'请在「从仓库安装」中核对后安装。')
                return
            if e.get('missing'):
                msg+='请先补齐前置 '+', '.join(e['missing'])
            elif select and key not in NO_INSTALL:
                try:
                    if key not in ui.included:
                        roots=list(ui.selected)+[key]
                        ui.lib.plan(roots,ui.zh.get())
                        ui.selected=roots
                        msg+='点击「应用更改」安装。'
                    else:msg+='当前配置已经包含此模组。'
                except Problem as exc:msg+=str(exc)
            ui.group.set('全部模组')
            ui.current_key=key
            ui.term.set('' if key in ui.rules.hidden else key)
            ui.replan()
            ui.status.set(msg)
        self.run(lambda:nexus_add.ingest(self.m,raw,record,path),finish,'正在核对安装文件…')

