"""FarmMods application settings. Editing the form never changes the system."""
import os
from pathlib import Path
import threading
import tkinter as tk
from tkinter import filedialog, ttk
import webbrowser

import app_updates
from app_version import VERSION
import startup
from profile_dialog import Modal, dialog_styles, WHITE, INK, GREEN, MUTED, RED


class InstallProgress(Modal):
    def __init__(self,ui,tag):
        super().__init__(ui,'正在更新 FarmMods',f'v{VERSION}  →  {tag}　完成后将自动重启管理器。',444)
        self.cancel=threading.Event()
        self.installing=False
        self.saving=True
        px=ui.px
        style=dialog_styles(ui)
        tk.Label(self.panel,textvariable=ui.status,bg=WHITE,fg=INK,font=ui.font(15),
                 wraplength=px(440),justify='left').pack(anchor='w',pady=px(20))
        self.cancel_btn=ttk.Button(self.panel,text='取消下载',style=style+'Cancel.TButton',command=self.close)
        self.cancel_btn.pack(side='right')
        self.present(self.cancel_btn)
        events,cancel=ui.events,self.cancel
        if ui.updates.running:ui.updates.stop()
        def before_install():
            ready=threading.Event()
            events.put(('app-installing',ready))
            if not ready.wait(15):
                raise app_updates.Problem('管理器未响应，本次更新已停止。')
        def run():
            try:
                app_updates.install(tag,lambda text:events.put(('log',text)),cancel.is_set,before_install)
            except app_updates.Problem:raise
            except PermissionError:
                raise app_updates.Problem('程序目录不可写或文件被占用。请关闭其他 FarmMods 和 sdv 后重试。') from None
            except Exception as exc:
                raise app_updates.Problem(f'下载或启动更新失败（{type(exc).__name__}）。请重试或查看发布说明。') from None
        def failed(text):
            self.win.destroy()
            ui.status.set(text[:55])
            if not cancel.is_set():
                from tkinter import messagebox
                messagebox.showerror('管理器更新未完成',text,parent=ui.root)
        ui.work(run,lambda:ui.root.after_idle(ui.root.destroy),failed)
        ui.status.set('正在核对 GitHub 正式版…')

    def begin_install(self):
        if self.cancel.is_set():return
        self.installing=True
        self.dismiss.configure(state='disabled')
        self.cancel_btn.configure(text='正在安装…',state='disabled')

    def close(self):
        if self.installing:return 'break'
        self.cancel.set()
        self.cancel_btn.configure(text='正在取消…',state='disabled')
        return 'break'

    def enter(self,event):
        return self.close()


def switch_image(ui,on):
    """A DPI-scaled track and thumb for a keyboard-accessible Checkbutton."""
    w,h=ui.px(44),ui.px(24)
    r=h/2
    thumb=w-r if on else r
    fill=GREEN if on else '#93a49b'
    rows=[]
    for y in range(h):
        row=[]
        for x in range(w):
            dx=x+.5
            dy=y+.5-r
            distance=max(0,r-dx,dx-(w-r))**2+dy**2
            knob=(dx-thumb)**2+dy**2
            row.append(WHITE if distance>r*r or knob<=(r-ui.px(3))**2 else fill)
        rows.append('{'+' '.join(row)+'}')
    image=tk.PhotoImage(master=ui.root,width=w,height=h)
    image.put(' '.join(rows))
    return image


