"""FarmMods desktop save management."""
from datetime import datetime
import os
import tkinter as tk
from tkinter import messagebox, ttk
from xml.etree import ElementTree as ET
from steam_saves import Inventory


def summary(path):
    try:
        from manager import is_link
        if is_link(path) or path.stat().st_size>8*1024*1024:return '',''
        info=ET.parse(path)
        name=' · '.join(filter(None,[info.findtext('farmName'),info.findtext('name')]))
        year=int(info.findtext('yearForSaveGame'))
        season=int(info.findtext('seasonForSaveGame'))
        day=int(info.findtext('dayOfMonthForSaveGame'))
        return name,f'{year} 年 {"春夏秋冬"[season]} {day} 日'
    except (OSError,ET.ParseError,TypeError,ValueError,IndexError):return '',''


class SaveWindow:
    def __init__(self,ui):
        self.ui=ui
        self.store=ui.m.saves
        px=ui.px
        win=self.win=tk.Toplevel(ui.root)
        win.title('存档管理  ·  '+ui.active)
        win.transient(ui.root)
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _:self.close())
        win.minsize(min(px(830),win.winfo_screenwidth()-px(40)),px(460))
        frame=ttk.Frame(win,padding=px(18))
        frame.pack(fill='both',expand=True)
        header=ttk.Frame(frame)
        header.pack(fill='x')
        self.title=tk.StringVar()
        self.filter=ttk.Combobox(header,state='readonly',width=21,font=ui.font(14))
        self.filter.pack(side='right')
        self.filter.bind('<<ComboboxSelected>>',lambda _:self.show_rows())
        ttk.Label(header,text='筛选  ',foreground='#526b60').pack(side='right')
        ttk.Label(header,textvariable=self.title,font=ui.font(18,'bold')).pack(side='left')
        self.context=tk.StringVar()
        ttk.Label(frame,textvariable=self.context,foreground='#526b60',wraplength=px(790)).pack(anchor='w',pady=(px(6),px(14)))
        area=ttk.Frame(frame)
        area.pack(fill='both',expand=True)
        tree=self.tree=ttk.Treeview(area,show='headings',selectmode='browse',height=7,
                                   columns=('farm','date','steam','owner','saved','status'))
        for key,text,width in [('farm','农场 · 农夫',180),('date','游戏进度',124),('steam','Steam 账号',195),
                               ('owner','所属 Profile',132),('saved','上次保存',158),('status','状态',134)]:
            tree.heading(key,text=text,anchor='w')
            tree.column(key,width=px(width),anchor='w',minwidth=px(60))
        scroll=ttk.Scrollbar(area,orient='vertical',command=tree.yview)
        tree.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        tree.pack(fill='both',expand=True)
        tree.tag_configure('warning',foreground='#96430a')
        tree.tag_configure('active',foreground='#236c4f')
        tree.tag_configure('cache',foreground='#596b82',background='#f0f4f8')
        tree.bind('<<TreeviewSelect>>',lambda _:self.details())
        self.detail=tk.StringVar()
        ttk.Label(frame,textvariable=self.detail,wraplength=px(770),foreground='#526b60',justify='left',anchor='w').pack(fill='x',pady=px(10))
        row=ttk.Frame(frame)
        row.pack(fill='x')
        ttk.Label(row,text='目标 Profile  ').pack(side='left')
        self.target=tk.StringVar(value=ui.active)
        self.combo=ttk.Combobox(row,textvariable=self.target,values=ui.m.names(),width=16,state='readonly',font=ui.font(15))
        self.combo.pack(side='left',padx=(0,px(8)))
        self.combo.bind('<<ComboboxSelected>>',lambda _:self.details())
        self.actions={}
        for key,label in [('bind','分配到此配置'),('clone','复制到此配置'),('unbind','解除关联'),('backup','立即备份')]:
            b=ttk.Button(row,text=label,command=lambda k=key:self.run(k),style='Go.TButton' if key=='bind' else 'TButton')
            b.pack(side='left',padx=px(3))
            self.actions[key]=b
        bottom=ttk.Frame(frame)
        bottom.pack(fill='x',pady=(px(14),0))
        self.notice=tk.StringVar()
        ttk.Label(bottom,textvariable=self.notice,wraplength=px(480),foreground='#236c4f').pack(side='left')
        for label,fn in [('完成',self.close),('备份目录',self.open_backups),('刷新',self.refresh)]:
            ttk.Button(bottom,text=label,command=fn).pack(side='right',padx=px(3))
        try:self.refresh()
        except Exception:
            win.destroy()
            raise
        win.grab_set()

    def close(self):
        if self.ui.busy:return
        self.win.destroy()
        self.ui.save_status()

    def open_backups(self):
        try:
            self.store.backups.mkdir(exist_ok=True)
            os.startfile(self.store.backups)
        except OSError as ex:messagebox.showerror('无法打开备份',str(ex),parent=self.win)

    def refresh(self,select=None):
        if self.ui.busy:return
        value=self.filter.get()
        inv=self.inventory=Inventory(self.store)
        self.scopes=['all','live','cache']+inv.accounts
        choices=['全部账号','仅游戏目录','仅 Steam 缓存']+[inv.label(uid) for uid in inv.accounts]
        self.filter['values']=choices
        self.filter.current(choices.index(value) if value in choices else 0)
        self.context.set('游戏目录标记为 '+inv.label(inv.current)+'。Steam 缓存仅供查看，不计入当前配置，也不代表实时云端进度。')
        self.show_rows(select)

    def show_rows(self,select=None):
        inv=self.inventory
        scope=self.scopes[self.filter.current()]
        rows=[r for r in inv.rows if scope=='all' or scope==r.account or
              (scope=='live' and r.live) or (scope=='cache' and r.cached)]
        self.rows={r.key:r for r in rows}
        self.slots={r.key:r.live for r in rows if r.live}
        self.tree.delete(*self.tree.get_children())
        active=self.ui.active
        linked=sum(bool(r.live and r.live.profile==active and not r.readonly) for r in rows)
        self.title.set(f'存档管理   ·   {len(rows)} 条    /    当前配置 {linked} 条')
        profiles=self.ui.m.names()
        for row in rows:
            farm,date=summary(row.folder/'SaveGameInfo')
            s=row.live
            missing=s and s.profile in profiles and self.store.missing(s,self.ui.m.current(s.profile)['packages'])
            state=row.status or ('缺少扩展' if missing else '当前配置' if s.profile==active else '游戏目录')
            tag='cache' if not s else 'warning' if row.status or missing else 'active' if s.profile==active else ''
            owner='只读' if row.readonly else s.profile or '未分配'
            modified=row.cached.modified if row.cached else row.modified
            self.tree.insert('','end',iid=row.key,values=(farm or row.name,date or '—',inv.label(row.account),owner,
                             datetime.fromtimestamp(modified).strftime('%Y-%m-%d %H:%M'),state),tags=(tag,))
        if rows:
            key=select if select in self.rows else rows[0].key
            self.tree.selection_set(key)
            self.tree.see(key)
        self.details()

    def details(self):
        selected=self.tree.selection()
        row=self.rows.get(selected[0]) if selected else None
        s=row.live if row else None
        target=self.target.get()
        self.detail.set('没有符合当前筛选条件的存档。')
        if row and row.hint:
            self.detail.set(row.name+'    ·    '+row.hint)
        elif s:
            missing=self.store.missing(s,self.ui.m.current(target)['packages'])
            hint='目标配置缺少 '+'、'.join(missing) if missing else '请确认旧档所需的地图和扩展已安装。'
            self.detail.set(s.name+'    ·    '+hint)
        readonly=not row or row.readonly
        if not self.ui.busy:
            self.notice.set('切换 Steam 账号并完成同步后，请点「刷新」。' if readonly
                            else '复制会创建独立副本，原存档和原归属不变。')
        self.combo.configure(state='disabled' if readonly or self.ui.busy else 'readonly')
        for key,b in self.actions.items():
            enabled=not readonly and not self.ui.busy and not (key in ('clone','bind') and s.status or
                key=='unbind' and not s.profile or key=='bind' and s.profile==target)
            b.configure(state='normal' if enabled else 'disabled')

    def run(self,action):
        if self.ui.busy or not self.tree.selection():return
        slot=self.tree.selection()[0]
        if slot not in self.slots or self.actions[action].instate(['disabled']):return
        s=self.slots[slot]
        target=self.target.get()
        prompts={'bind':f'将 {slot} 分配到「{target}」？原配置将不再显示此存档。',
                 'clone':f'将 {slot} 复制到「{target}」？\n\n副本使用新的游戏 ID，随机事件可能变化。部分模组数据和联机进度可能依赖原 ID。',
                 'unbind':f'解除 {slot} 的关联？存档保留在原处，重新分配后可见。'}
        if action in prompts:
            msg=prompts[action]
            missing=self.store.missing(s,self.ui.m.current(target)['packages'])
            if action!='unbind' and missing:msg+='\n\n目标配置缺少 '+'、'.join(missing)
            if not messagebox.askokcancel('确认操作',msg,parent=self.win):return
        self.notice.set('正在处理，请稍候…')
        self.combo.configure(state='disabled')
        result=[slot,'操作完成']
        def job():
            if action=='clone':
                result[0]=self.store.clone(slot,target,expected=s.account)
                result[1]='已创建独立副本并关联到 '+target
            elif action=='backup':
                result[1]='已备份到 '+self.store.backup(slot,expected=s.account).name
            else:
                self.store.assign(slot,target if action=='bind' else '',expected=s.account)
                result[1]='已关联到 '+target if action=='bind' else '已解除关联，原始文件未改动。'
        def finish():
            self.combo.configure(state='readonly')
            self.refresh(result[0])
            self.notice.set(result[1])
        def error(text):
            self.combo.configure(state='readonly')
            self.notice.set('操作未完成。')
            self.details()
            messagebox.showerror('存档操作失败',text,parent=self.win)
        self.ui.work(job,finish,error)
        self.details()
