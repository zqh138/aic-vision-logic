#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
make_ppt.py —— 生成答辩 PPT（赛题要求提交 .pptx）。

内容按评分表组织：答辩 20 分考"介绍程序的设计逻辑、采用算法的种类、通讯框架及方式"，
并明确"采用深度学习算法 +5 分"；线下还有"视觉部分调节/成像清晰"5 分。
所以结构是：任务理解 -> 系统架构/通讯 -> 视觉算法 -> 控制逻辑 -> 实测结果 -> 工程化 -> 答辩要点。

用法：
    python3 make_ppt.py                 # 生成 答辩材料/视觉逻辑算法应用赛_答辩.pptx
"""
import os

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.text import PP_ALIGN
from pptx.util import Emu, Inches, Pt

OUT_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), '答辩材料')
TEAM = os.environ.get('TEAM_NAME', '学校名称_团队编号_队长姓名')

DARK = RGBColor(0x1F, 0x2A, 0x37)
ACCENT = RGBColor(0x00, 0x8B, 0x8B)
GREY = RGBColor(0x55, 0x5F, 0x6B)
WHITE = RGBColor(0xFF, 0xFF, 0xFF)


def add_title_slide(prs, title, subtitle_lines):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(1, Inches(0), Inches(0), prs.slide_width, Inches(1.5))
    bar.fill.solid(); bar.fill.fore_color.rgb = DARK; bar.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.7), Inches(0.35), prs.slide_width - Inches(1.4), Inches(0.9))
    p = tb.text_frame.paragraphs[0]
    p.text = title
    p.font.size = Pt(34); p.font.bold = True; p.font.color.rgb = WHITE
    body = s.shapes.add_textbox(Inches(0.9), Inches(2.1), prs.slide_width - Inches(1.8), Inches(3.2))
    tf = body.text_frame; tf.word_wrap = True
    for i, line in enumerate(subtitle_lines):
        para = tf.paragraphs[0] if i == 0 else tf.add_paragraph()
        para.text = line
        para.font.size = Pt(16); para.font.color.rgb = GREY
        para.space_after = Pt(10)


def add_bullets(prs, title, bullets, note=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(1, Inches(0), Inches(0), prs.slide_width, Inches(1.05))
    bar.fill.solid(); bar.fill.fore_color.rgb = DARK; bar.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.6), Inches(0.18), prs.slide_width - Inches(1.2), Inches(0.7))
    p = tb.text_frame.paragraphs[0]
    p.text = title
    p.font.size = Pt(24); p.font.bold = True; p.font.color.rgb = WHITE

    body = s.shapes.add_textbox(Inches(0.75), Inches(1.35), prs.slide_width - Inches(1.5),
                                prs.slide_height - Inches(2.1))
    tf = body.text_frame; tf.word_wrap = True
    first = True
    for b in bullets:
        lvl, text = (b if isinstance(b, tuple) else (0, b))
        para = tf.paragraphs[0] if first else tf.add_paragraph()
        first = False
        para.text = ('• ' if lvl == 0 else '– ') + text
        para.font.size = Pt(17 if lvl == 0 else 15)
        para.font.color.rgb = DARK if lvl == 0 else GREY
        para.level = lvl
        para.space_after = Pt(8)
    if note:
        nb = s.shapes.add_textbox(Inches(0.75), prs.slide_height - Inches(1.15),
                                  prs.slide_width - Inches(1.5), Inches(0.9))
        ntf = nb.text_frame; ntf.word_wrap = True
        np_ = ntf.paragraphs[0]
        np_.text = note
        np_.font.size = Pt(12); np_.font.italic = True; np_.font.color.rgb = ACCENT
    return s


def add_table_slide(prs, title, headers, rows, note=None, col_widths=None):
    s = prs.slides.add_slide(prs.slide_layouts[6])
    bar = s.shapes.add_shape(1, Inches(0), Inches(0), prs.slide_width, Inches(1.05))
    bar.fill.solid(); bar.fill.fore_color.rgb = DARK; bar.line.fill.background()
    tb = s.shapes.add_textbox(Inches(0.6), Inches(0.18), prs.slide_width - Inches(1.2), Inches(0.7))
    p = tb.text_frame.paragraphs[0]
    p.text = title
    p.font.size = Pt(24); p.font.bold = True; p.font.color.rgb = WHITE

    nr, nc = len(rows) + 1, len(headers)
    width = prs.slide_width - Inches(1.5)
    height = Inches(0.42) * nr
    shape = s.shapes.add_table(nr, nc, Inches(0.75), Inches(1.5), width, height)
    table = shape.table
    if col_widths:
        total = sum(col_widths)
        for i, w in enumerate(col_widths):
            table.columns[i].width = Emu(int(width * w / total))
    for j, h in enumerate(headers):
        c = table.cell(0, j); c.text = h
        c.text_frame.paragraphs[0].font.size = Pt(14)
        c.text_frame.paragraphs[0].font.bold = True
        c.text_frame.paragraphs[0].font.color.rgb = WHITE
        c.fill.solid(); c.fill.fore_color.rgb = ACCENT
    for i, row in enumerate(rows, start=1):
        for j, v in enumerate(row):
            c = table.cell(i, j); c.text = str(v)
            c.text_frame.paragraphs[0].font.size = Pt(13)
            c.text_frame.paragraphs[0].font.color.rgb = DARK
            c.fill.solid()
            c.fill.fore_color.rgb = RGBColor(0xF4, 0xF7, 0xF8) if i % 2 else WHITE
    if note:
        nb = s.shapes.add_textbox(Inches(0.75), prs.slide_height - Inches(1.0),
                                  prs.slide_width - Inches(1.5), Inches(0.8))
        ntf = nb.text_frame; ntf.word_wrap = True
        np_ = ntf.paragraphs[0]; np_.text = note
        np_.font.size = Pt(12); np_.font.italic = True; np_.font.color.rgb = ACCENT
    return s


def build():
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)

    # 1 封面
    add_title_slide(prs, '视觉逻辑算法应用赛 · 技术方案与答辩',
                    [f'参赛队伍：{TEAM}',
                     '赛题：视觉检测 + 三轴抓取 + 智能仓储（12 库位 / 4 类缺陷）',
                     '提交物：源代码 · 竞赛视频 · 视觉识别图集 · 本 PPT · 容器镜像',
                     '技术栈：Python(OpenCV) 视觉识别 + C#/IEC61131-3 运动控制 + TCP/PROFINET'])

    # 2 任务理解
    add_bullets(prs, '一、赛题理解与得分结构', [
        '任务闭环：物料上料 → 相机拍照 → 缺陷分类 → 三轴吸取 → 放入对应列库位 → 循环 12 件',
        '四类缺陷：孔洞 / 污渍 / 划痕 / 破损（缺角）；12 库位 = 4 列 × 3 行，每列对应一类',
        '列↔类别映射已从平台程序集逆向证实：第1列孔洞 / 第2列污渍 / 第3列划痕 / 第4列破损',
        '判分规则：每库位有且只有一个正确物料，放对得绿、放错不得分，堆叠不得分',
        (1, '线下 75 分：12 件 × 4 分 = 48 分（准确性）+ 容器脱机运行 15 分 + ≤3 分钟 12 分'),
        (1, '线上 100 分：源代码 20 + 准确性 20 + 速度 20 + 视频 20 + 答辩 20'),
        '我们的策略：先保证 12/12 全对（准确性权重最高），再压缩节拍，最后做容器化与答辩呈现',
    ], note='答辩要点：先讲清"准确性 > 速度"的取舍依据，评委最关心 48 分怎么拿满。')

    # 3 系统架构
    add_bullets(prs, '二、系统架构与通讯框架', [
        '三个进程、四个端口，全部基于 TCP（真机另有 PROFINET 连伺服/远程 IO）',
        (1, '平台本体：3D 仿真，相机服务 :5001，机器服务 :50005'),
        (1, '视觉识别服务（本队开发）：PLC 服务端 :50050 + 相机客户端 :5001'),
        (1, '运动控制程序：机器客户端 :50005 + 视觉客户端 :50050'),
        '通信协议（与平台手册一致，字符串 + JSON，简单可靠）',
        (1, 'PLC → 视觉：Camera:Trigger=True'),
        (1, '视觉 → 平台相机：Camera:Start=True；相机回：4 字节大端长度 + 图像数据'),
        (1, '视觉 → PLC：Camera:Result={1..12}；错误码 -1 图像不完整 / -2 超时 / -3 通信错误 / -4 连接拒绝'),
        (1, '平台 ↔ 控制程序：Machine 对象 JSON（三轴 SpeedSetting/PositionSetting/Start ↔ '
            'SpeedFeedback/PositionFeedback/Moving/Arrived；IO MaterialFeed/SuctionEnable/…）'),
    ], note='答辩要点：画出拓扑图，强调"识别与库位分配在视觉侧、运动与安全联锁在 PLC 侧"的职责边界。')

    # 4 视觉算法
    add_bullets(prs, '三、视觉识别算法：几何归一化 + 与真机同分布训练的轻量 CNN', [
        '先弄清"缺陷图从哪来"：平台 FailureImageGenerator 生成 512×512 纹理贴到圆盘顶面（程序集逆向）',
        (1, '12 种形态、每张 1~3 个、方向固定、线宽 3/5px、空心形状带缺口——已逐行移植为 vnp_defects.py'),
        '① 几何归一化：检测圆盘 16 边形外接圆 → 反算回纹理坐标系（纹理→相机是纯缩放+平移）',
        (1, '14 组实心块质心标定 scale=2.8636，残差 0.19 px；真机 73 张还原掩码与平台纹理 IoU 均值 0.95'),
        (1, '盘内"比白底暗"（< 0.64×白底）即墨迹：相机里白 255、线 74、实心块 66，阈值取中点'),
        '② 分类：用移植的生成器在线造无限多与真机同分布的带标签样本，训练 6 层小 CNN（12 形态→4 类）',
        (1, '全局最大池化 → 一张图 1~3 个、互相重叠都不影响；不做旋转增广（方向本身是判别信息）'),
        (1, '只模拟真实存在的误差：亚像素平移/缩放、线条 ±1px 粗细、1000×1000 纹理变体'),
        '③ 部署：BN 折叠进卷积，权重 1 MB（npz），推理只用 numpy——容器依赖仍只有 OpenCV + numpy',
    ], note='答辩要点：v1 规则法的阈值在"自造随机旋转图"上调出来，真机上细笔画被磨平后互相打架（真机 69/73，'
            '平台同源合成 85%）。v2 先逆向出数据来源，再让训练分布与考试分布完全一致，这才是根治。')

    # 5 算法验证
    add_table_slide(prs, '四、算法验证（真机为主，合成为辅）',
                    ['测试集', '样本', 'v1 规则法', 'v2（本方案）'],
                    [['真机相机图（平台纹理作真值）', '73 张', '69/73（94.5%）', '73/73（100%）'],
                     ['平台落盘纹理', '59 张', '—', '59/59（形态也全对）'],
                     ['真机整轮（平台判分）', '3 轮×12 件', '最后一轮约 8/12 判绿', '12/12 ×3 轮'],
                     ['平台同源合成·相机图端到端', '480 张', '85.4%（240 张）', '100%'],
                     ['纹理域大样本', '12000 张', '—', '100%（形态也全对）'],
                     ['鲁棒性：1000 纹理 / 半分辨率相机', '240+240', '—', '100% / 100%']],
                    note='真值来自平台自己落盘的 FailureImages（文件名带形态），不是人工标注；'
                         '最小类别置信度差 0.95。单张耗时：Mac 12 ms，Windows ARM 虚拟机（x64 模拟）约 110 ms，'
                         'v1 在同一虚拟机上 2.2 s。',
                    col_widths=[4.2, 1.8, 2.6, 2.6])

    # 6 控制逻辑
    add_bullets(prs, '五、运动控制逻辑（对平台样例程序的关键改造）', [
        '问题 1：样例程序没有库位占用表 → 会重复放同一库位（违反"每库位唯一"规则，直接丢分）',
        (1, '改造：类别 → 列，列内取下一个空位；放成功才标记占用；满列按"止损"策略处理（见答辩问答）'),
        '问题 2：等待无超时 + 通讯会永久卡死（真机复现：放完第 2 件后整线停住）',
        (1, '根因：平台只在"收到指令且到位"后回一帧状态；样例接收线程遇到粘包/半包解析异常就退出，'
            '且只在指令变化时才发——丢一帧回包就再也等不到到位信号'),
        (1, '改造：JSON 按花括号分帧、解析失败只丢该帧；每 1 s 重发当前指令作心跳（幂等）；所有等待带超时'),
        '问题 3：逐轴串行移动 + 速度档只用了 2 → 节拍慢',
        (1, '改造：X/Y 平面联动先行、最后单独降 Z；速度取上限档位 5；拍照与移动重叠'),
        (1, '速度通路已从平台程序集证实：SpeedSetting → TCPServer2PLC.Deal → '
            'MoverX/Y/Z.setpara(maxSpeed)，1 世界单位=100mm，故档 2=200mm/s、档 5=500mm/s（2.5 倍）'),
        (1, '平台运动律是 smoothTime=距离/速度 + Vector3.SmoothDamp（临界阻尼，非匀速），'
            '本队据此建模而非假设匀速'),
        '安全与鲁棒：启动前连接重试（给足 30s 等其它程序就绪）；异常给出可操作提示，绝不崩栈',
    ], note='答辩要点：这三条都是"样例程序的缺陷 → 我们的修法 → 实测收益"，属于答辩加分项。')

    # 7 实测结果
    add_table_slide(prs, '六、真机实测结果（VirtualNext Platform V1.0.3，Windows 11 ARM 虚拟机）',
                    ['指标', '结果', '赛题要求', '判定'],
                    [['搬运完成', '12/12 件 × 3 轮', '12 件', '达标'],
                     ['放对列（平台纹理逐件核对）', '12/12 × 3 轮', '全部正确', '满分'],
                     ['整轮耗时（速度档 5）', '约 80~106 s', '≤180 s', '达标'],
                     ['单件节拍', '约 7~8 s（含拍照识别）', '—', '—'],
                     ['识别耗时', '约 0.2~0.4 s/张（含解码，x64 模拟）', '—', '远低于节拍'],
                     ['形态识别', '每轮 12 种形态各识别一次', '—', '与平台不放回抽取一致'],
                     ['假平台端到端', '12/12，52 s', '—', '通过']],
                    note='逐件真值用 tools/score_round.py 从平台 FailureImages 与视觉日志配对得到；'
                         '假平台已改为与真平台同源出图（同一生成器 + 同一相机几何）。',
                    col_widths=[3.6, 3.6, 2.2, 2.2])

    # 8 工程化
    add_bullets(prs, '七、工程化与部署（对应"容器脱机运行 15 分"）', [
        '交付形态：无界面视觉识别服务（官方 VisionApp 是 Tkinter 开发工具，不能用于脱机部署）',
        '容器化：Podman/Docker 通用 Containerfile，基础镜像 python:3.12-slim',
        (1, '依赖只装 opencv-python-headless + numpy，无 GUI/GTK 依赖，避免无桌面环境下的 libGL 报错'),
        (1, '全部配置走环境变量：PLC_HOST/PORT、CAM_HOST/PORT、SLOT_MAP、TIMEOUT、SAVE_DIR、OVERFLOW'),
        (1, '--network host 直连平台相机与 PLC；received_images 挂载到宿主机便于取回图集'),
        (1, 'HEALTHCHECK 容器自检（能加载识别模型才算健康）；启动即打印配置与模型版本'),
        '可复现性：训练、真机回归、合成回归、库位决策场景测试、端到端验收全部脚本化'
        '（train_cnn / tools/eval_real / tools/eval_synth / tools/test_round / e2e_test）',
        '识别图集：服务运行时自动存档每张实拍图，直接作为提交材料"视觉识别图集"',
    ], note='答辩要点：现场可演示 podman run 一条命令起服务；强调"脱机"意味着无外网、无桌面也能跑。')

    # 9 答辩要点
    add_bullets(prs, '八、答辩问答准备', [
        '为什么最后用了 CNN，而不是继续调规则？',
        (1, '规则阈值对"细笔画被缩放磨平"极敏感，真机钝角/曲线互相打架；CNN 的训练数据由平台生成器'
            '逐行移植而来，与考试分布一致，且用平台落盘纹理作真值做了真机回归（73/73）'),
        (1, '可解释性没有丢：几何归一化每一步可视化（classifier.py --dump），输出 12 种形态的概率'),
        '识别出错会怎样？会不会连锁？',
        (1, '平台每轮 12 种形态不放回抽取 → 每列恰好 3 件。已出现的形态降权；满列时找出该列里最可疑的那件，'
            '把这件放进"它真正的类别列"（那列最终会空一格），一个错点止损在 1~2 件（v1 连锁到 4 件）'),
        '同一件被重复触发怎么办？',
        (1, '墨迹指纹与本轮全部历史比对，命中就原样返回它当初分到的库位——幂等重答，不新占库位、'
            '不换列；真实平台实测过"换空位"会把同一件连环错放（10→11→12→1..4），已修复'),
        '如何保证不漏放/不重复放？',
        (1, '视觉侧按轮维护库位/形态状态，控制侧 slotUsed 二次校验；放满 12 件后控制侧拒绝重启，'
            '必须复位——复位/启动都会向视觉发 Camera:Reset=True 两侧同步清轮'),
        '时间预算是怎么分配的？',
        (1, '按平台真实运动律建模：12 件约 41 s，距 180 s 有 139 s 余量（4 倍以上），'
            '因此异常重试可以放心做，不必牺牲准确性去换速度'),
        '怎么确认速度优化的？',
        (1, '从平台程序集逆向确认了速度通路与单位（档 2=200mm/s、档 5=500mm/s），'
            '并用平台真实运动律（SmoothDamp）建模验证，而非凭经验猜'),
    ], note='每答一条都回到"准确性优先"这条主线，与评分权重一致。')

    # 10 结尾
    add_bullets(prs, '九、总结与后续计划', [
        '已完成：v2 视觉（几何归一化 + 同分布 CNN）、带约束的库位决策、控制程序通讯修复、容器化',
        '真机实测：连续 3 轮 12/12 全对，整轮约 85~106 s（速度档 5），识别约 0.1~0.4 s/张',
        '已证实（程序集逆向）：缺陷生成器、相机几何、列↔类别映射、不放回抽取、速度通路与运动律',
        '"破损"在平台上就是角形折线（angle_obtuse/right/acute），生成器里没有边缘缺角',
        '后续：用正式授权的平台录制竞赛视频；EPC1502 上构建并验证容器镜像',
        '提交清单：源代码 / 竞赛视频 / 选手视频 / 视觉识别图集 / 答辩 PPT / 容器镜像',
    ], note='收尾强调：所有结论都有脚本与日志支撑，可现场复现（tools/eval_real.py、e2e_test.py 一键验收）。')

    os.makedirs(OUT_DIR, exist_ok=True)
    out = os.path.join(OUT_DIR, '视觉逻辑算法应用赛_答辩.pptx')
    prs.save(out)
    print(f'已生成 {len(prs.slides.__iter__.__self__._sldIdLst)} 页答辩 PPT -> {out}')
    return out


if __name__ == '__main__':
    build()
