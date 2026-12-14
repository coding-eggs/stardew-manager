"""Curated profile templates. Only explicit mod choices belong here."""
from dataclasses import dataclass


@dataclass(frozen=True)
class Preset:
    key: str
    name: str
    summary: str
    note: str
    roots: tuple[str, ...]


PRESETS = (
    Preset('light', '轻松日常',
           '在地图上找村民，按 F1 查物品，随时查看作物进度，走路也快一点。',
           '保留原版农场布局。喜欢原版移速的话，创建后可移除「移动加速」。',
           ('239','541','7098','2736')),
    Preset('auto', '自动化农场',
           '用拖拉机照料大片农田，把机器接到箱子上自动加工，还能远程整理库存。',
           '先用单独的箱子试运行。与机器相连的箱子会自动提供原料。',
           ('1063','1401','518','859','11115')),
    Preset('beauty', '四季小镇',
           '搭配大地色调、中世纪建筑、四季服装、花草菜单和水面倒影。',
           '保留原版农场布局。如果帧率下降，可先关闭动态倒影。',
           ('5450','5255','6166','4542','12831')),
    Preset('friends', '邻里生活',
           '给村民增加日常对话，查看送礼喜好和事件条件，参加小镇活动积累好感。',
           '以原版村民为主，保留原版地图和婚姻系统。',
           ('2544','21001','8505','923','239')),
    Preset('grandpa', '爷爷的农场',
           '从爷爷留下的农场开始 SVE 的故事，配上地图找人、物品查询和移动加速。',
           '建议新开存档，创建角色时选择「标准农场」。这套预设会替换标准农场布局。',
           ('3753','f136000','239','541','2736')),
    Preset('scarp', '东斯卡普物语',
           '从鹈鹕镇向东探索海岸，体验剑与魔法、暗影中的居民和爬行动物学家诺拉的故事。',
           '建议新开存档。保留原版农场布局，专注东斯卡普的角色和剧情。',
           ('5787','12369','10770','18176','239','541')),
    Preset('frontier', '双城开拓',
           '同时探索 SVE 和东斯卡普，搭配边境农场、移动加速、地图找人和信息提示。',
           '建议新开存档，开局选择「边境农场」。扩展较多，首次加载可能较久。',
           ('3753','f135999','5787','239','541','2736','7098')),
    Preset('triple', '三村大合集',
           '一起探索 SVE、东斯卡普和里奇赛德村（里村），搭配地图找人、万物查询、移动加速和界面提示。',
           '建议新开存档，保留原版农场布局。里村的文字汉化可自动安装，图片汉化需手动处理。',
           ('3753','5787','7286','239','541','2736','7098')),
)


def stocked_presets(stock):
    return [p for p in PRESETS if all(k in stock for k in p.roots)]


def get_preset(text):
    from manager import Problem
    query=text.strip().casefold()
    for preset in PRESETS:
        if query in (preset.key,preset.name.casefold()):
            return preset
    raise Problem('没有这个预设，请先查看可用预设。')
