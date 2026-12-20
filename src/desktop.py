"""Chinese desktop client. No network services or browser are required."""
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, ttk
from profile_dialog import ProfileDialog, sprout
import webbrowser
import app_updates
from manager import APP, IncompleteInstall, Manager, Problem, NO_AUTO, NO_INSTALL, SEED, token
from mod_tree import ModTree, translation_source
from repository import available_packages
from relationships import CATEGORIES
from game_view import GameView, DEFAULT, VANILLA

INK='#173e33'
GREEN='#236c4f'
MUTED='#526b60'
PAPER='#f5f6ef'
FONT='Microsoft YaHei UI'

def create_root():
    """Set DPI awareness before Tk creates its first native window."""
    if os.name=='nt':
        import ctypes
        user=ctypes.windll.user32
        # The packaged EXE already declares PerMonitorV2 in FarmMods.manifest.
        # A process with its policy set cannot be changed through this API.
        try:
            user.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4))
        except AttributeError:
            try:
                ctypes.windll.shcore.SetProcessDpiAwareness(2)
            except (AttributeError,OSError):
                user.SetProcessDPIAware()
    return tk.Tk()


def window_dpi(root):
    if os.name=='nt':
        import ctypes
        try:
            dpi=ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(root.winfo_id()))
            if dpi:return dpi
        except AttributeError:
            pass
    return round(root.winfo_fpixels('1i'))


