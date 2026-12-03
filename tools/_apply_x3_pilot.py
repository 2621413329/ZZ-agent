# -*- coding: utf-8 -*-
"""X3 选必3 逻辑与思维 — 教学试点补丁。"""
from __future__ import annotations

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
os.chdir(Path(__file__).resolve().parents[1])

from _pilot_apply_lib import (
    apply_patch,
    find_point,
    insert_after,
    load_points,
    save_points,
    soft_section_prereq,
)

BOOK_DIR = "选必3_逻辑与思维"

RENAMES = {
    "X3U1S1P2": "思维的间接性、概括性与能动性",
    "X3U2S1P2": "狭义逻辑学与广义逻辑学的区分",
    "X3U3S1P2": "科学思维的客观性、预见性与可检验性",
    "X3U3S2P1": "科学思维的思维素养意义",
    "X3U5S3P1": "复合判断的三种基本类型",
    "X3U5S3P4": "充分条件假言判断",
    "X3U6S1P1": "演绎、归纳与类比的区分",
    "X3U6S2P1": "性质判断的换质与换位",
    "X3U7S1P2": "简单枚举、科学归纳与求因果五法",
    "X3U9S1P1": "质、量以及量变与质变",
    "X3U11S1P2": "创新思维的多向性、跨越性与独特性",
    "X3U12S1P1": "发散思维的常用方法",
    "X3U13S1P2": "超前思维的探索性、预测性与不确定性",
    "X3U13S2P1": "超前思维的矛盾分析与调查研究",
    "X3U13S2P2": "超前思维帮助趋利避害抓住机遇",
}

EXAM_HOT = {
    "X3U6S3P3",
    "X3U5S3P4",
    "X3U5S3P5",
    "X3U5S3P6",
    "X3U6S2P2",
    "X3U6S2P1",
    "X3U7S1P2",
    "X3U11S1P2",
    "X3U4S1P2",
    "X3U8S2P1",
    "X3U11S2P2",
    "X3U8S1P2",
    "X3U13S1P1",
    "X3U7S1P1",
    "X3U5S3P3",
    "X3U8S1P1",
    "X3U2S2P1",
    "X3U9S2P1",
}

EXTEND = {
    "X3U1S1P1",
    "X3U2S1P1",
    "X3U3S2P1",
    "X3U3S2P2",
    "X3U5S1P2",
    "X3U7S2P2",
    "X3U11S2P1",
    "X3U12S2P2",
    "X3U13S1P2",
    "X3U13S2P1",
    "X3U13S2P2",
}

