"""FarmMods profile name dialog. The editor uses a native Entry for Chinese IME input."""
import os
import tkinter as tk
from tkinter import ttk

from manager import Problem, safe_name

WHITE='#ffffff'
INK='#173e33'
GREEN='#216747'
MUTED='#607269'
RED='#ae3b2c'


def sprout(master,scale):
    # Small original pixel-art planter, also used in place of Tk's feather.
    palette={'d':'#264f3a','s':'#428555','l':'#86bc51','h':'#c7db69',
             'b':'#754733','o':'#c4733d','a':'#efa64c','y':'#ffdb83','g':'#e8af41'}
    rows=(
        '                ',
        '           dddd ',
        '   g     ddhhld ',
        '  ggg   dhhllsd ',
        '   g    dlsdsd  ',
        ' dddd   dsddd   ',
        ' dhlld dd    g  ',
        '  dslsdd    ggg ',
        '   dddd d    g  ',
        '       dd       ',
        '   bbbbbbbbbb   ',
        '   byyaaaaaob   ',
        '   bbbbbbbbbb   ',
        '    byaaooob    ',
        '    baaoooob    ',
        '     bbbbbb     ',
    )
    im=tk.PhotoImage(master=master,width=16,height=16)
    for y,row in enumerate(rows):
        for x,c in enumerate(row):
            if c!=' ':im.put(palette[c],(x,y))
    return im.zoom(scale)


def dialog_styles(ui):
    """Scale the rounded field and button edges once per monitor scale."""
    style=ttk.Style(ui.root)
    px=ui.px
    dpi=ui.dpi
    prefix=f'Profile{dpi}'
    if not hasattr(ui,'dialog_images'):ui.dialog_images={}
    if dpi in ui.dialog_images:return prefix
    images=ui.dialog_images[dpi]=[]
    radius=px(7)
    def tile(fill,border=None,thickness=1):
        # The central tile is repeated by Tk. A one-pixel tile stalls high-DPI redraws.
        size=2*radius+px(28)
        im=tk.PhotoImage(master=ui.root,width=size,height=size)
        pixels=[]
        for y in range(size):
            row=[]
            for x in range(size):
                dx=max(0,radius-min(x,size-1-x))
                dy=max(0,radius-min(y,size-1-y))
                distance=(dx*dx+dy*dy)**.5
                color=border if border and distance>radius+.35-px(thickness) else fill
                row.append(WHITE if distance>radius+.35 else color)
            pixels.append('{'+ ' '.join(row)+'}')
        im.put(' '.join(pixels))
        images.append(im)
        return im

    def surface(key,kind,base,*states):
        element=prefix+key+'.surface'
        style.element_create(element,'image',base,*states,border=radius,sticky='nsew')
        name=prefix+key+'.'+kind
        if kind=='TFrame':
            style.layout(name,[(element,{'sticky':'nswe'})])
            style.configure(name,background=WHITE)
            return
        label=[('Button.label',{'sticky':'nswe'})]
        padding=[('Button.padding',{'sticky':'nswe','children':label})]
        style.layout(name,[(element,{'sticky':'nswe','children':padding})])
        style.configure(name,font=ui.font(15,'bold' if key=='Confirm' else 'normal'),
                        foreground=WHITE if key=='Confirm' else INK,background=WHITE,
                        anchor='center',padding=(px(11),px(4)),width=-8 if key=='Confirm' else -5)
        if key=='Confirm':
            style.map(name,foreground=[('disabled','#4c665a'),('!disabled',WHITE)])

    surface('Field','TFrame',tile(WHITE,'#bbc9c0'),('invalid',tile(WHITE,RED,2)),
            ('focus',tile(WHITE,'#2a805a',2)))
    surface('Confirm','TButton',tile(GREEN),('disabled',tile('#d9e7de')),
            ('pressed',tile('#103d30')),('active',tile('#185137')),('focus',tile(GREEN,'#103d30',2)))
    surface('Cancel','TButton',tile(WHITE,'#c7d2cb'),('active',tile('#edf4ee','#a9bdb1')),
            ('focus',tile(WHITE,GREEN,2)))
    return prefix


def _dim_background(shade):
    """Use a translucent child control. An opaque pale background is the fallback."""
    if os.name!='nt':return
    import ctypes as c
    user=c.windll.user32
    hwnd=c.c_void_p(shade.winfo_id())
    style=user.GetWindowLongW(hwnd,-20)  # GWL_EXSTYLE
    user.SetWindowLongW(hwnd,-20,style|0x80000)  # WS_EX_LAYERED
    if user.SetLayeredWindowAttributes(hwnd,0,82,2):  # LWA_ALPHA
        shade.configure(bg='#10271d')
    else:user.SetWindowLongW(hwnd,-20,style)


