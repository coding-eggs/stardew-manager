"""Non-blocking checks and an explicit per-Profile update review."""
from dataclasses import replace
import threading
import time
import tkinter as tk
from tkinter import ttk
import webbrowser

from manager import Manager, Problem
from profile_dialog import Modal, dialog_styles, WHITE, INK, GREEN, MUTED, RED
from settings_window import switch_image
from updates import Preferences, check, apply_report

INTERVALS={'关闭定时':0,'每 6 小时':6,'每 12 小时':12,'每 24 小时':24,'每 2 天':48,'每 7 天':168}


class UpdateChecks:
    def __init__(self,ui,automatic):
        self.ui=ui
        self.options=Preferences.load(ui.m.home)
        self.timer=None
        self.running=False
        self.reports={}
        self.progress=''
        self.error=''
        self.cancel=threading.Event()
        if automatic:self.schedule(startup=True)

    def schedule(self,startup=False):
        root=self.ui.root
        if self.timer is not None:root.after_cancel(self.timer)
        self.timer=None
        delay=2500 if startup and self.options.startup else self.options.hours*3600000
        if delay:self.timer=root.after(delay,self.tick)

    def tick(self):
        self.timer=None
        if self.ui.busy or self.running:
            self.timer=self.ui.root.after(60000,self.tick)
        else:self.start()

    def shutdown(self):
        self.cancel.set()
        self.discard()
        if self.timer is not None:self.ui.root.after_cancel(self.timer)

    def discard(self,name=None):
        for key in ([name] if name else list(self.reports)):
            old=self.reports.pop(key,None)
            if old:old.discard()

    def stop(self):
        self.cancel.set()
        self.progress='正在停止检查，等待当前文件处理完毕…'
        self.display()

    def report(self):
        r=self.reports.get(self.ui.active)
        if r and r.rev and (r.rev!=self.ui.rev or (r.storage is not None and r.storage!=self.ui.m.cache.storage)):
            self.discard(self.ui.active)
            return None
        return r

    def display(self):
        ui=self.ui
        self.report()
        count=sum(len(r.changes) for r in self.reports.values())
        ui.updates_btn.configure(text='检查中…' if self.running else f'模组更新 ({count})' if count else '模组更新')
        if isinstance(ui.profile_dialog,UpdateWindow):ui.profile_dialog.refresh()

    def start(self,name=None,prepare=None):
        if self.running or self.ui.busy:return
        options=self.options if prepare is None else replace(self.options,prepare=prepare)
        self.running=True
        self.cancel=threading.Event()
        self.progress='正在读取已应用的 Profile…'
        self.error=''
        self.display()
        manager=self.ui.m
        events=self.ui.events
        cancel=self.cancel
        def scan():
            def post(text):
                if not cancel.is_set():events.put(('update-progress',text))
            try:
                m=Manager(home=manager.home,game=manager.game,seed=manager.cache.seed,
                          saves_root=manager.saves.root,log=lambda _:None)
                reports=check(m,[name] if name else m.names(),options,post,cancel.is_set)
                events.put(('update-result',(name,reports,'')))
            except Exception as exc:
                events.put(('update-result',(name,{},str(exc) if isinstance(exc,Problem) else '检查失败，请稍后重试。')))
        threading.Thread(target=scan,name='FarmMods update check',daemon=True).start()

    def receive(self,event,value):
        if event=='update-progress':
            if self.cancel.is_set():return
            self.progress=value
            if isinstance(self.ui.profile_dialog,UpdateWindow):self.ui.profile_dialog.summary.set(value[:72])
            return
        name,reports,self.error=value
        self.running=False
        if self.cancel.is_set() or self.error:
            if self.cancel.is_set():self.error='本次检查已取消。'
            for report in reports.values():report.discard()
            self.report()
            if any(r.ready for k,r in self.reports.items() if name is None or k==name):
                self.error='已保留上次待确认的更新。'+self.error
        else:
            if name is None:
                for missing in self.reports.keys()-reports.keys():self.discard(missing)
            for key,fresh in reports.items():
                old=self.reports.get(key)
                # Replace a whole, validated batch. Never combine candidates from
                # different checks or revive a batch rejected by compatibility checks.
                if (old and old.ready and (old.storage is None or old.storage==self.ui.m.cache.storage)
                        and (not fresh.rev or (fresh.rev==old.rev and fresh.issues and not fresh.changes))):
                    old.refresh_error=' / '.join(fresh.issues) or '检查未完成。'
                    fresh.discard()
                    continue
                self.discard(key)
                self.reports[key]=fresh
        self.schedule()
        self.display()