ERRORS = {
    "X3U1S1P1": [
        "把本书讲的思维等同于一切意识活动",
        "把战略思维等七种思维方式当成并列的学科分类",
    ],
    "X3U1S1P2": [
        "把间接性理解成可以脱离感性材料空想",
        "把概括性说成只是简单罗列共同点",
        "否认错误思维也具有能动性",
    ],
    "X3U1S2P1": [
        "把抽象思维与形象思维说成互不相关",
        "把发散/聚合等划分当成与抽象/形象同级的唯一分类",
    ],
    "X3U1S2P2": [
        "以为抽象思维只有概念没有判断推理",
        "把形象思维等同于胡思乱想或纯文艺手法",
    ],
    "X3U2S1P1": [
        "凡见到“逻辑”二字都当成形式逻辑",
        "把客观规律意义上的逻辑当成逻辑学专属对象",
    ],
    "X3U2S1P2": [
        "把形式逻辑说成只研究具体内容对不对",
        "以为遵循形式逻辑就足以保证认识全部正确",
    ],
    "X3U2S2P1": [
        "把同一律理解成事物永远不变",
        "把偷换概念与合理使用多义词混为一谈",
        "忽略“同一时间、同一方面、同一对象”的限定",
    ],
    "X3U2S2P2": [
        "把逻辑矛盾与唯物辩证法的客观矛盾混同",
        "把不同时间或不同方面的相反说法当成自相矛盾",
    ],
    "X3U2S2P3": [
        "把排中律理解成对任何问题只能二选一、不许存疑",
        "把“两不可”与“自相矛盾”混为一谈",
        "以为排中律否定中间状态的客观存在",
    ],
    "X3U3S1P1": [
        "把科学思维当成与辩证思维并列的第四种形态",
        "只强调内容真实或只强调形式正确",
    ],
    "X3U3S1P2": [
        "把预见性理解成可以不依据事实臆测未来",
        "把可检验性说成一次实验就能一劳永逸",
    ],
    "X3U3S2P1": [
        "把学习科学思维窄化为只背公式驳诡辩",
        "以为有了创新思维就可以丢掉逻辑规则",
    ],
    "X3U3S2P2": [
        "把科学精神说成只要敢想敢干",
        "把求真务实理解成只看眼前利益",
    ],
    "X3U4S1P1": [
        "把内涵说成外延、把外延说成内涵",
        "以为内涵变了外延一定不变",
    ],
    "X3U4S1P2": [
        "把矛盾关系与反对关系混用",
        "把种属关系说成全同关系",
        "把交叉关系当成全异关系",
    ],
    "X3U4S2P1": [
        "用比喻或否定句充当定义",
        "定义项直接重复被定义项（同语反复）",
        "定义过宽或过窄仍当作正确",
    ],
    "X3U4S2P2": [
        "同一次划分用多个标准",
        "子项外延之和大于或小于母项仍不改",
        "越级划分却当成细致划分",
    ],
    "X3U5S1P1": [
        "把既不肯定也不否定的语句当成判断",
        "以为有断定就一定为真",
    ],
    "X3U5S1P2": [
        "以为凡语句都表达判断",
        "把判断真假只交给语感，不经实践检验",
    ],
    "X3U5S2P1": [
        "漏掉量项或联项仍当作完整性质判断",
        "把特称“有的”理解成“仅有一部分”",
        "主项谓项搭配不当仍强行判断",
    ],
    "X3U5S2P2": [
        "把对称关系与传递关系混为一谈",
        "忽略关系者项顺序可能改变判断性质",
    ],
    "X3U5S3P1": [
        "把简单判断当成复合判断",
        "分不清联言、选言、假言各自断定什么",
    ],
    "X3U5S3P2": [
        "以为一个联言支真则整个联言判断真",
        "把联言判断当成选言判断来用",
    ],
    "X3U5S3P3": [
        "把相容选言与不相容选言用混",
        "遗漏有选择价值的可能情况仍下判断",
    ],
    "X3U5S3P4": [
        "把充分条件说成“有之不必有、无之必无”",
        "用“只有…才…”表达充分条件",
    ],
    "X3U5S3P5": [
        "把必要条件说成“有之必然有”",
        "否定必要条件前件却仍肯定后件",
    ],
    "X3U5S3P6": [
        "把充要条件当成只要充分或只要必要",
        "混淆“当且仅当”与单条件假言",
    ],
    "X3U6S1P1": [
        "把演绎说成从个别到一般",
        "把不完全归纳当成必然推理",
        "把类比推理说成必然保真",
    ],
    "X3U6S1P2": [
        "以为前提真实就能保证结论真实",
        "结构正确但前提虚假仍坚持结论必然真",
    ],
    "X3U6S2P1": [
        "换位时把不周延项变成周延项",
        "换质时谓项未换成矛盾概念",
    ],
    "X3U6S2P2": [
        "犯四概念错误仍当有效三段论",
        "中项一次也不周延",
        "两个否定前提硬推肯定结论",
    ],
    "X3U6S3P1": [
        "把联言推理的分解当成选言肯定",
        "联言支未全真就合成联言结论",
    ],
    "X3U6S3P2": [
        "对相容选言用肯定一部分否定另一部分",
        "未分清相容与不相容就套规则",
    ],
    "X3U6S3P3": [
        "充分条件假言推理肯定后件就肯定前件",
        "必要条件假言推理否定后件就否定前件",
        "把三种假言推理规则张冠李戴",
    ],
    "X3U7S1P1": [
        "把完全归纳也当成或然推理",
        "一两例就轻率概括全体",
    ],
    "X3U7S1P2": [
        "把简单枚举的结论当成必然真理",
        "把求同法与求异法步骤混用",
        "忽略反例对枚举归纳的推翻作用",
    ],
    "X3U7S2P1": [
        "把类比等同于比较或比喻",
        "仅凭表面相似推出本质相同（机械类比）",
    ],
    "X3U7S2P2": [
        "以为模拟方法不是推理",
        "忽略相同属性与推出属性的相关程度",
    ],
    "X3U8S1P1": [
        "把辩证思维说成调合矛盾、各打五十大板",
        "把形而上学思维仅理解成“看问题片面”而漏掉静止孤立",
    ],
    "X3U8S1P2": [
        "把整体性理解成不要局部分析",
        "把动态性理解成否认相对静止",
        "把辩证思维与诡辩论混同",
    ],
    "X3U8S2P1": [
        "把分析当成拆碎后不再综合",
        "把综合当成简单相加或拼盘",
    ],
    "X3U8S2P2": [
        "只要综合不要分析，或只要分析不要综合",
        "把分析与综合说成彼此无关的两种方法",
    ],
    "X3U9S1P1": [
        "把量变说成不显著就可以忽略",
        "把质变理解成任意突变、与量变无关",
    ],
    "X3U9S1P2": [
        "把连续性与间断性割裂对立",
        "把飞跃理解成毫无量变准备",
    ],
    "X3U9S2P1": [
        "把度等同于关节点本身",
        "超出关节点仍说只是量变",
    ],
    "X3U9S2P2": [
        "把适度原则理解成折中主义",
        "该保持质时却急于促成质变，或相反",
    ],
    "X3U10S1P1": [
        "肯定一切或否定一切",
        "把肯定方面与否定方面看成外力强加",
    ],
    "X3U10S1P2": [
        "把辩证否定理解成彻底抛弃",
        "把扬弃说成无原则保留",
    ],
    "X3U10S2P1": [
        "把感性具体当成深刻认识终点",
        "把思维抽象的片面规定当成完整真理",
    ],
    "X3U10S2P2": [
        "把思维具体当成感性直观的具体",
        "上升起点选得不是该领域最简单基本的概念",
    ],
    "X3U11S1P1": [
        "以为创新思维可以脱离实践凭空产生",
        "把创新理解成全盘否定继承",
    ],
    "X3U11S1P2": [
        "把“新”只理解成结果新，忽视思路方法",
        "未经实践检验就宣称创新成功",
    ],
    "X3U11S2P1": [
        "把联想当成毫无客观依据的臆想",
        "忽略相似、接近、对比等联结关系",
    ],
    "X3U11S2P2": [
        "把迁移理解成简单照搬",
        "把无意想象与有意想象完全对立",
    ],
    "X3U12S1P1": [
        "头脑风暴阶段过早评判扼杀想法",
        "把检核表法当成唯一发散方法",
    ],
    "X3U12S1P2": [
        "只要发散不要聚合，或只要聚合不要发散",
        "把聚合思维理解成武断收敛、不许比较",
    ],
    "X3U12S2P1": [
        "把逆向思维等同于逆反心理",
        "不顾规律地对着干仍称逆向创新",
    ],
    "X3U12S2P2": [
        "以为逆向一定优于正向",
        "把正逆互补理解成没有主次的折中",
    ],
    "X3U13S1P1": [
        "把超前思维说成算命式臆测",
        "把超前意识理解成脱离现实的空想",
    ],
    "X3U13S1P2": [
        "忽视超前思维的不确定性",
        "把预测性理解成必然准确无误",
    ],
    "X3U13S2P1": [
        "不做调查研究就预测",
        "只用想象代替矛盾分析与推理",
    ],
    "X3U13S2P2": [
        "把超前思维意义窄化为只会规避风险",
        "有预测却不据此调整决策",
    ],
}

