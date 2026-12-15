"""Desktop view for launching without an isolated Profile."""
import tkinter as tk
from tkinter import ttk, messagebox

import game_directory as direct
from manager import NO_INSTALL, Problem


# The separator cannot occur in a valid Profile name.
DEFAULT = '游戏默认目录 · Mods'
VANILLA = '原版游戏 · 无模组'


class GameView(ttk.Frame):
    def __init__(self, ui):
        super().__init__(ui.pane)
        self.ui = ui
        px = ui.px
        self.vanilla = ttk.Frame(self)
        ttk.Label(self.vanilla, text='原版星露谷物语', font=ui.font(22, 'bold')).pack()
        ttk.Label(self.vanilla, text='直接运行 Stardew Valley.exe，跳过 SMAPI 和所有模组。').pack(pady=px(12))
        ttk.Label(self.vanilla, text=str(ui.m.game or '未找到游戏目录'), foreground='#526b60').pack()
        ui.button(self.vanilla, '启动原版游戏  ▶', ui.launch, True, pady=px(24))
        self.mods = ttk.Frame(self)
        row = ttk.Frame(self.mods)
        row.pack(fill='x', pady=(0, px(8)))
        self.tab = tk.StringVar(self, value='已安装组件')
        for label in ('已安装组件', '从仓库安装'):
            ttk.Radiobutton(row, text=label, variable=self.tab, value=label, style='Filter.Toolbutton',
                            command=self.change_tab).pack(side='left')
        self.term = tk.StringVar(self)
        self.search = ttk.Entry(row, textvariable=self.term, font=ui.font(15))
        ttk.Label(row, text='    搜索  ').pack(side='left')
        self.search.pack(side='left', fill='x', expand=True)
        self.search.bind('<Escape>', lambda _: self.term.set(''))
        ui.button(row, '刷新目录', self.refresh, side='left', padx=px(6))
        ui.button(row, '＋ 新增模组', ui.add_mod, side='right')
        self.actions = ttk.Frame(self.mods)
        self.zh = tk.BooleanVar(self, value=True)
        ttk.Checkbutton(self.actions, text='自动安装安全汉化', variable=self.zh).pack(side='left')
        self.install_btn = ui.button(self.actions, '安装到游戏目录', self.install, True, side='right')
        self.hint = ttk.Label(self.actions, foreground='#526b60')
        self.hint.pack(side='right', padx=px(10))
        frame = ttk.Frame(self.mods)
        frame.pack(fill='both', expand=True)
        self.tree = tree = ttk.Treeview(frame, columns=('name','version','id','source'), show='headings',
                                        selectmode='extended')
        for col, width in zip(tree['columns'], (270, 95, 230, 330)):
            tree.column(col, width=px(width), minwidth=px(65), stretch=col!='version')
        for axis, side in [('y','right'), ('x','bottom')]:
            scroll = ttk.Scrollbar(frame, orient='vertical' if axis=='y' else 'horizontal',
                                   command=getattr(tree, axis + 'view'))
            tree.configure(**{axis+'scrollcommand':scroll.set})
            scroll.pack(side=side, fill=axis)
        tree.pack(fill='both', expand=True)
        tree.tag_configure('alt', background='#f6f9f5')
        self.term.trace_add('write', lambda *_: self.render())
        tree.bind('<<TreeviewSelect>>', self.selection)

    def change_tab(self):
        self.term.set('')

    def refresh(self):
        try:
            self.ui.inventory = direct.scan(self.ui.m.game)
            self.render()
        except Exception as exc:
            messagebox.showerror('读取游戏目录失败', str(exc), parent=self.ui.root)

    def selection(self, *_):
        count = len(self.tree.selection())
        self.install_btn.configure(state='normal' if count and not self.ui.busy else 'disabled')
        hint = f'已选 {count} 个模组' if count else '按住 Ctrl 可多选'
        if not self.tree.get_children():
            hint = self.ui.stock_message or '暂无可安装模组，请检查仓库或搜索条件'
        self.hint.configure(text=hint)

    def render(self):
        ui = self.ui
        if ui.mode == VANILLA:
            self.mods.pack_forget()
            self.vanilla.place(relx=.5, rely=.46, anchor='center')
            ui.stats.set('使用游戏原有存档，不按 Profile 筛选。请勿用原版覆盖依赖模组的存档。')
            return
        if ui.mode != DEFAULT:
            return
        self.vanilla.place_forget()
        self.mods.pack(fill='both', expand=True)
        root = ui.m.game / 'Mods'
        ui.stats.set(f'{root}    ·    已安装 {len(ui.inventory)} 个组件    ·    仅新增，不覆盖已有文件')
        tree = self.tree
        selected = tree.selection()
        tree.delete(*tree.get_children())
        term = self.term.get().strip().casefold()
        rows = []
        if self.tab.get() == '已安装组件':
            self.actions.pack_forget()
            headings = ('组件名称','版本','UniqueID','所在目录')
            for uid, (path, data) in sorted(ui.inventory.items(), key=lambda x: str(x[1][1].get('name')).casefold()):
                row = (data.get('name',uid), data.get('version',''), data['uniqueid'], str(path.relative_to(root)))
                if term in ' '.join(map(str,row)).casefold():
                    rows.append((uid, row))
        else:
            self.actions.pack(side='bottom', fill='x', pady=(ui.px(8),0), before=tree.master)
            headings = ('中文名称','仓库版本','编号','Mod 原名')
            existing = direct.installed(ui.lib, ui.inventory)
            for key in ui.lib.search(term):
                if key not in ui.stock or key in existing or key in ui.rules.hidden or key in NO_INSTALL:
                    continue
                e = ui.lib.items[key]
                rows.append((key, (ui.lib.info[key][0], ui.versions_default.get(key,e)['version'], key, e['name'])))
        for col, heading in zip(tree['columns'], headings):
            tree.heading(col, text=heading, anchor='w')
        for i, (key, row) in enumerate(rows):
            tree.insert('', 'end', iid=key, values=row, tags=('alt',) if i%2 else ())
        tree.selection_set([k for k in selected if tree.exists(k)])
        self.selection()

    def install(self):
        ui = self.ui
        keys = self.tree.selection()
        if ui.busy or ui.mode != DEFAULT or self.tab.get() != '从仓库安装' or not keys:
            return
        inventory = ui.inventory
        zh = self.zh.get()
        def apply():
            plan = ui.m.install_plan(ui.lib.plan(keys, zh), refresh=True)
            plan = direct.additions(ui.m, plan, inventory)
            if not plan.packages:
                raise Problem('所选组件已存在，请刷新游戏目录。')
            direct.install(ui.m, plan, inventory)
        def done():
            self.tab.set('已安装组件')
            self.refresh()
            self.change_tab()
            ui.status.set('已安装到游戏 Mods 目录。已有组件和设置保持原样。')
        ui.work(apply, done)
        ui.status.set('正在检查组件并安装到游戏 Mods 目录…')