class Modal:
    """In-window panel. Opening or closing it never activates another native window."""
    def __init__(self,ui,title,hint,width):
        self.ui=ui
        self.saving=False
        root=ui.root
        px=ui.px
        self.previous_focus=root.focus_get()
        self.shade=tk.Frame(root,bg='#e3ebe3',takefocus=False)
        win=self.win=tk.Frame(root,bg=WHITE,takefocus=False)
        win.bind('<Escape>',lambda _:self.close())
        win.bind('<Return>',self.enter)
        win.bind('<KP_Enter>',self.enter)
        win.bind('<Alt-F4>',lambda _:self.close())
        self.panel=panel=tk.Frame(win,bg=WHITE,padx=px(26),pady=px(23))
        panel.pack(fill='both',expand=True)
        header=tk.Frame(panel,bg=WHITE)
        header.pack(fill='x')
        self.art=sprout(win,max(2,round(px(46)/16)))
        tk.Label(header,image=self.art,bg=WHITE,bd=0,padx=0,pady=0).pack(side='left',padx=(0,px(15)))
        self.dismiss=tk.Button(header,text='×',font=ui.font(23),command=self.close,
                               bg=WHITE,fg=MUTED,bd=0,padx=px(3),pady=0,relief='flat',
                               activebackground='#edf4ee',activeforeground=INK,cursor='hand2',
                               takefocus=False,highlightthickness=0)
        self.dismiss.pack(side='right',anchor='n')
        tk.Label(header,text=title,font=ui.font(22,'bold'),bg=WHITE,fg=INK,bd=0,padx=0,pady=0).pack(anchor='w')
        tk.Label(header,text=hint,font=ui.font(14),fg=MUTED,bg=WHITE,justify='left',bd=0,
                 wraplength=px(width-90),padx=0,pady=0).pack(anchor='w',pady=(px(4),0))

    def present(self,focus):
        ui,win=self.ui,self.win
        ui.profile_dialog=self
        # Frame children don't normally route keyboard events through their
        # parent. Install this panel's shortcuts before native button bindings.
        def route_keys(parent):
            for child in parent.winfo_children():
                tags=child.bindtags()
                child.bindtags((tags[0],str(win),*tags[1:]))
                route_keys(child)
        route_keys(win)
        win.bind('<Control-f>',lambda _:'break')
        win.bind('<Tab>',self.next_control)
        win.bind('<Shift-Tab>',self.next_control)
        win.bind('<Configure>',self.round_window)
        win.bind('<Destroy>',self.cleanup,add='+')
        self.shade.place(x=0,y=0,relwidth=1,relheight=1)
        _dim_background(self.shade)
        win.place(relx=.5,rely=.5,anchor='center')
        win.update_idletasks()
        if win.winfo_viewable():
            win.grab_set()
            focus.focus_set()

    def next_control(self,event):
        # Wrap Tab within the sheet. Tk otherwise includes the controls below it.
        widget=event.widget
        seen=set()
        while widget and widget not in seen:
            seen.add(widget)
            widget=widget.tk_focusPrev() if event.state&1 else widget.tk_focusNext()
            if widget and str(widget).startswith(str(self.win)+'.'):
                widget.focus_set()
                break
        return 'break'

    def round_window(self,event):
        if os.name!='nt' or event.widget!=self.win:return
        import ctypes as c
        u,g=c.windll.user32,c.windll.gdi32
        g.CreateRoundRectRgn.restype=c.c_void_p
        hwnd=c.c_void_p(self.win.winfo_id())
        d=self.ui.px(26)
        region=c.c_void_p(g.CreateRoundRectRgn(0,0,event.width+1,event.height+1,d,d))
        if region and not u.SetWindowRgn(hwnd,region,1):g.DeleteObject(region)

    def cleanup(self,event):
        if event.widget!=self.win:return
        self.ui.profile_dialog=None
        if self.shade.winfo_exists():self.shade.destroy()
        target=self.previous_focus
        if not target or not target.winfo_exists():target=self.ui.root
        target.focus_set()

    def close(self):
        if not self.saving:self.win.destroy()
        return 'break'