class UpdateWindow(Modal):
    def __init__(self,ui):
        self.checks=c=ui.updates
        super().__init__(ui,'模组更新',f'当前 Profile  ·  {ui.active}。后台检查所有配置，更新仅应用到当前配置。',746)
        px=ui.px
        prefix=dialog_styles(ui)
        self.failure=''
        self.images=[switch_image(ui,on) for on in (False,True)]
        row=tk.Frame(self.panel,bg=WHITE)
        row.pack(fill='x',pady=(px(15),px(10)))
        self.options=[]
        self.flags={}
        for key,label in [('startup','启动时检查'),('prepare','自动准备更新'),('upstream','同时查 Nexus / GitHub')]:
            flag=self.flags[key]=tk.BooleanVar(self.win,value=getattr(c.options,key))
            b=tk.Checkbutton(row,text='  '+label,variable=flag,command=self.configure_options,indicatoron=False,
                image=self.images[0],selectimage=self.images[1],compound='left',font=ui.font(14),
                bg=WHITE,fg=INK,selectcolor=WHITE,activebackground=WHITE,activeforeground=GREEN,relief='flat',
                bd=0,padx=0,pady=0,highlightbackground=WHITE,highlightcolor=GREEN,highlightthickness=px(1),
                takefocus=True,cursor='hand2')
            b.pack(side='left',padx=(0,px(16)))
            self.options.append(b)
        self.interval=ttk.Combobox(row,state='readonly',values=list(INTERVALS),width=12,font=ui.font(14))
        self.interval.current(list(INTERVALS.values()).index(c.options.hours))
        self.interval.pack(side='right')
        self.interval.bind('<<ComboboxSelected>>',self.configure_options)
        self.summary=tk.StringVar(self.win)
        tk.Label(self.panel,bg=WHITE,fg=GREEN,font=ui.font(14,'bold'),textvariable=self.summary,
                 anchor='w',padx=0,bd=0,width=1).pack(fill='x',pady=(0,px(9)))
        table=tk.Frame(self.panel,width=px(746),height=px(226),bg=WHITE)
        table.pack(fill='x')
        table.pack_propagate(False)
        self.tree=tree=ttk.Treeview(table,columns=('name','old','new','source','status'),
                                   show='headings',selectmode='browse',height=5)
        for k,title,width in [('name','模组 / 汉化',242),('old','当前版本',111),('new','新版',111),
                              ('source','来源',107),('status','检查结果',130)]:
            tree.heading(k,text=title,anchor='w')
            tree.column(k,width=px(width),minwidth=px(75),anchor='w',stretch=k=='name')
        tree.tag_configure('ready',foreground=GREEN)
        tree.tag_configure('blocked',foreground='#995219')
        scroll=ttk.Scrollbar(table,command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        tree.pack(fill='both',expand=True)
        tree.bind('<<TreeviewSelect>>',lambda _:self.details())
        self.empty=tk.Frame(table,bg=WHITE)
        self.headline=tk.Label(self.empty,font=ui.font(17,'bold'),fg=INK,bg=WHITE)
        self.headline.pack()
        self.hint=tk.Label(self.empty,font=ui.font(14),fg=MUTED,bg=WHITE,wraplength=px(670))
        self.hint.pack(pady=(px(6),0))
        self.info=tk.Label(self.panel,bg=WHITE,fg=MUTED,anchor='nw',font=ui.font(14),height=3,
                           justify='left',bd=0,padx=0,wraplength=px(742))
        self.info.pack(fill='x',pady=(px(10),px(8)))
        footer=tk.Frame(self.panel,bg=WHITE)
        footer.pack(fill='x')
        def button(label,fn,go=False):
            b=ttk.Button(footer,text=label,command=fn,style=prefix+('Confirm' if go else 'Cancel')+'.TButton',cursor='hand2')
            b.pack(side='right',padx=(px(8),0))
            return b
        self.apply_btn=button('确认并应用',self.apply,True)
        self.check_btn=button('检查新版',lambda:c.stop() if c.running else c.start(ui.active))
        self.prepare_btn=button('准备更新',lambda:c.start(ui.active,True))
        self.original_btn=ttk.Button(footer,text='原下载页 ↗',style=prefix+'Cancel.TButton',command=self.original)
        self.original_btn.pack(side='left')
        self.refresh()
        self.present(self.check_btn)

    def enter(self,event):
        if isinstance(event.widget,(ttk.Button,tk.Button,tk.Checkbutton)):event.widget.invoke()
        return 'break'

    def configure_options(self,event=None):
        try:
            options=Preferences(hours=INTERVALS[self.interval.get()],**{k:v.get() for k,v in self.flags.items()})
            options.save(self.ui.m.home)
            if options.upstream!=self.checks.options.upstream:
                self.checks.discard()
                self.checks.error=''
            self.checks.options=options
            self.checks.schedule()
            self.checks.display()
        except (OSError,Problem) as exc:
            self.failure='设置未保存。'+str(exc)[:120]
            self.details()

    def refresh(self):
        c=self.checks
        report=c.report()
        busy=c.running or self.saving
        self.failure=''
        self.check_btn.configure(text='取消检查' if c.running else '检查新版',
                                 state='disabled' if self.saving or (c.running and c.cancel.is_set()) else 'normal')
        for b in self.options:b.configure(state='disabled' if busy else 'normal')
        self.interval.configure(state='disabled' if busy else 'readonly')
        self.tree.delete(*self.tree.get_children())
        self.items={}
        if report:
            for item in report.changes:
                self.items[item.key]=item
                tag='ready' if item.status=='待应用' else 'blocked' if item.status=='已拦截' else ''
                source=self.ui.m.cache.storage.label if item.source=='S3' else item.source
                self.tree.insert('','end',iid=item.key,values=(item.name,item.old,item.new,source,item.status),tags=(tag,))
            self.summary.set(time.strftime('%m-%d %H:%M  ',time.localtime(report.checked))+report.message())
            if report.refresh_error:self.summary.set('本次检查未完成，已保留上次待确认的更新。')
        else:self.summary.set('尚未检查此配置。当前使用'+self.ui.m.cache.storage.label+'。')
        if c.running:self.summary.set(c.progress[:72])
        if c.error:self.summary.set(c.error[:72])
        if self.items:
            self.empty.place_forget()
            self.tree.selection_set(next(iter(self.items)))
        else:
            title,hint='等待检查','点击「检查新版」核对当前配置的模组、前置和汉化。'
            if c.running:title,hint='正在检查版本…','可以关闭此面板，检查会在后台继续。'
            elif report:
                if report.issues:title,hint='检查未完成','请查看下方提示，恢复连接或修复配置后重新检查。'
                elif not report.count:title,hint='当前配置为空','添加模组并应用后，即可检查新版。'
                else:title,hint='未发现稳定新版',report.runtime
                others=[n for n,r in c.reports.items() if n!=self.ui.active and r.changes]
                if others:hint='另有更新待查看，请切换到「'+'」「'.join(others[:3])+'」。'
            self.headline.configure(text=title)
            self.hint.configure(text=hint)
            self.empty.place(relx=.5,rely=.56,anchor='center')
        ready=len(report.ready) if report else 0
        prepare=any(x.status=='发现新版' for x in self.items.values())
        self.prepare_btn.configure(state='normal' if prepare and not busy else 'disabled')
        self.apply_btn.configure(text=f'确认并应用 ({ready})' if ready else '确认并应用',
                                 state='normal' if ready and not busy and not self.ui.dirty() else 'disabled')
        self.details()

    def item(self):
        sel=self.tree.selection()
        return self.items.get(sel[0]) if sel else None

    def original_url(self):
        item=self.item()
        if not item:return
        entry=self.ui.m.lib.items.get(item.key)
        if not entry:entry=self.ui.m.lib.by_file[int(item.key[1:])]
        if entry['source']=='nexus':
            return 'https://www.nexusmods.com/stardewvalley/mods/'+str(entry['modId'])+'?tab=files'
        if entry['source']=='github':return entry['url'].split('/releases/')[0]+'/releases'

    def original(self):
        url=self.original_url()
        if url:webbrowser.open(url)

    def details(self):
        r=self.checks.report()
        item=self.item()
        self.original_btn.configure(state='normal' if self.original_url() and not self.saving else 'disabled')
        if self.saving:return
        if self.failure:
            self.info.configure(text=self.failure,fg=RED)
            return
        notes=[]
        if r and r.refresh_error:notes.append(r.refresh_error[:105])
        if item:notes.append(item.reason)
        if r and r.issues:notes.append(' / '.join(r.issues)[:105])
        if self.ui.dirty():notes.append('请先应用或撤销主界面的更改，再更新。')
        elif r and r.ready:notes.append('确认后同步到'+self.ui.m.cache.storage.label+'，新配置默认使用新版。自动备份关联存档，保留上一版清单供回滚。')
        elif not notes:notes.append('自动准备只下载并检查，不切换版本。定时检查仅在管理器运行期间生效。')
        self.info.configure(text='\n'.join(notes),fg=MUTED)

    def apply(self):
        if self.saving or self.ui.busy or self.apply_btn.instate(['disabled']):return
        ui=self.ui
        report=self.checks.report()
        if not report or not report.ready or ui.dirty():return
        count=len(report.ready)
        self.saving=True
        self.refresh()
        self.info.configure(text='正在校验模组并同步到'+ui.m.cache.storage.label+'，完成前请勿启动游戏…',fg=GREEN)
        def finish():
            self.checks.reports.pop(ui.active,None)
            self.win.destroy()
            ui.refresh_stock()
            ui.load(report.name)
            ui.status.set(f'已更新 {count} 个包并同步到{ui.m.cache.storage.label} · {ui.m.last_install}。')
        def failure(text):
            self.saving=False
            self.refresh()
            self.failure='更新未完成。'+text[:118]
            self.details()
        ui.work(lambda:apply_report(ui.m,report),finish,failure)