class Window:
    def __init__(self,root,manager=None):
        self.root=root
        if os.name=='nt':
            root.iconbitmap(default=str(APP/'FarmMods.ico'))
        else:
            self.app_icon=sprout(root,2)
            root.iconphoto(True,self.app_icon)
        root.title('农场模组管理器  ·  Stardew Valley')
        self.dpi_job=None
        self.profile_dialog=None
        self.adjust_dpi(window_dpi(root))
        root.configure(bg=PAPER)
        self.events=queue.Queue()
        self.m=manager or Manager()
        self.m.log=lambda line:self.events.put(('log',line))
        self.lib=self.m.lib
        self.stock=set()
        self.stock_ticket=None
        self.stock_message=''
        self.stock_storage=None
        self.busy=False
        self.mode=None
        self.inventory={}
        self.name=tk.StringVar()
        self.zh=tk.BooleanVar()
        self.term=tk.StringVar()
        self.group=tk.StringVar(value='全部模组')
        self.rules=self.lib.relations
        self.show_deps=False
        self.status=tk.StringVar(value='就绪')
        self.total=tk.StringVar()
        self.stats=tk.StringVar()
        self.current_key=None
        self.buttons=[]
        self.app_ticket=self.app_tag=None
        self.app_dismissed=False
        from update_window import UpdateChecks
        self.updates=UpdateChecks(self,automatic=manager is None)
        self.style()
        self.layout()
        self.refresh_stock()
        self.open_default()
        self.pending_catalog=None
        if manager is None and self.m.cache.storage.s3:self.read_shared_mods()
        self.term.trace_add('write',lambda *_:self.render())
        root.protocol('WM_DELETE_WINDOW',self.close)
        root.bind('<Control-f>',lambda _:(self.game_view.search if self.mode==DEFAULT else self.search).focus_set()
                  if self.mode!=VANILLA else None)
        root.bind('<Configure>',self.monitor_changed,add='+')
        self.poll_job=root.after(100,self.poll)
        root.bind('<Destroy>',self.cancel_timers,add='+')
        if manager is None and app_updates.supported():
            self.app_ticket=object()
            app_updates.start_check(self.events,self.app_ticket)
            root.after(5000,app_updates.cleanup)

    def cancel_timers(self,event):
        if event.widget is self.root:
            self.updates.shutdown()
            for job in (self.dpi_job,self.poll_job):
                if job is not None:self.root.after_cancel(job)

    def px(self,logical):
        return round(logical*self.dpi/96)

    def font(self,height,*attributes):
        # Negative Tk sizes select physical pixels; apply the monitor scale only once.
        return (FONT,-self.px(height),*attributes)

    def adjust_dpi(self,dpi):
        self.dpi=dpi
        self.root.tk.call('tk','scaling',dpi/72)
        w=min(self.px(1320),self.root.winfo_screenwidth()-self.px(22))
        h=min(self.px(760),self.root.winfo_screenheight()-self.px(92))
        self.root.minsize(min(self.px(930),w),min(self.px(600),h))
        if not hasattr(self,'tree') or self.root.state()=='normal':
            self.root.geometry(f'{w}x{h}')

    def monitor_changed(self,event):
        if event.widget is self.root and self.dpi_job is None:
            self.dpi_job=self.root.after(100,self.refresh_dpi)

    def refresh_dpi(self):
        self.dpi_job=None
        dpi=window_dpi(self.root)
        if dpi==self.dpi:return
        if self.busy or self.profile_dialog:
            self.dpi_job=self.root.after(400,self.refresh_dpi)
            return
        # Tk 8.6 does not rescale explicit pixel dimensions on a monitor change.
        # Rebuild only the view; keep the current edits, filters and profile.
        focused=self.root.focus_get()==self.search
        scroll=self.tree.yview()[0]
        self.adjust_dpi(dpi)
        self.tree.remember()
        expanded=self.tree.expanded
        self.bar.destroy()
        self.pane.destroy()
        self.buttons.clear()
        self.style()
        self.layout()
        self.tree.expanded=expanded
        self.updates.display()
        self.refresh_targets()
        self.render()
        self.tree.yview_moveto(scroll)
        if focused:self.search.focus_set()


    def style(self):
        px=self.px
        s=ttk.Style()
        s.theme_use('clam')
        self.root.option_add('*Font',self.font(15))
        self.root.option_add('*TCombobox*Listbox.font',self.font(15))
        s.configure('.',font=self.font(15),background=PAPER,foreground=INK)
        s.configure('TButton',background='#e3ece4',padding=(px(11),px(7)),width=-6,borderwidth=0)
        s.map('TButton',background=[('active','#d3e6d8')],foreground=[('disabled','#89998f')])
        s.configure('Go.TButton',background=GREEN,foreground='white',font=self.font(15,'bold'))
        s.map('Go.TButton',background=[('disabled','#c9d8cc'),('active','#145337')],foreground=[('disabled','#546657')])
        s.configure('TCombobox',padding=px(6),arrowsize=px(15))
        s.configure('Vertical.TScrollbar',arrowsize=px(14))
        s.configure('Horizontal.TScrollbar',arrowsize=px(14))
        # Clam normally changes both colours on focus. Keeping only the white
        # field background leaves white text when a popup is dismissed.
        s.map('TCombobox',fieldbackground=[('readonly','white')],
              foreground=[('disabled',MUTED),('readonly',INK)],
              selectforeground=[('readonly',INK)],selectbackground=[('readonly','#d6ecda')])
        s.configure('TEntry',padding=px(7))
        s.configure('Treeview',rowheight=px(38),background='white',fieldbackground='white',borderwidth=0)
        s.configure('Catalog.Treeview',indent=px(17))
        s.configure('Catalog.Treeview.Item',indicatorsize=px(15),indicatormargins=(px(5),0,px(5),0))
        s.configure('Filter.Toolbutton',font=self.font(14,'bold'),background=PAPER,foreground=MUTED,
                    borderwidth=0,relief='flat',padding=(px(10),px(7)))
        s.map('Filter.Toolbutton',background=[('selected',GREEN),('active','#deebe3')],
              foreground=[('selected','white'),('active',INK)],relief=[('selected','flat')])
        s.configure('Treeview.Heading',padding=px(8),background='#e3ebe3',font=self.font(14,'bold'))
        s.map('Treeview',background=[('selected','#d6ecda')],foreground=[('selected',INK)])
        s.configure('TCheckbutton',padding=px(4),indicatorsize=px(13),indicatormargin=(0,0,px(5),0))

    def button(self,parent,text,action,go=False,**pack):
        b=ttk.Button(parent,text=text,command=action,style='Go.TButton' if go else 'TButton',takefocus=True)
        b.pack(**pack)
        self.buttons.append(b)
        return b

    def layout(self):
        root=self.root
        px=self.px
        self.bar=bar=tk.Frame(root,bg=INK,padx=px(19),pady=px(12))
        bar.pack(fill='x')
        tk.Label(bar,text='农场模组管理器',bg=INK,fg='#fff5cf',font=self.font(22,'bold')).pack(side='left')
        tk.Label(bar,text='  /  STARDEW VALLEY',bg=INK,fg='#adcdbb',font=('Consolas',-px(14))).pack(side='left')
        self.button(bar,'设置',self.settings_dialog,side='right',padx=(px(9),0))
        self.guide_btn=self.button(bar,'内置参考清单',self.guide,side='right')
        self.save_btn=self.button(bar,'存档管理',self.manage_saves,side='right',padx=px(9))
        self.updates_btn=self.button(bar,'模组更新',self.update_dialog,side='right')
        self.repo_btn=self.button(bar,self.repo_label(),self.warehouse,side='right',padx=(0,px(9)))
        self.pane=pane=ttk.Frame(root,padding=(px(17),px(12)))
        pane.pack(fill='both',expand=True)
        self.app_banner=tk.Frame(pane,bg='#deeee2',padx=px(12),pady=px(5))
        self.app_notice=tk.Label(self.app_banner,bg='#deeee2',fg=INK,font=self.font(14))
        self.app_notice.pack(side='left')
        self.button(self.app_banner,'稍后',self.hide_app_update,side='right',padx=(px(8),0))
        self.app_install_btn=self.button(self.app_banner,'立即更新',self.install_app,True,side='right')
        self.button(self.app_banner,'发布说明 ↗',lambda:webbrowser.open(f'{app_updates.RELEASES}/tag/{self.app_tag}'),
                    side='right',padx=px(8))
        row=ttk.Frame(pane)
        self.launch_row=row
        row.pack(fill='x')
        self.show_app_update(self.app_tag)
        ttk.Label(row,text='启动方式  ',font=self.font(15,'bold')).pack(side='left')
        self.profiles=ttk.Combobox(row,font=self.font(15),textvariable=self.name,state='readonly',width=18)
        self.profiles.pack(side='left',padx=(px(0),px(7)))
        self.profiles.bind('<<ComboboxSelected>>',self.switch)
        self.profile_buttons=[self.save_btn,self.updates_btn]
        for text,fn in [('新建',lambda:self.create(False)),('预设库',self.presets),('复制配置',lambda:self.create(True)),('打开目录',self.open_dir),('回滚',self.rollback)]:
            btn=self.button(row,text,fn,side='left',padx=px(3))
            if text in ('复制配置','回滚'):self.profile_buttons.append(btn)
        self.launch_btn=self.button(row,'启动此配置  ▶',self.launch,True,side='right')
        ttk.Label(pane,textvariable=self.stats,foreground=MUTED).pack(anchor='w',pady=(px(8),px(10)))
        foot=ttk.Frame(pane)
        foot.pack(fill='x',side='bottom',pady=(px(10),px(0)))
        self.apply_btn=self.button(foot,'应用更改',self.apply,True,side='right')
        self.undo_btn=self.button(foot,'撤销选择',lambda:self.load(self.active),side='right',padx=px(7))
        self.reinstall_all_btn=self.button(foot,'全部重装',lambda:self.reinstall(True),side='right')
        self.progress=ttk.Progressbar(foot,mode='indeterminate',length=px(80))
        self.status_label=ttk.Label(foot,textvariable=self.status,foreground=GREEN,anchor='w')
        self.status_label.pack(fill='x',expand=True,side='left')
        self.main=main=ttk.Frame(pane)
        main.pack(fill='both',expand=True)
        self.right=right=tk.Frame(main,bg='white',width=px(340),padx=px(15),pady=px(12))
        right.pack(side='right',fill='y',padx=(px(12),px(0)))
        right.pack_propagate(False)
        self.title=tk.Label(right,font=self.font(18,'bold'),anchor='w',bg='white',fg=INK,wraplength=px(304),justify='left')
        self.title.pack(fill='x')
        self.version_row=tk.Frame(right,bg='#eff6ef',padx=px(9),pady=px(4))
        self.version_label=tk.Label(self.version_row,anchor='w',fg=INK,bg='#eff6ef',font=self.font(14,'bold'),width=1)
        self.history_btn=tk.Button(self.version_row,text='历史版本  ›',command=self.history_dialog,fg=GREEN,
            activeforeground=INK,bg='#eff6ef',activebackground='#dcecdf',font=self.font(14,'bold'),
            bd=0,relief='flat',cursor='hand2',padx=px(5),pady=px(3))
        self.history_btn.pack(side='right')
        self.version_label.pack(side='left',fill='x',expand=True)
        self.buttons.append(self.history_btn)
        actions=ttk.Frame(right)
        actions.pack(side='bottom',fill='x',pady=(px(6),px(0)))
        self.toggle_btn=self.button(actions,'加入配置',self.toggle,True,side='right',fill='x',expand=True)
        self.reinstall_btn=self.button(actions,'重新安装',self.reinstall,side='left',fill='x',expand=True)
        links=ttk.Frame(right)
        links.pack(side='bottom',fill='x')
        self.button(links,'原下载页 ↗',self.original,side='left',fill='x',expand=True)
        self.button(links,'导出原包及汉化',self.export,side='left',fill='x',expand=True,padx=(px(5),px(0)))
        self.detail=tk.Text(right,wrap='char',bg='white',fg=INK,relief='flat',padx=px(0),pady=px(5),spacing1=px(3),spacing3=px(4),cursor='arrow',state='disabled',font=self.font(15))
        self.detail.tag_configure('sub',foreground=MUTED,font=self.font(14))
        self.detail.tag_configure('heading',foreground=GREEN,font=self.font(15,'bold'),spacing1=px(8))
        self.detail.tag_configure('notice',foreground='#97531c')
        self.detail.tag_configure('deps',foreground=GREEN,font=self.font(15,'bold'),spacing1=px(8))
        self.detail.tag_bind('deps','<Button-1>',self.toggle_deps)
        self.detail.tag_bind('deps','<Enter>',lambda _:self.detail.config(cursor='hand2'))
        self.detail.tag_bind('deps','<Leave>',lambda _:self.detail.config(cursor='arrow'))
        detail_scroll=ttk.Scrollbar(right,command=self.detail.yview)
        self.detail.config(yscrollcommand=detail_scroll.set)
        detail_scroll.pack(side='right',fill='y')
        self.detail.pack(fill='both',expand=True)
        self.left=left=ttk.Frame(main)
        left.pack(side='left',fill='both',expand=True)
        filters=ttk.Frame(left)
        filters.pack(fill='x',pady=(0,px(8)))
        self.tabs={}
        for name in ('全部模组',*CATEGORIES,'已选择'):
            tab=ttk.Radiobutton(filters,text=name,variable=self.group,value=name,
                                command=self.render,style='Filter.Toolbutton')
            tab.pack(side='left',padx=(0,px(3)))
            self.tabs[name]=tab
        tools=ttk.Frame(left)
        tools.pack(fill='x',pady=(0,px(9)))
        ttk.Label(tools,text='搜索  ').pack(side='left')
        self.add_mod_btn=self.button(tools,'＋ 新增模组',self.add_mod,True,side='right',padx=(px(6),0))
        self.search=ttk.Entry(tools,font=self.font(15),textvariable=self.term,width=16)
        self.search.pack(side='left',fill='x',expand=True)
        self.search.bind('<Escape>',lambda _:self.term.set(''))
        ttk.Button(tools,text='清空',width=5,command=lambda:self.term.set('')).pack(side='left',padx=px(6))
        ttk.Button(tools,text='全部折叠',command=lambda:self.tree.collapse()).pack(side='left')
        table=ttk.Frame(left)
        table.pack(fill='both',expand=True)
        self.tree=ModTree(table,self)
        self.empty=ttk.Frame(table,padding=px(16))
        self.empty_title=ttk.Label(self.empty,font=self.font(19,'bold'),foreground=INK)
        self.empty_title.pack()
        self.empty_hint=ttk.Label(self.empty,foreground=MUTED,justify='center',wraplength=px(520))
        self.empty_hint.pack(pady=(px(6),px(14)))
        self.button(self.empty,'打开模组仓库',self.warehouse,True)
        self.tree.bind('<<TreeviewSelect>>',self.show)
        self.tree.bind('<Button-1>',self.click_choice)
        self.tree.bind('<space>',self.space_choice)
        options=ttk.Frame(left)
        options.pack(fill='x',pady=(px(8),px(0)))
        self.check=ttk.Checkbutton(options,text='自动安装安全汉化',variable=self.zh,command=self.replan)
        self.check.pack(side='left')
        self.pinned=ttk.Menubutton(options,text='手动前置')
        self.pin_menu=tk.Menu(self.pinned,tearoff=False)
        self.pinned.configure(menu=self.pin_menu)
        ttk.Label(options,textvariable=self.total,foreground=MUTED).pack(side='right')
        self.game_view=GameView(self)

    def refresh_targets(self):
        self.profiles['values']=[*self.m.names(),DEFAULT,VANILLA]

    def render_target(self):
        for btn in self.profile_buttons:
            btn.configure(state='disabled' if self.mode or self.busy else 'normal')
        self.launch_btn.configure(text={DEFAULT:'启动 SMAPI  ▶',VANILLA:'启动原版  ▶'}.get(self.mode,'启动此配置  ▶'))
        if self.mode:
            self.main.pack_forget()
            self.apply_btn.pack_forget()
            self.undo_btn.pack_forget()
            self.reinstall_all_btn.pack_forget()
            self.game_view.pack(fill='both',expand=True)
            self.game_view.render()
        else:
            self.game_view.pack_forget()
            self.main.pack(fill='both',expand=True)
            if not self.apply_btn.winfo_manager():
                self.apply_btn.pack(side='right',before=self.status_label)
                self.undo_btn.pack(side='right',padx=self.px(7),after=self.apply_btn)
                self.reinstall_all_btn.pack(side='right',after=self.undo_btn)
            self.reinstall_all_btn.configure(state='normal' if self.saved['packages'] and not self.busy and not self.dirty() else 'disabled')

    def dirty(self):
        return not self.plan.matches(self.saved)

    def edited(self):
        if self.mode:return False
        return self.selected!=self.saved['roots'] or self.zh.get()!=self.saved['chinese']

    def open_default(self):
        # The selected profile may need a custom catalog that hasn't synced yet.
        names=self.m.names()
        if not names:
            self.m.create('默认')
            names=['默认']
        invalid=(Problem,OSError,ValueError,TypeError,KeyError)
        default=None
        try:
            default=self.m.default()
            self.load(default)
            return
        except invalid as exc:
            reason=str(exc)
        for name in names:
            if name==default:continue
            try:self.load(name)
            except invalid:continue
            break
        else:
            # Keep the catalog and warehouse controls accessible even if every
            # existing profile requires missing mods. Never modify those profiles.
            name='恢复配置'
            i=1
            while self.m.profile(name).exists():
                i+=1
                name=f'恢复配置 {i}'
            self.m.create(name,offline=True)
            self.load(name)
        self.m.use(name)
        self.status.set(f'默认配置无法打开，已切换到「{name}」。{reason}')
        self.m.log(self.status.get())

    def load(self,name):
        rev=self.m.state(name)['current']
        saved=self.m.check_profile(name)
        self.refresh_targets()
        if rev!=self.m.state(name)['current']:raise Problem('配置已经变化，请重新选择。')
        self.active=name
        self.mode=None
        self.name.set(name)
        self.rev=rev
        self.saved=saved
        self.selected=list(self.saved['roots'])
        self.zh.set(self.saved['chinese'])
        self.replan()
        self.save_status()
        self.updates.display()

    def save_status(self):
        if self.mode:
            self.status.set('显示游戏原有存档，不按 Profile 筛选。请勿覆盖依赖缺失模组的存档。')
            return
        if not self.edited() and self.dirty():
            self.status.set('前置规则已更新，点击「应用更改」同步此配置的依赖。')
            return
        try:
            slots=self.m.saves.scan()
            n=sum(s.profile==self.active and not s.status for s in slots)
            other=sum(not s.profile and not s.status for s in slots)
            issues=sum(bool(s.status) for s in slots)
            extra=f'，{issues} 个待检查' if issues else ''
            self.status.set(f'当前配置有 {n} 个存档，{other} 个未分配{extra}。点击「存档管理」查看账号和进度。')
        except Exception as ex:self.status.set('存档读取失败，'+str(ex)[:45])

    def manage_saves(self):
        from save_window import SaveWindow
        try:return SaveWindow(self)
        except Exception as ex:messagebox.showerror('无法打开存档管理',str(ex))

    def switch(self,_):
        new=self.name.get()
        current=self.mode or self.active
        if self.busy or not new or new==current or not self.discard():
            self.name.set(current)
            return
        old_mode=self.mode
        previous=(self.active,self.rev,self.saved,self.selected,self.zh.get(),self.current_key)
        try:
            if new in (DEFAULT,VANILLA):
                game=self.m.game_path()
                if new==DEFAULT:
                    from game_directory import scan
                    self.inventory=scan(game)
                    self.versions_default=self.m.version_choices(self.lib.rows)
                self.mode=new
                self.selected=list(self.saved['roots'])
                self.zh.set(self.saved['chinese'])
                self.render_target()
                self.save_status()
                return
            self.load(new)
            self.m.use(new)
        except Exception as ex:
            if self.active!=previous[0] or self.mode!=old_mode:
                self.mode=old_mode
                self.active,self.rev,self.saved,self.selected,chinese,self.current_key=previous
                self.zh.set(chinese)
                self.replan()
                self.save_status()
                self.updates.display()
            self.name.set(current)
            messagebox.showerror('切换失败',str(ex))

    def discard(self):
        return not self.edited() or messagebox.askyesno('尚未应用','放弃当前未应用的选择吗？')

    def replan(self):
        if self.mode:
            if self.mode==DEFAULT:self.versions_default=self.m.version_choices(self.lib.rows)
            self.render()
            return
        self.plan=self.lib.plan(self.selected,self.zh.get())
        try:
            self.versions=self.m.version_choices(self.lib.rows,self.saved)
            resolved=self.m.install_plan(self.plan,self.saved,choices=self.versions)
            # Keep the submitted plan unpinned so the worker can recheck the repository.
            self.plan=self.lib.plan(self.selected,self.zh.get(),requirements=resolved.overrides)
            for e in self.plan.files:
                k=token(e)
                if k in resolved.overrides:self.versions[k]=resolved.overrides[k]
                else:self.versions.pop(k,None)
        except Problem as exc:
            self.versions=dict(self.saved.get('overrides',{}))
            self.status.set(str(exc))
        self.included={token(e) for e in self.plan.packages}
        # An imported profile may have a child as its only explicit root.
        self.listed=set(self.selected)-self.rules.hidden
        self.listed.update(self.rules.parent[k] for k in self.selected if k in self.rules.parent)
        children=len(self.listed.intersection(self.rules.parent))
        parents=len(self.listed)-children
        manual=[k for k in self.selected if k in self.rules.hidden]
        self.pin_menu.delete(0,'end')
        if manual:
            for k in manual:
                self.pin_menu.add_command(label='取消手动选择  '+self.lib.info[k][0],
                                          command=lambda key=k:self.unpin(key))
            self.pinned.configure(text=f'手动前置 {len(manual)}')
            self.pinned.pack(side='left',padx=self.px(6))
        else:self.pinned.pack_forget()
        deps=len(self.included-self.listed)-len(manual)
        self.stats.set(f'已选择 {parents} 个主模组    ·    {children} 个子模组    ·    自动前置 {deps} 个    ·    配套汉化 {len(self.plan.patches)} 个'+('    ·    待应用' if self.dirty() else ''))
        self.render()

    def unpin(self,key):
        if self.busy or key not in self.rules.hidden or key not in self.selected:return
        self.selected.remove(key)
        self.replan()
        self.status.set('仍有模组依赖该前置，已转为自动安装。' if key in self.included else '点击「应用更改」后移除手动前置。')

    def render(self):
        self.render_target()
        if self.mode:return
        parents,children=self.tree.populate(self.active,self.group.get(),self.term.get(),self.listed,self.current_key)
        self.total.set(f'{parents} 个主模组  ·  {children} 个子模组')
        empty=not self.stock and self.group.get()!='已选择'
        if empty:
            self.right.pack_forget()
            self.empty_title.configure(text=self.stock_message or '仓库暂无模组')
            hint='打开模组仓库，使用「会员同步」、导入资源包或连接已有仓库。'
            if self.stock_message:hint='可在模组仓库中查看设置或刷新清单。'
            if self.listed:hint+='\n当前配置的模组仍可在「已选择」中查看。'
            self.empty_hint.configure(text=hint)
            self.empty.place(relx=.5,rely=.5,anchor='center')
            self.empty.lift()
        else:
            self.empty.place_forget()
            if not self.right.winfo_manager():
                self.right.pack(side='right',fill='y',padx=(self.px(12),0),before=self.left)
        self.guide_btn.configure(state='normal' if self.stock and not self.busy else 'disabled')
        self.show()
        self.apply_btn.configure(state='normal' if self.dirty() and not self.busy else 'disabled')

    def show(self,_=None):
        sel=self.tree.selection()
        k=sel[0] if sel else None
        if k and k not in self.lib.items:k=k.split(':')[1]
        if k!=self.current_key:self.show_deps=False
        self.current_key=k
        self.detail.configure(state='normal')
        self.detail.delete('1.0',tk.END)
        self.title['text']='暂无已选模组' if self.group.get()=='已选择' and not self.term.get() else '未找到模组'
        if k:
            e={**self.lib.items[k],**self.versions.get(k,{})}
            cn,en,desc,use=self.lib.info[k]
            self.title['text']=cn
            def line(s,tag=''):self.detail.insert(tk.END,s+'\n',tag)
            line(e['name']+(' · '+en.split(' · ',1)[1] if ' · ' in en else ''),'sub')
            line(f"{self.rules.category[k]}   ·   ID {e['modId']}   ·   {e['bytes']/1e6:.2f} MB",'sub')
            if k in self.rules.parent:
                line('所属模组  '+self.lib.info[self.rules.parent[k]][0],'heading')
            elif k in self.rules.groups and any(c in self.stock or c in self.listed for c in self.tree.families[k]):
                children=self.tree.families[k]
                active=[self.lib.info[c][0] for c in children if c in self.listed]
                if active:line('已选子模组  '+'、'.join(active),'heading')
                elif self.tree.get_children(k):line('点击名称左侧箭头，展开或收起子模组。','sub')
                else:line('在「全部模组」里展开主模组，查看可选内容。','sub')
            ids=[i for i in e.get('translationFileIds',[]) if token(self.lib.by_file[i]) in self.stock
                 or i in self.saved['translations']]
            if ids:
                applied=len(set(ids).intersection(self.saved['translations']))
                line(f'当前配置已应用 {applied} 个独立汉化包。','sub')
                if any(self.lib.by_file[i]['modId'] in NO_AUTO for i in ids):
                    line('部分汉化需要手动安装，请导出后查看说明。' if translation_source(self.lib,e)!='手动汉化'
                         else '此汉化需要手动安装，请导出后查看说明。','notice')
            line(desc)
            line('如何使用','heading')
            line(use)
            if k in NO_INSTALL:line(NO_INSTALL[k],'notice')
            if e.get('note'):line(e['note'],'notice')
            if e.get('missing'):
                line('缺少前置，请按以下组件 ID 补齐后再安装。','notice')
                line('、'.join(e['missing']),'notice')
            if k not in NO_INSTALL:
                p=self.lib.plan([k],self.zh.get())
                tech=[token(x) for x in p.packages if token(x) in self.rules.hidden]
                line(('▼' if self.show_deps else '▶')+f'  技术依赖（{len(tech)+1}）','deps')
                if self.show_deps:
                    line('SMAPI 已由游戏提供' if self.m.game and (self.m.game/'StardewModdingAPI.exe').is_file() else '游戏目录未找到 SMAPI','sub')
                    for dep in tech:line(self.lib.info[dep][0]+' · '+self.lib.items[dep]['name'],'sub')
                patches=[x for x in p.patches if x['targetFileId']==e.get('fileId') and token(x) in self.stock]
                if patches:line('自动安装可合并 '+str(len(patches))+' 个汉化包。')
                for w in dict.fromkeys(p.warnings):
                    if w!=e.get('note'):line(w,'notice')
            storage=self.m.cache.storage
            if storage.s3:
                line('安装来源','heading')
                line('S3 私有库  ·  '+storage.bucket,'sub')
            else:
                from pathlib import Path
                from repository import blob_key
                line('本地文件','heading')
                paths=[Path(storage.folder)/blob_key(e),Path(storage.folder)/e['key']]
                if self.m.cache.seed:paths.append(self.m.cache.seed/e['key'])
                line(next((str(p) for p in paths if p.is_file()),'尚未入库，可导入资源包或新增模组。'),'sub')
        self.detail.configure(state='disabled')
        clear=sel and sel[0] in self.tree.clear_rows
        if k and k not in NO_INSTALL and sel[0]==k:
            installed=self.saved['packages'].get(k)
            self.version_label.configure(text=('已安装  '+str(installed)) if installed else '默认版本  '+str(e['version']))
            self.version_row.pack(after=self.title,fill='x',pady=(self.px(7),self.px(2)))
        else:self.version_row.pack_forget()
        action=self.tree.item(sel[0],'text') if clear else '从配置移除' if k in self.listed else '加入配置'
        if sel and sel[0].startswith('group:'):action='展开或折叠分组'
        disabled=self.busy or not k or k in NO_INSTALL or bool(self.lib.items[k].get('missing')) or (clear and not self.tree.clear_rows[sel[0]])
        self.toggle_btn.configure(text=action,state='disabled' if disabled else 'normal')
        if k and sel[0]==k and k in self.saved['packages']:
            self.reinstall_btn.pack(side='left',fill='x',expand=True,padx=(0,self.px(5)))
            self.reinstall_btn.configure(state='disabled' if self.busy or self.dirty() else 'normal')
        else:self.reinstall_btn.pack_forget()

    def toggle_deps(self,_=None):
        scroll=self.detail.yview()[0]
        self.show_deps=not self.show_deps
        self.show()
        self.detail.yview_moveto(scroll)
        return 'break'

    def click_choice(self,event):
        tree=self.tree
        if tree.identify_region(event.x,event.y)!='cell':return
        if tree.column(tree.identify_column(event.x),'id')!='state':return
        key=tree.identify_row(event.y)
        if not key or key.startswith('group:'):return 'break'
        tree.focus_set()
        tree.focus(key)
        tree.selection_set(key)
        self.show()
        self.toggle()
        return 'break'

    def space_choice(self,event):
        self.toggle()
        return 'break'

    def toggle(self):
        if self.busy:return
        row=self.tree.focus()
        if row.startswith('group:'):
            self.tree.item(row,open=not self.tree.item(row,'open'))
            return
        k=self.tree.clear_rows.get(row,self.current_key)
        if not k or k in NO_INSTALL:return
        if self.lib.items[k].get('missing'):
            self.status.set('请先补齐前置 '+', '.join(self.lib.items[k]['missing']))
            return
        if k in self.rules.groups and k in self.listed:
            children=[self.lib.info[c][0] for c in self.tree.families[k] if c in self.listed]
            if children:
                text='移除「'+self.lib.info[k][0]+'」会同时移出以下子模组。\\n\\n'+'、'.join(children)
                if not messagebox.askokcancel('确认移除主模组',text,default='cancel',parent=self.root):return
        new=self.rules.change(self.selected,k)
        try:self.lib.plan(new,self.zh.get())
        except Problem as ex:
            messagebox.showinfo('无法组合',str(ex))
            return
        self.selected=new
        self.replan()
        self.status.set('点击“应用更改”生成新版本。' if self.dirty() else '已与当前版本一致。')

    def setbusy(self,value):
        self.busy=value
        for b in self.buttons:b.configure(state='disabled' if value else 'normal')
        self.profiles.configure(state='disabled' if value else 'readonly')
        self.check.configure(state='disabled' if value else 'normal')
        self.pinned.configure(state='disabled' if value else 'normal')
        if value:
            self.progress.pack(side='right',padx=self.px(8))
            self.progress.start()
        else:
            self.progress.stop()
            self.progress.pack_forget()
            self.render()

    def work(self,fn,after,on_error=None):
        if self.busy:return
        self.setbusy(True)
        self.status.set('正在准备独立配置…')
        def job():
            try:
                fn()
                self.events.put(('done',after))
            except Exception as ex:
                self.events.put(('error',(on_error,str(ex) or type(ex).__name__)))
        threading.Thread(target=job,daemon=False).start()

    def poll(self):
        try:
            if self.pending_catalog is not None and not self.busy and not self.profile_dialog:
                from repository import commit_catalog
                from manager import locked
                storage,rows=self.pending_catalog
                self.pending_catalog=None
                if storage==self.m.cache.storage and rows is None:
                    self.refresh_stock()
                    self.replan()
                if storage==self.m.cache.storage and rows is not None:
                    try:
                        with locked(self.m.home):commit_catalog(self.m,rows,False,replace=True)
                        self.refresh_library()
                        self.status.set('已同步 S3 新增模组清单。')
                    except Exception:self.status.set('未合并远端清单。请在仓库中刷新并查看提示。')
            while True:
                event,value=self.events.get_nowait()
                if event=='log':self.status.set(value[:55])
                elif event=='shared-catalog':self.pending_catalog=value
                elif event=='member-progress':
                    ticket,info=value
                    if getattr(self.profile_dialog,'sync_ticket',None) is ticket:
                        self.profile_dialog.progress(*info)
                elif event=='stock':
                    ticket,storage,stock,message=value
                    if ticket is self.stock_ticket and storage==self.m.cache.storage:
                        self.set_stock(stock,message)
                        self.render()
                        if hasattr(self.profile_dialog,'estimate'):self.profile_dialog.estimate()
                elif event=='app-installing':
                    if hasattr(self.profile_dialog,'begin_install'):
                        self.profile_dialog.begin_install()
                        value.set()
                elif event=='app-release':
                    ticket,tag,error=value
                    if ticket is self.app_ticket and ticket is not None:
                        self.app_ticket=None
                        if tag:self.show_app_update(tag)
                    if ticket is not None and getattr(self.profile_dialog,'release_ticket',None) is ticket:
                        self.profile_dialog.release_result(tag,error)
                elif event.startswith('update-'):self.updates.receive(event,value)
                elif event=='done':
                    self.setbusy(False)
                    try:value()
                    except Exception as ex:messagebox.showerror('刷新失败',str(ex))
                elif event=='error':
                    self.setbusy(False)
                    self.status.set('操作失败，请检查提示。')
                    handler,text=value
                    if handler:handler(text)
                    else:messagebox.showerror('操作失败',text)
        except queue.Empty:pass
        self.poll_job=self.root.after(100,self.poll)

    def presets(self):
        from preset_window import PresetWindow
        return PresetWindow(self)

    def hide_app_update(self):
        self.app_dismissed=True
        self.app_banner.pack_forget()

    def show_app_update(self,tag):
        self.app_tag=tag
        if not tag or self.app_dismissed:
            self.app_banner.pack_forget()
            return
        self.app_notice.configure(text=f'FarmMods {tag} 可用　校验后自动安装并重启管理器')
        self.app_banner.pack(fill='x',before=self.launch_row,pady=(0,self.px(9)))

    def install_app(self):
        from settings_window import InstallProgress
        if self.busy or self.profile_dialog or not self.app_tag:return
        if self.edited():
            messagebox.showinfo('还有未应用的选择','请先应用或撤销当前 Profile 的更改，再更新管理器。')
            return
        InstallProgress(self,self.app_tag)

    def settings_dialog(self):
        from settings_window import SettingsWindow
        if self.busy or self.profile_dialog:return
        return SettingsWindow(self)

    def repo_label(self):
        label=self.m.cache.storage.label
        return label+' · '+str(len(self.stock)) if self.stock else label

    def set_stock(self,stock,message=''):
        self.stock=stock
        self.stock_message=message
        self.repo_btn.configure(text=self.repo_label())

    def refresh_stock(self):
        # Never list S3 on Tk's thread or apply a previous warehouse's result.
        from copy import copy
        cache=copy(self.m.cache)
        ticket=self.stock_ticket=object()
        rows=self.lib.rows
        if cache.storage!=self.stock_storage:
            self.stock_storage=cache.storage
            self.set_stock(set())
        if not cache.storage.s3:
            try:self.set_stock(available_packages(cache,rows))
            except (OSError,Problem):self.set_stock(set(),'无法读取本地仓库')
            return
        self.set_stock(self.stock,'正在读取 S3 仓库…')
        events=self.events
        def scan():
            try:stock,message=available_packages(cache,rows),''
            except Exception:stock,message=set(),'无法读取 S3 仓库'
            events.put(('stock',(ticket,cache.storage,stock,message)))
        threading.Thread(target=scan,name='FarmMods inventory',daemon=True).start()

    def read_shared_mods(self):
        from manager import Cache
        from repository import read_remote
        from versions import load_history
        events=self.events
        home=self.m.home
        known={token(e):e['sha256'] for e in self.lib.rows if e.get('custom') and not e.get('unavailable')}
        def load_catalog():
            try:
                cache=Cache(home)
                if not cache.storage.s3:return
                try:previous=load_history(cache)
                except Problem:previous=None
                try:
                    if load_history(cache,refresh=True)!=previous:
                        events.put(('shared-catalog',(cache.storage,None)))
                except Problem:events.put(('log','未能刷新 S3 版本清单，继续使用本机记录。'))
                rows,_=read_remote(cache)
                if known!={token(e):e['sha256'] for e in rows}:
                    events.put(('shared-catalog',(cache.storage,rows)))
            except Exception:
                events.put(('log','未能读取 S3 新增清单，继续使用本机记录。'))
        threading.Thread(target=load_catalog,name='FarmMods catalog',daemon=True).start()

    def refresh_library(self):
        self.lib=self.m.lib
        self.rules=self.lib.relations
        self.tree.lib=self.lib
        self.tree.rules=self.rules
        self.tree.owners=[k for k in self.lib.guide_order if k not in self.rules.hidden and k not in self.rules.parent]
        self.refresh_stock()
        if self.updates.running:self.updates.stop()
        self.updates.discard()
        self.updates.display()
        self.replan()

    def warehouse(self):
        if self.busy or self.profile_dialog:return
        from repository_window import Warehouse
        return Warehouse(self)

    def add_mod(self):
        if self.busy or self.profile_dialog:return
        from repository_window import AddMod
        return AddMod(self)

    def update_dialog(self):
        from update_window import UpdateWindow
        if self.busy or self.profile_dialog:return
        return UpdateWindow(self)

    def history_dialog(self):
        from version_window import VersionWindow
        if self.busy or self.profile_dialog or not self.current_key:return
        self.tree.focus(self.current_key)
        return VersionWindow(self,self.current_key)

    def create(self,clone=False):
        if not self.discard():return
        return ProfileDialog(self,clone)

    def apply(self):
        if self.mode:return
        name,plan,rev=self.active,self.plan,self.rev
        before=set(self.saved['packages'])
        dropped=[self.lib.info[k][0] for k in before-self.included]
        try:warnings=self.m.saves.warnings(name,self.included)
        except Exception as ex:
            messagebox.showerror('存档检查失败',str(ex))
            return
        if dropped or warnings:
            msg='切换前会自动备份已关联的存档。'
            if dropped:msg+='\n\n将移出 '+'、'.join(sorted(dropped))
            if warnings:msg+='\n\n'+'\n'.join(warnings)
            if not messagebox.askokcancel('确认配置更改',msg):return
        def finish():
            self.load(name)
            self.status.set(f'已应用到 {name} · {self.m.last_install}。')
            if self.saved['warnings']:
                messagebox.showinfo('已应用，注意汉化与兼容性','\n'.join(dict.fromkeys(self.saved['warnings']))[:1200])
        self.work(lambda:self.m.apply(name,plan,expected=rev),finish)

    def reinstall(self,all_mods=False):
        if self.mode or self.busy or self.profile_dialog or self.dirty():return
        name,rev,storage=self.active,self.rev,self.m.cache.storage
        key=self.current_key
        if not self.saved['packages'] or (not all_mods and key not in self.saved['packages']):return
        targets=None if all_mods else [key]
        title='全部重装' if all_mods else '重新安装'
        subject=f'全部 {len(self.saved["packages"])} 个模组（含前置）' if all_mods else f'「{self.lib.info[key][0]}」'
        message=(f'从{storage.label}重新安装「{name}」中的{subject}？\n\n'
                 '使用仓库默认版本，替换所选范围内手动指定的版本。'
                 '已启用的配套汉化也会重新获取。\n\n'
                 '保留模组设置和存档关联。完成后可回滚到本次操作前的版本。')
        if not messagebox.askokcancel(title,message,parent=self.root):return
        def finish():
            self.load(name)
            self.status.set(f'已重新安装{subject} · {self.m.last_install}。')
        self.work(lambda:self.m.reinstall(name,targets,expected=rev,storage=storage),finish)
        self.status.set(f'正在从{storage.label}重新安装{subject}…')

    def rollback(self):
        from manager import read
        name,rev=self.active,self.rev
        try:
            prev=self.m.state(name)['previous']
            if not prev:raise Problem('没有可切换的上一个版本。')
            metadata=self.m.release(name,prev)/'profile.json'
            if not metadata.is_file():raise Problem('缺少上一版的 profile.json，无法确定要恢复的版本。')
            packages=read(metadata)['packages']
            warnings=self.m.saves.warnings(name,packages)
            msg=f'回滚到上一版？将复用本地文件，从{self.m.cache.storage.label}补齐差异。未应用的选择将丢失，模组设置将恢复为原包默认值。'
            msg+='\n\n成功后只保留当前版本的清单。关联存档会先备份，存档进度保持不变。'
            if warnings:msg+='\n\n'+'\n'.join(warnings)
            if not messagebox.askyesno('回滚配置',msg):return
            def finish():
                self.load(name)
                self.status.set(f'已回滚 · {self.m.last_install}。请核对模组设置。')
            self.work(lambda:self.m.rollback(name,expected=rev),finish)
        except Exception as ex:messagebox.showerror('无法回滚',str(ex))

    def launch(self):
        if self.mode:
            from game_directory import launch
            try:
                launch(self.m,vanilla=self.mode==VANILLA)
                self.status.set('已启动 '+self.mode+'。请勿覆盖依赖缺失模组的存档。')
            except Exception as ex:messagebox.showerror('启动失败',str(ex))
            return
        if self.dirty():
            messagebox.showinfo('请先应用更改','先应用更改或撤销选择，再启动当前配置。' if self.edited()
                                else '前置规则已更新，请点击「应用更改」同步依赖后再启动。')
            return
        try:
            if self.rev!=self.m.state(self.active)['current']:raise Problem('配置已由其他窗口更新，请先刷新。')
            slots=self.m.saves.scan()
            if not any(s.profile==self.active for s in slots) and any(not s.profile for s in slots):
                if not messagebox.askyesno('此配置暂无存档','未分配的存档不会出现在读档菜单。\n\n选「是」启动游戏创建新农场，选「否」打开存档管理分配旧档。'):
                    self.manage_saves()
                    return
            warnings=self.m.saves.warnings(self.active,self.saved['packages'])
            if warnings:
                if not messagebox.askyesno('存档兼容性提醒','\n'.join(warnings)+'\n\n继续保存可能丢失内容。仍要启动吗？',default='no'):return
                self.m.launch(self.active,allow_missing=True)
            else:self.m.launch(self.active)
            self.status.set('已启动 '+self.active)
        except IncompleteInstall as ex:
            if messagebox.askyesno('需要修复模组',str(ex)+'\n\n现在校验当前配置并补齐缺失或损坏的文件吗？修复后请重新启动游戏。'):
                self.apply()
        except Exception as ex:messagebox.showerror('启动失败',str(ex))

    def open_dir(self):
        if self.mode:
            path=self.m.game/'Mods' if self.mode==DEFAULT else self.m.game
            if not path.is_dir():path=self.m.game
            if not path.is_dir():
                messagebox.showerror('未找到游戏目录',str(path))
                return
            os.startfile(path)
            return
        os.startfile(self.m.release(self.active)/'Mods')

    def export(self):
        if not self.current_key:return
        e=self.lib.items[self.current_key]
        files=[e]+[self.lib.by_file[fid] for fid in e.get('translationFileIds',[])]
        files=[{**f,**self.versions.get(token(f),{})} for f in files]
        def finish():
            self.status.set('已导出原包与关联汉化，未更改配置。')
            os.startfile(self.m.home/'exports')
        self.work(lambda:self.m.export(files),finish)

    def original(self):
        if self.current_key:webbrowser.open(self.lib.items[self.current_key]['url'])

    def guide(self):
        from manager import BASE
        path=BASE/'index.html'
        if not path.is_file():path=SEED/'index.html'
        if path.is_file():webbrowser.open(path.resolve().as_uri())
        else:messagebox.showinfo('本地清单','请从 S3 下载 stardewvalley/index.html 放到工具目录。')

    def close(self):
        if self.profile_dialog:
            self.profile_dialog.close()
        elif self.busy:
            messagebox.showinfo('正在安装','请等待本次操作结束再关闭。')
        elif self.discard():self.root.destroy()

