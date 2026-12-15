"""Account settings shared with the command line. Never display a stored key."""
import tkinter as tk
from tkinter import messagebox

import nexus_credentials as nexus
from repository_window import Sheet, WHITE, GREEN, MUTED


class NexusAccount(Sheet):
    def __init__(self, ui):
        super().__init__(ui, 'Nexus 账号', '安装版、便携版和 sdv 共用当前 Windows 用户的密钥。', width=560)
        px = ui.px
        card = tk.Frame(self.panel, bg='#eff6ef', padx=px(14), pady=px(10))
        card.pack(fill='x', pady=(px(18), px(5)))
        self.origin = tk.Label(card, bg='#eff6ef', fg=GREEN, anchor='w', font=ui.font(15,'bold'))
        self.origin.pack(fill='x')
        self.account = tk.Label(card, bg='#eff6ef', fg=MUTED, anchor='w', font=ui.font(14),
                                wraplength=px(522), justify='left')
        self.account.pack(fill='x', pady=(px(3),0))
        row = self.row()
        self.label(row, 'API Key', True)
        self.key = tk.StringVar(self.win)
        self.entry = self.field(row, self.key)
        self.entry.configure(show='●', exportselection=False)
        tk.Label(self.panel, text='请使用 Nexus 账号的个人 API Key。密钥由 Windows 加密保存，'
                 '不会随模组上传或导出。普通账号也可以验证和保存。',
                 anchor='w', justify='left', wraplength=px(550), bg=WHITE,
                 fg=MUTED, font=ui.font(14)).pack(fill='x', pady=(px(4),px(10)))
        self.save_btn = self.btn(self.footer,'验证并保存',lambda:self.check(True), True)
        self.verify_btn = self.btn(self.footer,'验证账号',lambda:self.check(False))
        self.back_btn = self.btn(self.footer,'返回设置',self.back,left=True)
        self.clear_btn = self.btn(self.footer,'清除已存密钥',self.clear,left=True)
        self.key.trace_add('write', self.changed)
        self.changed()
        self.present(self.entry)

    def changed(self,*_):
        if self.saving:return
        source = nexus.source()
        typed = bool(self.key.get().strip())
        self.origin.configure(text='当前来源  ·  '+(source or '未配置'))
        self.account.configure(text='正在编辑新密钥，保存前原设置仍然有效。' if typed else
                               '验证账号可查看用户名和会员状态。' if source else '可在 Nexus 账号的 API Access 页面获取密钥。')
        self.clear_btn.configure(state='normal' if source == nexus.SAVED else 'disabled')
        self.verify_btn.configure(state='normal' if typed or source else 'disabled')
        self.save_btn.configure(state='normal' if typed or source in (nexus.ENV,nexus.LEGACY) else 'disabled')
        if not typed and source in (nexus.ENV,nexus.LEGACY):
            self.note('留空可验证并加密保存当前来源的密钥。原文件和环境变量不会更改。')
        elif not typed and source:
            self.note('已保存的密钥不会回填。需要更换时，请输入新密钥后验证并保存。')
        else:self.note('验证时仅向 Nexus 官方接口发送密钥。')

    def check(self,save):
        value = self.key.get().strip()
        def done(account):
            if save:self.key.set('')
            self.changed()
            self.account.configure(text=account.label())
            msg = '已加密保存。后续操作和 sdv 命令会自动使用此密钥。' if save else (
                '验证通过。尚未保存新密钥。' if value else '当前密钥验证通过。')
            self.note(msg)
            self.ui.status.set(msg)
        self.run(lambda:nexus.verify(value,save=save),done,'正在验证 Nexus 账号…')

    def clear(self):
        if self.saving or not messagebox.askyesno('清除 Nexus 密钥',
                '清除当前 Windows 用户为 FarmMods 和 sdv 保存的密钥？\n\n'
                '清除后仍会读取已有的环境变量或旧版密钥文件。不会撤销官网授权。',parent=self.ui.root):
            return
        def done(_):
            self.key.set('')
            self.changed()
            msg='已清除加密保存的密钥。'
            self.note(msg)
            self.ui.status.set(msg)
        self.run(nexus.clear,done,'正在清除已保存的 Nexus 密钥…')

    def back(self):
        if not self.saving:
            self.close()
            self.ui.settings_dialog()

    def close(self):
        if not self.saving:self.key.set('')
        return super().close()