class SettingsWindow(Modal):
    def __init__(self,ui):
        width=516
        super().__init__(ui,'管理器设置','这里的设置对所有 Profile 生效。',width)
        px=ui.px
        style=dialog_styles(ui)
        self.folder=tk.StringVar(master=self.win,value=str(ui.m.folder))
        self.default=ui.m.home/'profiles'
        self.startup_error=''
        try:self.initial=startup.get_enabled()
        except startup.StartupError as exc:
            self.initial=None
            self.startup_error=str(exc)
        self.autostart=tk.BooleanVar(master=self.win,value=bool(self.initial))

        def label(parent,text,strong=False):
            return tk.Label(parent,text=text,fg=INK if strong else MUTED,bg=WHITE,anchor='w',
                            font=ui.font(16,'bold') if strong else ui.font(14),
                            bd=0,padx=0,pady=0,justify='left',wraplength=px(width))
        def action(parent,text,cmd):
            return ttk.Button(parent,text=text,style=style+'Cancel.TButton',command=cmd,cursor='hand2')
        def link(parent,text,cmd):
            return tk.Button(parent,text=text,command=cmd,bg=WHITE,fg=GREEN,activebackground=WHITE,
                             activeforeground=INK,bd=0,padx=0,pady=0,relief='flat',font=ui.font(14),cursor='hand2')

        title=tk.Frame(self.panel,bg=WHITE)
        title.pack(fill='x',pady=(px(24),px(9)))
        label(title,'Profile 存放位置',True).pack(side='left')
        self.open_btn=link(title,'打开当前目录 ↗',self.open_folder)
        self.open_btn.pack(side='right')
        row=tk.Frame(self.panel,bg=WHITE,width=px(width),height=px(44))
        row.pack_propagate(False)
        row.pack(fill='x')
        self.browse_btn=action(row,'更改…',self.browse)
        self.browse_btn.pack(side='right',fill='y',padx=(px(10),0))
        field=ttk.Frame(row,style=style+'Field.TFrame')
        field.pack(fill='both',expand=True)
        self.entry=tk.Entry(field,textvariable=self.folder,state='readonly',readonlybackground=WHITE,
                            fg=INK,font=ui.font(15),bd=0,highlightthickness=0,relief='flat',
                            selectbackground='#cde7d5',selectforeground=INK)
        self.entry.pack(fill='both',expand=True,padx=px(12),pady=px(6))
        self.entry.bind('<FocusIn>',lambda _:field.state(['focus']))
        self.entry.bind('<FocusOut>',lambda _:field.state(['!focus']))
        label(self.panel,'更改位置会复制所有配置和历史清单，保留原目录。\n游戏存档、备份和模组仓库仍在原处。').pack(fill='x',pady=(px(9),0))
        tk.Frame(self.panel,bg='#e0e8e1',height=max(1,px(1))).pack(fill='x',pady=px(20))

        boot=tk.Frame(self.panel,bg=WHITE)
        boot.pack(fill='x')
        self.images=[switch_image(ui,on) for on in (False,True)]
        self.switch=tk.Checkbutton(boot,indicatoron=False,image=self.images[0],selectimage=self.images[1],
                        variable=self.autostart,command=self.changed,bd=0,padx=0,pady=0,
                        highlightthickness=px(1),highlightbackground=WHITE,highlightcolor=GREEN,relief='flat',
                        bg=WHITE,activebackground=WHITE,selectcolor=WHITE,cursor='hand2',takefocus=True)
        self.switch.pack(side='right')
        self.state_label=label(boot,'')
        self.state_label.pack(side='right',padx=px(10))
        label(boot,'开机自启动',True).pack(anchor='w')
        label(boot,'登录 Windows 后自动打开管理器，不会启动游戏。').pack(anchor='w',pady=(px(4),0))
        if self.initial is None:self.switch.configure(state='disabled',cursor='arrow')
        links=tk.Frame(self.panel,bg=WHITE)
        links.pack(fill='x',pady=(px(13),0))
        self.warehouse_btn=link(links,'模组仓库与资源包  ›',self.warehouse)
        self.warehouse_btn.pack(side='left')
        self.nexus_btn=link(links,'Nexus 账号与 API Key  ›',self.nexus)
        self.nexus_btn.pack(side='right')
        tk.Frame(self.panel,bg='#e0e8e1',height=max(1,px(1))).pack(fill='x',pady=px(15))
        release=tk.Frame(self.panel,bg=WHITE)
        release.pack(fill='x')
        self.release_ticket=self.release_tag=None
        label(release,'FarmMods v'+VERSION,True).pack(side='left')
        self.release_btn=link(release,'检查管理器更新',self.check_release)
        self.release_btn.pack(side='right')
        self.release_note=label(release,'')
        self.release_note.configure(wraplength=px(220))
        self.release_note.pack(side='left',padx=px(12))
        self.feedback=label(self.panel,'')
        self.feedback.configure(fg=RED)
        self.actions=tk.Frame(self.panel,bg=WHITE)
        self.actions.pack(fill='x',pady=(px(25),0))
        self.submit_btn=ttk.Button(self.actions,style=style+'Confirm.TButton',command=self.submit,cursor='hand2')
        self.submit_btn.pack(side='right')
        self.cancel_btn=action(self.actions,'取消',self.close)
        self.cancel_btn.pack(side='right',padx=(0,px(10)))
        self.reset_btn=link(self.actions,'恢复默认位置',lambda:self.choose(self.default))
        self.changed()
        if ui.app_tag:self.release_result(ui.app_tag,'')
        elif ui.app_ticket is not None:self.check_release()
        self.present(self.browse_btn)

    def check_release(self):
        if self.saving or self.release_ticket is not None:return
        if self.release_tag:
            if app_updates.supported():
                if not self.submit_btn.instate(['disabled']):
                    self.message('请先保存设置或取消修改，再更新管理器。')
                    return
                self.close()
                self.ui.install_app()
                return
            # Never follow a URL from the release payload.
            try:opened=webbrowser.open(f'{app_updates.RELEASES}/tag/{self.release_tag}')
            except (OSError,webbrowser.Error):opened=False
            if not opened:self.release_note.configure(text='无法打开浏览器',fg=RED)
            return
        self.release_ticket=self.ui.app_ticket or object()
        self.release_btn.configure(state='disabled',text='检查中…')
        self.release_note.configure(text='正在查询 GitHub',fg=MUTED)
        if self.ui.app_ticket is None:app_updates.start_check(self.ui.events,self.release_ticket)

    def release_result(self,tag,error):
        self.release_ticket=None
        self.release_tag=tag
        text=error or ('发现新版 '+tag if tag else '已是最新版本')
        self.release_note.configure(text=text,fg=RED if error else GREEN)
        automatic=tag and app_updates.supported()
        if automatic:self.ui.show_app_update(tag)
        action='立即更新' if automatic else '查看新版 ↗'
        self.release_btn.configure(text=action if tag else '检查管理器更新',
                                   state='disabled' if self.saving else 'normal')

    def warehouse(self):
        if not self.submit_btn.instate(['disabled']):
            self.message('请先保存设置，或取消后从主界面进入模组仓库。')
            return
        if not self.saving:
            self.close()
            self.ui.warehouse()

    def nexus(self):
        if self.saving:return
        if not self.submit_btn.instate(['disabled']):
            self.message('请先保存当前修改，再打开 Nexus 账号设置。')
            return
        from nexus_window import NexusAccount
        self.close()
        return NexusAccount(self.ui)

    def open_folder(self):
        try:os.startfile(self.ui.m.folder)
        except OSError as exc:self.message(str(exc))

    def browse(self):
        current=Path(self.folder.get())
        path=filedialog.askdirectory(parent=self.ui.root,title='选择存放所有 Profile 的空文件夹',
                initialdir=str(current.parent),mustexist=True)
        if path:self.choose(Path(path))

    def choose(self,path):
        self.folder.set(str(path))
        self.entry.xview_moveto(1)
        self.changed()

    def message(self,text,error=True):
        self.feedback.configure(textvariable='')
        if text:
            self.feedback.configure(text=text[:320],fg=RED if error else GREEN)
            self.feedback.pack(fill='x',before=self.actions,pady=(self.ui.px(12),0))
        else:self.feedback.pack_forget()

    def changed(self):
        on=self.autostart.get()
        self.state_label.configure(text=('已开启' if on else '已关闭') if self.initial is not None else '不可用',
                                   fg=GREEN if on else MUTED)
        path=Path(self.folder.get())
        if path!=self.default:self.reset_btn.pack(side='left')
        else:self.reset_btn.pack_forget()
        move=path!=self.ui.m.folder
        changed=move or (self.initial is not None and on!=self.initial)
        self.submit_btn.configure(text='复制并保存' if move else '保存设置',state='normal' if changed else 'disabled')
        self.message(self.startup_error)

    def enter(self,event):
        if event.widget in (self.switch,self.browse_btn,self.cancel_btn,self.reset_btn,self.open_btn,
                            self.dismiss,self.warehouse_btn,self.nexus_btn,self.release_btn):
            event.widget.invoke()
        else:self.submit_btn.invoke()
        return 'break'

    def working(self,busy):
        self.saving=busy
        self.release_btn.configure(state='disabled' if busy or self.release_ticket is not None else 'normal')
        for control in (self.dismiss,self.open_btn,self.browse_btn,self.reset_btn,self.cancel_btn,self.switch,
                        self.warehouse_btn,self.nexus_btn):
            control.configure(state='disabled' if busy or (control==self.switch and self.initial is None) else 'normal')
        if busy:self.submit_btn.configure(state='disabled',text='保存中…')
        else:self.changed()

    def submit(self):
        if self.saving or self.ui.busy or self.submit_btn.instate(['disabled']):return
        ui=self.ui
        target=Path(self.folder.get())
        move=target!=ui.m.folder
        enabled=self.autostart.get()
        update_startup=self.initial is not None and enabled!=self.initial
        self.working(True)
        self.message('正在复制和校验，请稍候…' if move else '正在保存设置…',False)
        def save():
            if move:ui.m.set_profile_folder(target)
            if update_startup:startup.set_enabled(enabled)
        def finish():
            self.win.destroy()
            ui.status.set('已切换 Profile 位置，原目录已保留。' if move else '已保存自启动设置。')
        def failed(text):
            self.working(False)
            if move and target==ui.m.folder:text='Profile 位置已切换，自启动设置未完成。\n'+text
            self.message(text)
        ui.work(save,finish,failed)
        ui.status.set('正在检查目标位置和游戏状态…' if move else '正在保存设置…')
        self.feedback.configure(textvariable=ui.status)