def main():
    import sys
    root=create_root()
    try:
        ui=Window(root)
        if len(sys.argv)==2 and sys.argv[1].lower().endswith('.fmpack'):
            root.after(180,lambda:ui.warehouse().preview(sys.argv[1]))
        root.mainloop()
    except Exception as ex:
        messagebox.showerror('无法打开农场模组管理器',str(ex))
        root.destroy()

def self_test():
    import tempfile
    import minio
    from manager import seven_status
    if os.name=='nt':assert 'RAR5' in seven_status()
    with tempfile.TemporaryDirectory() as tmp:
        root=create_root()
        root.withdraw()
        try:
            ui=Window(root,Manager(home=tmp,seed=None,saves_root=os.path.join(tmp,'Saves')))
            assert not ui.stock and not ui.tree.get_children() and not ui.current_key
            assert ui.repo_label()=='本地仓库' and ui.empty.winfo_manager()=='place'
            warehouse=ui.warehouse()
            assert warehouse.export_btn.instate(['disabled'])
            if os.name=='nt':
                import s3_credentials
                warehouse.mode.current(1)
                warehouse.changed()
                warehouse.endpoint.set('https://s3.example.test')
                warehouse.bucket.set('test-bucket')
                warehouse.access.set('test-id')
                warehouse.secret.set('example-only')
                assert warehouse.secret_input.cget('show')
                assert s3_credentials.credentials(warehouse.key_settings())==('test-id','example-only')
            warehouse.close()
            ui.warehouse().member_btn.invoke()
            sync=ui.profile_dialog
            assert sync.key_entry.cget('show') and len(sync.rows)==183
            if sync.has_rules:
                assert sync.complete.get()
                sync.complete_btn.invoke()
                assert len(sync.rows)==168 and not sync.complete.get()
                sync.complete_btn.invoke()
                assert len(sync.rows)==183
            if sync.bundled:
                sync.scope.current(sync.keys.index('translations'))
                sync.preview()
                assert len(sync.rows)==15 and sync.key_entry.instate(['disabled'])
            sync.close()
            ui.add_mod().close()
            updates=ui.update_dialog()
            assert updates.apply_btn.instate(['disabled'])
            updates.close()
            settings=ui.settings_dialog()
            assert settings.folder.get()==str(ui.m.folder) and settings.submit_btn.instate(['disabled'])
            settings.close()
            create=ui.create()
            create.name.set('默认')
            assert create.error.get() and create.submit_btn.instate(['disabled'])
            create.name.set('新农场')
            assert not create.error.get() and create.submit_btn.instate(['!disabled'])
            create.close()
            # Exercise browsing without shipping third-party archives in the executable.
            ui.set_stock({token(e) for e in ui.lib.rows})
            ui.render()
            presets=ui.presets()
            root.update()
            assert presets.plan.roots and presets.current.key=='light'
            presets.tree.selection_set('frontier')
            root.update()
            assert {'3753','5787','f135999'}<=set(presets.plan.roots)
            presets.tree.selection_set('triple')
            root.update()
            assert {'3753','5787','7286'}<=set(presets.plan.roots)
            assert not ui.rules.risky.intersection(presets.plan.roots)
            presets.close()
            assert ui.m.names()==['默认']
            slot='Demo_123'
            folder=ui.m.saves.root/slot
            folder.mkdir(parents=True)
            (folder/slot).write_text('<SaveGame><uniqueIDForThisGame>123</uniqueIDForThisGame></SaveGame>')
            (folder/'SaveGameInfo').write_text('<Farmer/>')
            ui.m.saves.assign(slot,'默认')
            ui.m.create('测试')
            clone=ui.m.saves.clone(slot,'测试')
            assert ui.m.saves.get(clone).profile=='测试'
            assert ui.m.saves.backup(slot).is_file()
            assert (ui.m.release('默认')/'Mods/FarmMods.SaveLink/FarmMods.SaveLink.dll').is_file()
            dialog=ui.manage_saves()
            assert len(dialog.tree.get_children())==2
            from steam_saves import AUTOCLOUD
            ui.m.saves.steam=ui.m.home/'mock-steam'
            (ui.m.saves.root/'steam_autocloud.vdf').write_text('"accountid" "10001"')
            cache=ui.m.saves.steam/'userdata'/'10002'/AUTOCLOUD/slot/slot
            cache.mkdir(parents=True)
            (cache/slot).write_bytes((folder/slot).read_bytes())
            dialog.refresh()
            assert dialog.tree.set(slot,'status')=='旧关联待确认'
            assert len(dialog.tree.get_children())==3
            dialog.filter.current(dialog.scopes.index('10002'))
            dialog.show_rows()
            assert len(dialog.tree.get_children())==1
            assert all(b.instate(['disabled']) for b in dialog.actions.values())
            dialog.close()
            root.update()
            assert ui.dpi==window_dpi(root)
            assert int(ttk.Style(root).lookup('Treeview','rowheight'))==ui.px(38)
            assert len(ui.tree.get_children())==len(ui.tree.owners)
            assert not ui.tree.exists('5098')
            ui.term.set('爷爷的农场')
            root.update()
            assert ui.current_key=='f136000' and ui.tree.item('3753','open')
            ui.toggle()
            assert set(ui.selected)=={'3753','f136000'}
            ui.load('默认')
            assert ui.tree['columns'][-1]=='state'
            assert not ui.tree.exists('1915')
            ui.term.set('2736')
            root.update()
            assert ui.current_key=='2736'
            ui.toggle()
            assert len(ui.plan.patches)==2
            ui.term.set('')
            ui.tabs['已选择'].invoke()
            assert ui.tree.get_children()==('2736',) and '3213' in ui.included
        finally:
            root.destroy()

if __name__=='__main__':
    import sys
    if sys.argv[1:]==['--self-test']:self_test()
    else:main()

