"""In-window repository sync. Tk widgets are only touched on the UI thread."""
import os
import threading
import tkinter as tk
from tkinter import ttk

import member_sync
import translation_delta
from manager import Library, Problem, token
from presets import PRESETS
from repository_window import Sheet, WHITE, GREEN, INK, MUTED


class MemberSync(Sheet):
    def __init__(self,ui):
        super().__init__(ui,'会员同步','从 Nexus 和作者的 GitHub 下载指定版本。只补齐仓库，不修改 Profile 和存档。')
        self.lib=Library()
        self.storage=storage=ui.m.cache.storage
        self.sync_ticket=None
        self.stop=threading.Event()
        self.bundled=member_sync.BUNDLE.is_file()
        self.has_rules=translation_delta.RULES.is_file()
        px=self.px
        dest=storage.endpoint+'/'+storage.bucket if storage.s3 else storage.folder
        tk.Label(self.panel,text=storage.label+'  ·  '+dest,anchor='w',bg='#eff6ef',fg=GREEN,
                 font=ui.font(14),padx=px(12),pady=px(8),wraplength=px(626),justify='left').pack(fill='x',pady=(px(14),0))
        row=self.row()
        self.label(row,'同步范围',True,10)
        self.keys=[None]+[p.key for p in PRESETS]
        choices=['全部内置清单']+['预设  ·  '+p.name for p in PRESETS]
        if self.bundled:
            self.keys.append('translations')
            choices.append('仅内嵌汉化（无需会员）')
        self.scope=self.combo(row,choices,self.preview)
        self.count=tk.Label(self.panel,anchor='w',bg=WHITE,fg=INK,font=ui.font(14,'bold'))
        self.count.pack(fill='x',pady=(px(5),0))
        self.complete=tk.BooleanVar(self.win,value=self.has_rules)
        row=self.row(margin=3)
        self.check(row,'自动补全中文翻译（推荐）',self.complete)
        self.complete_btn=self.controls[-1]
        self.complete_btn.configure(command=self.preview)
        row=self.row()
        self.label(row,'Nexus 密钥',True,10)
        self.key=tk.StringVar(self.win)
        self.key_entry=self.field(row,self.key)
        self.key_entry.configure(show='●',exportselection=False)
        self.hint=tk.Label(self.panel,anchor='w',bg=WHITE,fg=MUTED,font=ui.font(13))
        self.hint.pack(fill='x')
        self.bar=ttk.Progressbar(self.panel,mode='determinate')
        self.bar.pack(fill='x',pady=(px(16),px(9)))
        body=tk.Frame(self.panel,bg='#f4f7f4')
        body.pack(fill='x')
        self.detail=tk.Text(body,bg='#f4f7f4',fg=INK,height=4,width=1,bd=0,padx=px(10),pady=px(8),
                            wrap='char',font=ui.font(14),state='disabled',takefocus=False)
        scroll=ttk.Scrollbar(body,command=self.detail.yview)
        scroll.pack(side='right',fill='y')
        self.detail.configure(yscrollcommand=scroll.set)
        self.detail.pack(side='left',fill='both',expand=True)
        self.go=self.btn(self.footer,'开始同步',self.start,True)
        self.back_btn=self.btn(self.footer,'返回仓库',self.back,left=True)
        self.stop_btn=self.btn(self.footer,'停止同步',self.cancel)
        self.stop_btn.configure(state='disabled')
        self.preview()
        self.present(self.scope)

    def describe(self,text):
        self.detail.configure(state='normal')
        self.detail.delete('1.0','end')
        self.detail.insert('end',text)
        self.detail.configure(state='disabled')

    def preview(self,*args):
        if self.saving:return
        self.go.configure(state='normal',text='开始同步')
        self.bar.configure(value=0)
        scope=self.keys[self.scope.current()]
        self.standalone=scope=='translations'
        self.complete_btn.configure(state='normal' if self.has_rules and not self.standalone else 'disabled')
        try:self.rows=member_sync.selection(self.lib,scope,complete=self.complete.get() or not self.has_rules)
        except Problem as exc:
            self.rows=[]
            self.go.configure(state='disabled')
            self.note(str(exc),True)
            return
        counts={source:sum(e['source']==source for e in self.rows) for source in ('nexus','github','local')}
        zh='内嵌汉化' if self.standalone else ('补全汉化' if self.has_rules else '未随附汉化')
        size=sum(e['bytes'] for e in self.rows if e['source']!='local')/2**20
        self.count.configure(text=f"共 {len(self.rows)} 个包    ·    Nexus {counts['nexus']}    ·    GitHub {counts['github']}    ·    {zh} {counts['local']}")
        self.key_entry.configure(state='normal' if counts['nexus'] else 'disabled')
        if not counts['nexus']:
            self.key.set('')
            hint='内嵌汉化不需要 Nexus 账号，导入后按原有汉化规则使用。'
        elif os.getenv('NEXUS_API_KEY','').strip():
            hint='已检测到 NEXUS_API_KEY。留空使用环境变量，手动输入仅本次有效。'
        else:hint='在 Nexus 账号的 API Access 中获取个人 API Key。只在本次同步时使用。'
        self.hint.configure(text=hint)
        text=f'先检查已有文件，最多下载 {size:.1f} MiB。下载后核对大小和 SHA-256。'
        if self.standalone:
            text+='\n私人版将直接导入内嵌汉化，不下载本体。请勿公开分发。'
        elif not self.has_rules:
            text+='\n此构建未附汉化规则，缺少的本地汉化需自行导入。'
        elif self.complete.get():
            text+='\n用匹配的原包和增量译文生成完整汉化包，另存到当前仓库，保留原文件。'
            if any(e.get('fileId')==-126216 for e in self.rows):
                text+='\n水族馆原汉化为 RAR 格式，补全此包需安装 7-Zip。'
        else:
            text+='\n仅同步上游原包和原汉化，不生成补充汉化，也不会删除已有汉化。'
        self.describe(text)
        self.note('支持中途停止。再次同步会跳过已入库的文件。')

    def progress(self,status,n,total,name):
        self.bar.configure(maximum=total,value=n)
        if not self.stop.is_set():
            self.ui.status.set(f'{status}  {n}/{total}  ·  {name[:55]}')

    def start(self):
        if self.saving or self.ui.busy or not self.rows:return
        cache=self.ui.m.cache
        if self.storage!=cache.storage:
            self.note('仓库设置已变化，请返回仓库重新打开。',True)
            return
        credential=self.key.get().strip() or os.getenv('NEXUS_API_KEY','').strip()
        self.key.set('')
        self.describe('已入库的包会自动跳过。如遇中断，可再次同步补齐。')
        self.stop=stop=threading.Event()
        self.sync_ticket=ticket=object()
        events=self.ui.events
        home=self.ui.m.home
        rows=self.rows
        standalone=self.standalone
        def progress(*args):events.put(('member-progress',(ticket,args)))
        def work():
            batch=member_sync.scan(cache,rows,stop,progress,standalone=standalone)
            if batch.nexus:progress('验证会员',0,len(batch.pending),'Nexus Mods')
            return member_sync.execute(home,cache,batch,credential,stop=stop,progress=progress)
        def done(batch):
            self.ui.refresh_stock()
            self.ui.render()
            retry=bool(batch.errors or batch.skipped)
            self.go.configure(text='继续同步' if retry else '再次同步')
            lines=[f"{token(e)}  {e['name']}  ·  {reason}" for e,reason in batch.errors]
            lines.extend('未随附  ·  '+e['name'] for e in batch.missing)
            if batch.skipped:lines.append('同步已停止。再次同步会跳过已入库的文件。')
            self.describe('\n'.join(lines) or '仓库已同步。返回主界面即可选择模组或从预设创建配置。')
            self.note(batch.summary(),retry or bool(batch.missing))
            self.ui.status.set(batch.summary())
        self.run(work,done,'正在检查仓库…')
        self.stop_btn.configure(state='normal')

    def cancel(self):
        self.stop.set()
        self.stop_btn.configure(state='disabled')
        self.ui.status.set('正在停止，等待已开始的文件处理完成…')

    def close(self):
        if not self.saving:self.key.set('')
        return super().close()

    def back(self):
        if not self.saving:
            self.close()
            self.ui.warehouse()