# 硬先修 + 成对对照；其余同框用 soft 补
REL = {
    "X3U1S1P2": {"prereq": ["X3U1S1P1"]},
    "X3U1S2P1": {"prereq": ["X3U1S1P2"]},
    "X3U1S2P2": {"prereq": ["X3U1S2P1"], "contrast": ["X3U1S2P1"]},
    "X3U2S1P2": {"prereq": ["X3U2S1P1"]},
    "X3U2S2P1": {"prereq": ["X3U2S1P2"]},
    "X3U2S2P2": {"prereq": ["X3U2S2P1"], "contrast": ["X3U2S2P3"]},
    "X3U2S2P3": {"prereq": ["X3U2S2P2"], "contrast": ["X3U2S2P2"]},
    "X3U3S1P1": {"prereq": ["X3U2S2P1", "X3U2S2P2", "X3U2S2P3"]},
    "X3U3S1P2": {"prereq": ["X3U3S1P1"]},
    "X3U4S1P1": {"prereq": ["X3U1S2P2"]},
    "X3U4S1P2": {"prereq": ["X3U4S1P1"]},
    "X3U4S2P1": {"prereq": ["X3U4S1P1"]},
    "X3U4S2P2": {"prereq": ["X3U4S1P2"], "contrast": ["X3U4S2P1"]},
    "X3U5S1P1": {"prereq": ["X3U4S1P1"]},
    "X3U5S1P2": {"prereq": ["X3U5S1P1"]},
    "X3U5S2P1": {"prereq": ["X3U5S1P1"]},
    "X3U5S2P2": {"prereq": ["X3U5S2P1"]},
    "X3U5S3P1": {"prereq": ["X3U5S1P1"]},
    "X3U5S3P2": {"prereq": ["X3U5S3P1"], "part_of": ["X3U5S3P1"]},
    "X3U5S3P3": {"prereq": ["X3U5S3P1"], "part_of": ["X3U5S3P1"], "contrast": ["X3U5S3P2"]},
    "X3U5S3P4": {
        "prereq": ["X3U5S3P1"],
        "part_of": ["X3U5S3P1"],
        "contrast": ["X3U5S3P5", "X3U5S3P6"],
    },
    "X3U5S3P5": {
        "prereq": ["X3U5S3P1"],
        "part_of": ["X3U5S3P1"],
        "contrast": ["X3U5S3P4", "X3U5S3P6"],
    },
    "X3U5S3P6": {
        "prereq": ["X3U5S3P4", "X3U5S3P5"],
        "part_of": ["X3U5S3P1"],
        "contrast": ["X3U5S3P4", "X3U5S3P5"],
    },
    "X3U6S1P1": {"prereq": ["X3U5S1P1"]},
    "X3U6S1P2": {"prereq": ["X3U6S1P1"]},
    "X3U6S2P1": {"prereq": ["X3U5S2P1", "X3U6S1P2"]},
    "X3U6S2P2": {"prereq": ["X3U6S2P1"]},
    "X3U6S3P1": {"prereq": ["X3U5S3P2", "X3U6S1P2"]},
    "X3U6S3P2": {"prereq": ["X3U5S3P3", "X3U6S1P2"], "contrast": ["X3U6S3P1"]},
    "X3U6S3P3": {
        "prereq": ["X3U5S3P4", "X3U5S3P5", "X3U5S3P6", "X3U6S1P2"],
        "contrast": ["X3U7S1P1"],
    },
    "X3U7S1P1": {"prereq": ["X3U6S1P1"], "contrast": ["X3U6S1P1", "X3U6S3P3"]},
    "X3U7S1P2": {"prereq": ["X3U7S1P1"]},
    "X3U7S2P1": {"prereq": ["X3U6S1P1"], "contrast": ["X3U7S1P1", "X3U6S2P2"]},
    "X3U7S2P2": {"prereq": ["X3U7S2P1"]},
    "X3U8S1P1": {"prereq": ["X3U3S1P1"], "contrast": ["X3U1S2P1"]},
    "X3U8S1P2": {"prereq": ["X3U8S1P1"]},
    "X3U8S2P1": {"prereq": ["X3U8S1P1"], "contrast": ["X3U8S2P2"]},
    "X3U8S2P2": {"prereq": ["X3U8S2P1"], "contrast": ["X3U8S2P1"]},
    "X3U9S1P1": {"prereq": ["X3U8S1P1"]},
    "X3U9S1P2": {"prereq": ["X3U9S1P1"], "contrast": ["X3U9S1P1"]},
    "X3U9S2P1": {"prereq": ["X3U9S1P1"]},
    "X3U9S2P2": {"prereq": ["X3U9S2P1"]},
    "X3U10S1P1": {"prereq": ["X3U8S1P1"]},
    "X3U10S1P2": {"prereq": ["X3U10S1P1"], "contrast": ["X3U10S1P1"]},
    "X3U10S2P1": {"prereq": ["X3U10S1P2"]},
    "X3U10S2P2": {"prereq": ["X3U10S2P1"], "contrast": ["X3U10S2P1"]},
    "X3U11S1P1": {"prereq": ["X3U3S1P1"]},
    "X3U11S1P2": {"prereq": ["X3U11S1P1"]},
    "X3U11S2P1": {"prereq": ["X3U11S1P1"]},
    "X3U11S2P2": {"prereq": ["X3U11S2P1"]},
    "X3U12S1P1": {"prereq": ["X3U11S1P2"], "contrast": ["X3U12S1P2"]},
    "X3U12S1P2": {"prereq": ["X3U12S1P1"], "contrast": ["X3U12S1P1"]},
    "X3U12S2P1": {"prereq": ["X3U11S1P1"], "contrast": ["X3U12S2P2"]},
    "X3U12S2P2": {"prereq": ["X3U12S2P1"], "contrast": ["X3U12S2P1"]},
    "X3U13S1P1": {"prereq": ["X3U11S1P1"]},
    "X3U13S1P2": {"prereq": ["X3U13S1P1"]},
    "X3U13S2P1": {"prereq": ["X3U13S1P2", "X3U8S1P1"]},
    "X3U13S2P2": {"prereq": ["X3U13S2P1"]},
}