class ProfileDialog(Modal):
    def __init__(self,ui,clone):
        self.source=ui.active if clone else None
        title='复制配置' if clone else '新建配置'
        hint=f'沿用「{self.source}」的模组和设置，不复制存档。' if clone else '从空白配置开始，之后可以自由添加模组。'
        super().__init__(ui,title,hint,416)
        win,panel=self.win,self.panel
        px=ui.px
        style=dialog_styles(ui)
        self.error=tk.StringVar(master=win)
        self.name=tk.StringVar(master=win)
        self.action='复制并切换' if clone else '创建并切换'
        labels=tk.Frame(panel,bg=WHITE)
        labels.pack(fill='x',pady=(px(24),px(8)))
        tk.Label(labels,text='配置名称',font=ui.font(15,'bold'),bg=WHITE,fg=INK,bd=0,padx=0).pack(side='left')
        self.count=tk.Label(labels,font=ui.font(13),bg=WHITE,fg=MUTED,bd=0,padx=0)
        self.count.pack(side='right')
        self.field=ttk.Frame(panel,style=style+'Field.TFrame',height=px(46),width=px(416))
        self.field.pack(fill='x')
        self.field.pack_propagate(False)
        self.entry=tk.Entry(self.field,textvariable=self.name,bg=WHITE,fg=INK,insertbackground=GREEN,
                            insertwidth=px(2),selectbackground='#cde7d5',selectforeground=INK,
                            font=ui.font(16),bd=0,highlightthickness=0,relief='flat')
        self.entry.pack(fill='both',expand=True,padx=px(13),pady=px(6))
        self.entry.bind('<FocusIn>',lambda _:self.field.state(['focus']))
        self.entry.bind('<FocusOut>',lambda _:self.field.state(['!focus']))
        self.feedback=tk.Label(panel,anchor='w',justify='left',fg=MUTED,bg=WHITE,bd=0,padx=0,pady=0,
                               font=ui.font(13),wraplength=px(414))
        self.feedback.pack(fill='x',pady=(px(7),px(22)))
        actions=tk.Frame(panel,bg=WHITE)
        actions.pack(fill='x')
        self.submit_btn=ttk.Button(actions,text=self.action,style=style+'Confirm.TButton',
                                   command=self.submit,cursor='hand2')
        self.submit_btn.pack(side='right')
        self.cancel_btn=ttk.Button(actions,text='取消',style=style+'Cancel.TButton',
                                   command=self.close,cursor='hand2')
        self.cancel_btn.pack(side='right',padx=(0,px(10)))
        self.presets=None
        if not clone:
            self.presets=tk.Button(actions,text='从预设创建',command=self.from_preset,bg=WHITE,fg=GREEN,
                                   activebackground=WHITE,activeforeground=INK,bd=0,relief='flat',
                                   padx=0,pady=0,font=ui.font(14),cursor='hand2')
            self.presets.pack(side='left')
        self.name.trace_add('write',self.validate)
        self.names={n.casefold() for n in ui.m.names()}
        if clone:
            i=1
            while True:
                suffix=' - 副本'+(' '+str(i) if i>1 else '')
                suggested=self.source[:48-len(suffix)]+suffix
                if suggested.casefold() not in self.names:break
                i+=1
            self.name.set(suggested)
            self.entry.selection_range(0,'end')
        self.validate()
        self.present(self.entry)

    def validate(self,*_):
        name=self.name.get().strip()
        message=''
        if len(name)>48:message='名称最多可以有 48 个字符。'
        elif name:
            try:safe_name(name)
            except Problem:message='请换个名称，使用汉字、字母、数字、空格或短横线。'
            if name.casefold() in self.names:message='已有同名配置，请换个名称。'
        self.error.set(message)
        self.count.configure(text=f'{len(name)} / 48',fg=RED if len(name)>48 else MUTED)
        self.field.state(['invalid' if message else '!invalid'])
        hint='修改副本时，原配置保持不变。' if self.source else '例如「春日农场」或「四季小镇」'
        self.feedback.configure(text=message or hint,fg=RED if message else MUTED)
        self.submit_btn.configure(state='normal' if name and not message and not self.saving else 'disabled')
        return bool(name and not message)

    def from_preset(self):
        if self.saving:return
        draft=self.name.get().strip()
        self.close()
        dialog=self.ui.presets()
        if draft:dialog.name.set(draft)

    def enter(self,event):
        if event.widget in (self.cancel_btn,self.presets):event.widget.invoke()
        else:self.submit()
        return 'break'

    def working(self,busy):
        self.saving=busy
        state='disabled' if busy else 'normal'
        for control in (self.entry,self.dismiss,self.cancel_btn,self.presets):
            if control is not None:control.configure(state=state)
        self.submit_btn.configure(state=state,text='创建中…' if busy else self.action)

    def submit(self):
        if self.saving or self.ui.busy or not self.validate():return
        name=self.name.get().strip()
        ui=self.ui
        self.working(True)
        def build():
            ui.m.create(name,self.source)
            ui.m.use(name)
        def finish():
            self.win.destroy()
            ui.group.set('全部模组')
            ui.term.set('')
            ui.load(name)
        def failed(text):
            self.working(False)
            self.error.set(text)
            self.feedback.configure(text=text,fg=RED)
            self.entry.focus_set()
        ui.work(build,finish,failed)
