"""Preview a curated mod set and install it into a new, independent profile."""
import tkinter as tk
from tkinter import messagebox, ttk

from manager import Problem, safe_name, token
from presets import PRESETS, get_preset, stocked_presets


class PresetWindow:
    def __init__(self,ui):
        self.ui=ui
        self.m=ui.m
        self.current=None
        self.suggestion=''
        self.plan=None
        px=ui.px
        win=self.win=tk.Toplevel(ui.root)
        win.title('预设库  ·  FarmMods')
        win.transient(ui.root)
        win.protocol('WM_DELETE_WINDOW',self.close)
        win.bind('<Escape>',lambda _:self.close())
        w=min(px(865),win.winfo_screenwidth()-px(40))
        h=min(px(602),win.winfo_screenheight()-px(90))
        win.minsize(min(w,px(720)),min(h,px(480)))
        x=ui.root.winfo_rootx()+(ui.root.winfo_width()-w)//2
        y=ui.root.winfo_rooty()+(ui.root.winfo_height()-h)//2
        win.geometry(f'{w}x{h}{max(0,x):+d}{max(0,y):+d}')
        main=ttk.Frame(win,padding=px(18))
        main.pack(fill='both',expand=True)
        ttk.Label(main,text='从预设创建 Profile',font=ui.font(21,'bold')).pack(anchor='w')
        ttk.Label(main,text='每套预设都会创建独立配置，不复制存档。创建后仍可自由增减模组。',
                  foreground='#526b60').pack(anchor='w',pady=(px(4),px(14)))

        bottom=ttk.Frame(main)
        bottom.pack(side='bottom',fill='x',pady=(px(12),0))
        self.create_btn=ttk.Button(bottom,text='创建并切换',command=self.create,style='Go.TButton')
        self.create_btn.pack(side='right')
        self.cancel=ttk.Button(bottom,text='取消',command=self.close)
        self.cancel.pack(side='right',padx=px(8))
        self.status=tk.StringVar()
        ttk.Label(bottom,textvariable=self.status,foreground='#526b60',anchor='w').pack(side='left',fill='x',expand=True)
        fields=ttk.Frame(main)
        fields.pack(side='bottom',fill='x',pady=(px(14),0))
        ttk.Label(fields,text='新 Profile 名称  ').pack(side='left')
        self.name=tk.StringVar()
        self.entry=ttk.Entry(fields,textvariable=self.name,font=ui.font(15))
        self.entry.pack(side='left',fill='x',expand=True)
        self.chinese=tk.BooleanVar(value=True)
        self.check=ttk.Checkbutton(fields,text='自动安装安全汉化',variable=self.chinese,command=self.preview)
        self.check.pack(side='right',padx=(px(18),0))

        area=ttk.Frame(main)
        area.pack(fill='both',expand=True)
        choices=ttk.Frame(area)
        choices.pack(side='left',fill='y',padx=(0,px(12)))
        self.tree=ttk.Treeview(choices,show='headings',columns=('name',),height=len(PRESETS),selectmode='browse')
        self.tree.heading('name',text='玩法预设',anchor='w')
        self.tree.column('name',width=px(183),stretch=False,anchor='w')
        self.tree.pack(side='left',fill='y')
        choices_scroll=ttk.Scrollbar(choices,command=self.tree.yview)
        def scroll_choices(start,end):
            choices_scroll.set(start,end)
            if float(start)<=0 and float(end)>=1:choices_scroll.pack_forget()
            else:choices_scroll.pack(side='right',fill='y')
        self.tree.configure(yscrollcommand=scroll_choices)
        for preset in stocked_presets(ui.stock):
            self.tree.insert('','end',iid=preset.key,values=('  '+preset.name,))
        sheet=tk.Frame(area,bg='white',padx=px(15),pady=px(12))
        sheet.pack(side='left',fill='both',expand=True)
        self.detail=tk.Text(sheet,width=1,height=1,bg='white',fg='#173e33',relief='flat',
                            font=ui.font(15),wrap='char',cursor='arrow',spacing3=px(4))
        for tag,fg,size in [('title','#173e33',19),('section','#236c4f',15),
                            ('note','#89521a',14),('sub','#526b60',14)]:
            self.detail.tag_configure(tag,foreground=fg,font=ui.font(size,'bold' if tag in ('title','section') else 'normal'),
                                      spacing1=px(7 if tag in ('note','section') else 1))
        scroll=ttk.Scrollbar(sheet,command=self.detail.yview)
        self.detail.configure(yscrollcommand=scroll.set)
        scroll.pack(side='right',fill='y')
        self.detail.pack(side='left',fill='both',expand=True)
        choices=self.tree.get_children()
        if choices:
            self.tree.selection_set(choices[0])
            self.tree.focus(choices[0])
        else:
            self.detail.insert('end','暂无可用预设','title')
            self.detail.insert('end','\n请先在模组仓库导入资源包，或切换到已有模组的仓库。','sub')
            self.detail.configure(state='disabled')
            for control in (self.create_btn,self.entry,self.check):control.configure(state='disabled')
        self.tree.bind('<<TreeviewSelect>>',self.preview)
        self.preview()
        win.grab_set()

    def close(self):
        if not self.ui.busy:self.win.destroy()

    def preview(self,_=None):
        if self.ui.busy or not self.tree.selection():return
        p=get_preset(self.tree.selection()[0])
        if p!=self.current:
            default=p.name
            i=2
            while self.m.profile(default).exists():
                default=f'{p.name} {i}'
                i+=1
            if not self.name.get().strip() or self.name.get()==self.suggestion:self.name.set(default)
            self.suggestion=default
            self.current=p
        view=self.detail
        view.configure(state='normal')
        view.delete('1.0','end')
        def line(text,tag=''):
            view.insert('end',text+'\n',tag)
        line(p.name,'title')
        line(p.summary)
        line(p.note,'note')
        lib=self.m.lib
        try:
            plan=self.plan=self.m.install_plan(lib.preset_plan(p.key,self.chinese.get()))
        except Problem as ex:
            self.plan=None
            self.create_btn.configure(state='disabled')
            self.status.set('当前模组规则与这套预设不兼容。')
            line(str(ex),'note')
        else:
            self.create_btn.configure(state='normal')
            deps=[token(e) for e in plan.packages if token(e) not in plan.roots]
            line(f'包含模组  ·  {len(plan.roots)} 项','section')
            for k in plan.roots:
                prefix='     └  ' if k in lib.relations.parent else ''
                line(prefix+lib.info[k][0]+'   ·   '+lib.items[k]['name'])
            if deps:
                line('自动安装的前置','section')
                line('、'.join(lib.info[k][0] for k in deps),'sub')
            if plan.warnings:
                line('安装提示','section')
                for warning in dict.fromkeys(plan.warnings):line(warning,'sub')
            size=sum(e['bytes'] for e in plan.files)/1_000_000
            self.status.set(f'前置 {len(deps)} 个   ·   汉化包 {len(plan.patches)} 个   ·   原包合计 {size:.1f} MB')
        view.configure(state='disabled')
        view.yview_moveto(0)

    def working(self,busy):
        state='disabled' if busy else 'normal'
        for control in (self.create_btn,self.cancel,self.check,self.entry):control.configure(state=state)
        self.tree.configure(selectmode='none' if busy else 'browse')
        self.tree.state(['disabled' if busy else '!disabled'])

    def create(self):
        if self.ui.busy or not self.plan:return
        parent=self.win
        name=self.name.get().strip()
        try:
            safe_name(name)
            if self.m.profile(name).exists():raise Problem('已有同名配置，请换一个名称。')
        except Problem as ex:
            messagebox.showerror('无法创建配置',str(ex),parent=parent)
            self.entry.focus_set()
            return
        if self.ui.edited() and not messagebox.askokcancel('尚未应用',
                f'切换后会放弃「{self.ui.active}」尚未应用的选择，继续创建吗？',parent=parent):return
        key=self.current.key
        zh=self.chinese.get()
        self.working(True)
        self.status.set('正在创建 '+name+'，请稍候…')
        def job():
            self.m.create(name,preset=key,chinese=zh)
            self.m.use(name)
        def finish():
            parent.destroy()
            self.ui.group.set('已选择')
            self.ui.term.set('')
            self.ui.load(name)
            self.ui.status.set(f'已创建并切换到「{name}」。可直接启动，或在「全部模组」中调整。')
            expected={z['fileId'] for z in self.plan.patches}
            if expected-set(self.ui.saved['translations']):
                messagebox.showwarning('部分汉化未安装','\n'.join(self.ui.saved['warnings']),parent=self.ui.root)
        def error(text):
            self.working(False)
            self.preview()
            messagebox.showerror('预设创建失败',text,parent=parent)
        self.ui.work(job,finish,error)