def _new_point(pid, name, topic, summary, keywords, source, error_types):
    return {
        "id": pid,
        "name": name,
        "confidence": "high",
        "topic": topic,
        "summary": summary,
        "keywords": keywords,
        "error_types": error_types,
        "source": source,
    }


def split_points(data):
    _, _, p4 = find_point(data, "X3U5S3P4")
    # 收窄原点为充分条件；拆出必要、充要
    p4["summary"] = (
        "假言判断断定事物情况之间的条件联系，由前件、后件和联结项组成。"
        "有前件必有后件，是充分条件；充分条件假言判断反映这种条件关系，常用“如果…那么…”等表达。"
    )
    p4["keywords"] = ["前件", "后件", "充分条件", "如果那么"]
    src = p4.get("source") or {"book": "X3", "printed": [40, 41, 42], "files": ["045.jpg", "046.jpg", "047.jpg"]}
    insert_after(
        data,
        "X3U5S3P4",
        _new_point(
            "X3U5S3P5",
            "必要条件假言判断",
            "正确运用假言判断",
            "无前件必无后件，是必要条件。必要条件假言判断反映这种条件关系，常用“只有…才…”等表达；缺少必要条件，后件不能成立。",
            ["必要条件", "只有才", "前件", "后件"],
            src,
            ERRORS["X3U5S3P5"],
        ),
    )
    insert_after(
        data,
        "X3U5S3P5",
        _new_point(
            "X3U5S3P6",
            "充分必要条件假言判断",
            "正确运用假言判断",
            "有之必然有、无之必然无，是充分必要条件。充分必要条件假言判断反映这种条件关系，常用“当且仅当”等表达。",
            ["充分必要条件", "当且仅当", "前件", "后件"],
            src,
            ERRORS["X3U5S3P6"],
        ),
    )


def main():
    data, path = load_points(BOOK_DIR)
    split_points(data)
    rel = soft_section_prereq(data, REL)
    problems = apply_patch(
        data,
        renames=RENAMES,
        errors=ERRORS,
        exam_hot=EXAM_HOT,
        rel=rel,
        extend_ids=EXTEND,
    )
    if problems:
        raise SystemExit("X3 validation failed:\n" + "\n".join(problems[:40]))
    save_points(
        path,
        data,
        "2026-12-01 教学试点：补全 error_types；teaching_role / exam_hot；"
        "prereq/part_of/contrast；拆出 X3U5S3P5/P6 必要条件与充要条件；"
        "打包名改为可命题判断名，原挂题 id 保留。",
    )
    pts = [pt for _, _, pt in __import__("_pilot_apply_lib", fromlist=["iter_points"]).iter_points(data)]
    print(
        "X3 OK",
        "points=",
        len(pts),
        "hot=",
        sum(1 for p in pts if p.get("exam_hot")),
        "extend=",
        sum(1 for p in pts if p.get("teaching_role") == "延伸"),
        "split=X3U5S3P5,X3U5S3P6",
    )


if __name__ == "__main__":
    main()
