#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
adapt_pcwex.py —— 基于 J24001 -QX-VC1000-V6.0.pcwex 生成国赛适配版 PLCnext 工程。

生成：
  - J24001 -QX-VC1000-V6.0_国赛适配.pcwex
  - src/ 下对应明文 ST / VAR 源码（便于在 PLCnext Engineer 中核对或直接复制）
"""
import os
import re
import uuid
import zipfile
import xml.etree.ElementTree as ET

OUT_DIR = os.path.dirname(os.path.abspath(__file__))
_CANDIDATES = [
    os.path.join(OUT_DIR, 'J24001 -QX-VC1000-V6.0.pcwex'),
    os.path.abspath(os.path.join(OUT_DIR, '..', '..', '..', 'J24001 -QX-VC1000-V6.0.pcwex')),
    '/Users/zhengran/Documents/01-比赛/plc比赛/J24001 -QX-VC1000-V6.0.pcwex',
]
SRC_PCWEX = next((p for p in _CANDIDATES if os.path.isfile(p)), _CANDIDATES[0])
OUT_PCWEX = os.path.join(OUT_DIR, 'J24001 -QX-VC1000-V6.0_国赛适配.pcwex')
SRC_DUMP = os.path.join(OUT_DIR, 'src')

CHAIN_OLD_BLOCK_1 = """        1:  // 信号复位
        Message := Tips(0, "信号复位中");
        Camera.Start := FALSE;
        Rsc_xExecute := FALSE;
        stControlAxis[1].xStartTask := FALSE;
        stControlAxis[2].xStartTask := FALSE;
        stControlAxis[3].xStartTask := FALSE;
        DLAY := FALSE;
        Pos := 0;
        iType := 0;
        //image_result.index := 0;     // ← 这行在原稿里是注释的，而且改不了：
                                      //   image_result 是 imageClassify 的局部变量。
                                      //   真正的复位已经挪到 imageClassify 里做了（见修复10）。
        FaultCode := 0;                 // 新一轮开始，故障码清零
        A_Magnet := FALSE;
        EA_Chain.Step := EA_Chain.Step + 1;
    2:
        IF FULL THEN
            Message := Tips(0, "仓库已满，请取走并清空货架");
        ELSE
            Message := Tips(0, "请放模型");
            IF E_Detection THEN
                Pos := 0;
                iType := 0;
                EA_Chain.Step := EA_Chain.Step + 1;
            END_IF;
        END_IF;
    3:  // 开始拍照 正常下一步，错误 报警或重拍
        Message := Tips(0, "开始拍照");
        Rsc_xExecute := TRUE;
        DLAY := TRUE;
        A_gLED := TRUE;
        EA_Chain.Step := 6;
    6:
        Message := Tips(0, "等待拍照完成");
        IF Photo_Delay.Q THEN           // 延时
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    7:
        Message := Tips(0, "等待拍照结果");
        IF Camera.Data > 0 THEN
            IF Camera.Data <> 100 THEN
                iType := Camera.Data;
                EA_Chain.Step := EA_Chain.Step + 1;
            ELSE
                // [修复5] 原来这个分支是空的（注释只写了"报警 或其他处理"），
                //   结果全工程没有任何地方能跳到步40，那个"识别错误"的提示
                //   永远显示不出来。现在真正跳过去。
                FaultCode := 41;         // 41 = 识别失败
                EA_Chain.Step := 40;
            END_IF
        ELSIF T1.Q THEN                 // 8 秒还没结果 -> 重拍
            EA_Chain.Step := 1;
        END_IF
        8:  // 拍照结果处理  与 仓库空位比对
        Message := Tips(0, "分配库位");
        // 拍照结果分1-2-3-4   1放1竖列3个位置  依此类推
        // [修复4c] 原来 4 个 ELSE 分支都是直接"退回步1"。仓库满了以后
        //   会陷入"重拍 -> 还是没空位 -> 再重拍"的死循环，既刷屏又永远出不去。
        //   现在用 nNoSlot 计数，超过 3 次就报故障退出。
        CASE iType OF
            1:
                IF NOT (MatState[1] = 1) THEN
                    Pos := 1;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[2] = 2) THEN
                    Pos := 2;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[3] = 3) THEN
                    Pos := 3;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSE
                    nNoSlot := nNoSlot + 1;
                    IF nNoSlot > 3 THEN
                        FaultCode := 45;          // 45 = 库位分配失败
                        EA_Chain.Step := 40;
                    ELSE
                        EA_Chain.Step := 1;
                    END_IF
                END_IF
 2:
                IF NOT (MatState[4] = 4) THEN
                    Pos := 4;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[5] = 5) THEN
                    Pos := 5;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[6] = 6) THEN
                    Pos := 6;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSE
                    nNoSlot := nNoSlot + 1;
                    IF nNoSlot > 3 THEN
                        FaultCode := 45;
                        EA_Chain.Step := 40;
                    ELSE
                        EA_Chain.Step := 1;
                    END_IF
                END_IF
            3:
                IF NOT (MatState[7] = 7) THEN
                    Pos := 7;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[8] = 8) THEN
                    Pos := 8;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[9] = 9) THEN
                    Pos := 9;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSE
                    nNoSlot := nNoSlot + 1;
                    IF nNoSlot > 3 THEN
                        FaultCode := 45;
                        EA_Chain.Step := 40;
                    ELSE
                        EA_Chain.Step := 1;
                    END_IF
                END_IF
                 4:
                IF NOT (MatState[10] = 10) THEN
                    Pos := 10;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[11] = 11) THEN
                    Pos := 11;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSIF NOT (MatState[12] = 12) THEN
                    Pos := 12;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSE
                    nNoSlot := nNoSlot + 1;
                    IF nNoSlot > 3 THEN
                        FaultCode := 45;
                        EA_Chain.Step := 40;
                    ELSE
                        EA_Chain.Step := 1;
                    END_IF
                END_IF
            ELSE
                FaultCode := 45;
                EA_Chain.Step := 40;
        END_CASE"""

CHAIN_NEW_BLOCK_1 = """        1:  // 信号复位（国赛适配：同步清 Camera.Data / Done / Prog，防读旧帧）
        Message := Tips(0, "信号复位中");
        Camera.Start := FALSE;
        Camera.Done := FALSE;
        Camera.Data := 0;
        Camera.Prog := 0;
        Rsc_xExecute := FALSE;
        stControlAxis[1].xStartTask := FALSE;
        stControlAxis[2].xStartTask := FALSE;
        stControlAxis[3].xStartTask := FALSE;
        DLAY := FALSE;
        Pos := 0;
        iType := 0;
        FaultCode := 0;                 // 新一轮开始，故障码清零
        A_Magnet := FALSE;
        EA_Chain.Step := EA_Chain.Step + 1;
    2:
        IF FULL THEN
            Message := Tips(0, "仓库已满，请取走并清空货架");
        ELSE
            Message := Tips(0, "请放模型");
            IF E_Detection THEN
                Pos := 0;
                iType := 0;
                EA_Chain.Step := EA_Chain.Step + 1;
            END_IF;
        END_IF;
    3:  // 开始拍照（同步拉高 Rsc_xExecute 与 Camera.Start）
        Message := Tips(0, "开始拍照");
        Rsc_xExecute := TRUE;
        Camera.Start := TRUE;
        DLAY := TRUE;
        A_gLED := TRUE;
        EA_Chain.Step := 6;
    6:
        Message := Tips(0, "等待拍照完成");
        IF Photo_Delay.Q THEN           // 延时
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    7:
        Message := Tips(0, "等待拍照结果");
        IF Camera.Data > 0 THEN
            IF Camera.Data <> 100 THEN
                iType := Camera.Data;
                nCamRetry := 0;
                EA_Chain.Step := EA_Chain.Step + 1;
            ELSE
                nCamRetry := 0;
                FaultCode := 41;         // 41 = 识别失败
                EA_Chain.Step := 40;
            END_IF
        ELSIF T1.Q THEN                 // 8 秒还没结果 -> 限次重拍（防死循环）
            nCamRetry := nCamRetry + 1;
            IF nCamRetry >= nCamRetryMax THEN
                nCamRetry := 0;
                FaultCode := 41;
                EA_Chain.Step := 40;
            ELSE
                EA_Chain.Step := 1;
            END_IF;
        END_IF
    8:  // 拍照结果处理（国赛适配：支持视觉直传库位 1..12 一一对应，也支持 PLC 查 SlotDefectMap）
        Message := Tips(0, "分配库位");
        IF xDirectSlotMode THEN
            // 模式 A（国赛默认）：视觉根据赛题一一对应映射表直接下发目标库位 1..12
            IF (iType >= 1) AND (iType <= 12) THEN
                IF MatState[iType] = 0 THEN
                    Pos := iType;
                    nNoSlot := 0;
                    EA_Chain.Step := EA_Chain.Step + 1;
                ELSE
                    nNoSlot := nNoSlot + 1;
                    IF nNoSlot > 3 THEN
                        FaultCode := 45;          // 45 = 库位分配失败（目标库位已被占用）
                        EA_Chain.Step := 40;
                    ELSE
                        EA_Chain.Step := 1;
                    END_IF;
                END_IF;
            ELSE
                FaultCode := 45;
                EA_Chain.Step := 40;
            END_IF;
        ELSE
            // 模式 B：视觉下发 4-bit 缺陷掩码 1..15，由 PLC 按 SlotDefectMap[1..12] 一一查表定位
            Pos := 0;
            FOR kSlot := 1 TO 12 DO
                IF (MatState[kSlot] = 0) AND (SlotDefectMap[kSlot] = iType) THEN
                    Pos := kSlot;
                    EXIT;
                END_IF;
            END_FOR;
            IF Pos > 0 THEN
                nNoSlot := 0;
                EA_Chain.Step := EA_Chain.Step + 1;
            ELSE
                nNoSlot := nNoSlot + 1;
                IF nNoSlot > 3 THEN
                    FaultCode := 45;
                    EA_Chain.Step := 40;
                ELSE
                    EA_Chain.Step := 1;
                END_IF;
            END_IF;
        END_IF"""

CHAIN_OLD_STEP11 = """    11:
        Message := Tips(0, "X/Z轴前往等待位置");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][0]+5000, stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][0]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        EA_Chain.Step := EA_Chain.Step + 1;"""

CHAIN_NEW_STEP11 = """    11:
        Message := Tips(0, "X/Z轴前往等待位置");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][0]+5000, stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][0]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        // [修复-竞态] 只有两轴都成功接单(.Done=TRUE)才进入等待到位，防止单拍被 xAxisMoving 拒单卡死
        IF SERVO_Move_AbsX.Done AND SERVO_Move_AbsZ.Done THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF;"""

CHAIN_OLD_STEP20 = """    20: // 去仓库放料
        Message := Tips(0, "前往库位放料");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][Pos]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][Pos], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        EA_Chain.Step := EA_Chain.Step + 1;"""

CHAIN_NEW_STEP20 = """    20: // 去仓库放料
        Message := Tips(0, "前往库位放料");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][Pos]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][Pos], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        // [修复-竞态] 确保 Z/X 均成功下发后再切到步21
        IF SERVO_Move_AbsZ.Done AND SERVO_Move_AbsX.Done THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF;"""

CHAIN_OLD_INIT = "tSTEP := EA_Chain.Step;\r\nMessage := WSTRING#\"\";"
CHAIN_NEW_INIT = """IF NOT xSlotMapInit THEN
    xSlotMapInit := TRUE;
    // 默认国赛 12 库位掩码表（仅在 xDirectSlotMode=FALSE 时启用，可按比赛当天赛题表修改）
    SlotDefectMap[1] := 1;    // 缺失
    SlotDefectMap[2] := 2;    // 破损
    SlotDefectMap[3] := 4;    // 划痕
    SlotDefectMap[4] := 8;    // 脏污
    SlotDefectMap[5] := 3;    // 缺失+破损
    SlotDefectMap[6] := 5;    // 缺失+划痕
    SlotDefectMap[7] := 9;    // 缺失+脏污
    SlotDefectMap[8] := 6;    // 破损+划痕
    SlotDefectMap[9] := 10;   // 破损+脏污
    SlotDefectMap[10] := 12;  // 划痕+脏污
    SlotDefectMap[11] := 7;   // 缺失+破损+划痕
    SlotDefectMap[12] := 15;  // 缺失+破损+划痕+脏污
END_IF;
tSTEP := EA_Chain.Step;
Message := WSTRING#"";"""

CHAIN_OLD_ESTART = """        IF E_Start THEN
            A_gLED := TRUE;
            EA_Chain.Busy := TRUE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF"""
CHAIN_NEW_ESTART = """        IF E_Start THEN
            nCamRetry := 0;
            nNoSlot := 0;
            A_gLED := TRUE;
            EA_Chain.Busy := TRUE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF"""

MAIN_OLD_CLEAR = """IF R_TRIG_Clear.Q OR TON1.Q THEN
    // ---- 清空：12 个库位全部置空，并立刻把 FULL 拉低 ----
    //   说明：TON1.Q 是"复位键按住 2.5 秒"，原稿把它也当清空用
    //   （长按才生效，理论上防误触）。如果你不希望长按复位清空仓库，
    //   把上面的 "OR TON1.Q" 删掉即可。
    FOR I := 1 TO 12 DO
        MatState[I] := 0;
    END_FOR
    FULL := FALSE;"""

MAIN_NEW_CLEAR = """IF R_TRIG_Clear.Q OR TON1.Q THEN
    // ---- 清空：12 个库位全部置空，拉低 FULL 并发送 Camera.Reset 脉冲通知视觉同步清轮 ----
    FOR I := 1 TO 12 DO
        MatState[I] := 0;
    END_FOR
    FULL := FALSE;
    Camera.Reset := TRUE;"""

MAIN_ADD_TAIL = """
TON_CamReset(IN := Camera.Reset, PT := T#0.6S);
IF TON_CamReset.Q THEN
    Camera.Reset := FALSE;
END_IF;
"""

IMAGE_CLASSIFY_NEW = """IF Rsc_xExecute AND NOT xClsShotSeen THEN
    xClsShotSeen := TRUE;
    image_result.index := 0;        (* 清掉上一轮的识别结果 *)
    Camera.Data := 0;               (* 给 CHAIN 的结果也一起清掉 *)
    Camera.Prog := 0;
    chnlabel := WSTRING#"";         (* HMI 标签清空 *)
END_IF;
IF NOT Rsc_xExecute THEN
    xClsShotSeen := FALSE;          (* 复位，等下一轮 *)
END_IF;
IF image_result.index <> 0 THEN
    xClsIndex := image_result.index;   (* 原来的输入优先 *)
ELSE
    xClsIndex := Camera.Data;          (* 外部直接写 Camera.Data 时走这条 *)
END_IF;
xClsValid := TRUE;
IF xClsRangeCheckEnable AND (xClsIndex <> 100) THEN
    IF (xClsIndex < xClsValidMin) OR (xClsIndex > xClsValidMax) THEN
        xClsValid := FALSE;
    END_IF;
END_IF;
IF xClsValid AND (xClsIndex > 0) THEN
    Camera.Data := xClsIndex;
END_IF;

(* 国赛多标签缺陷显示：优先用 Camera.Prog（4-bit 掩码 1..15），否则退回 xClsIndex *)
IF (Camera.Prog >= 1) AND (Camera.Prog <= 15) THEN
    iMask := Camera.Prog;
ELSIF (xClsIndex >= 1) AND (xClsIndex <= 15) AND (xClsIndex <> 100) THEN
    iMask := xClsIndex;
ELSE
    iMask := 0;
END_IF;

IF xClsIndex = 100 THEN
    chnlabel := WSTRING#"识别失败";
ELSE
    CASE iMask OF
        1:  chnlabel := WSTRING#"缺失";
        2:  chnlabel := WSTRING#"破损";
        3:  chnlabel := WSTRING#"缺失+破损";
        4:  chnlabel := WSTRING#"划痕";
        5:  chnlabel := WSTRING#"缺失+划痕";
        6:  chnlabel := WSTRING#"破损+划痕";
        7:  chnlabel := WSTRING#"缺失+破损+划痕";
        8:  chnlabel := WSTRING#"脏污";
        9:  chnlabel := WSTRING#"缺失+脏污";
        10: chnlabel := WSTRING#"破损+脏污";
        11: chnlabel := WSTRING#"缺失+破损+脏污";
        12: chnlabel := WSTRING#"划痕+脏污";
        13: chnlabel := WSTRING#"缺失+划痕+脏污";
        14: chnlabel := WSTRING#"破损+划痕+脏污";
        15: chnlabel := WSTRING#"缺失+破损+划痕+脏污";
    ELSE
        chnlabel := WSTRING#"";        (* 无结果 / 非法结果：清空标签 *)
    END_CASE;
END_IF;
O_xClsValid := xClsValid AND (xClsIndex > 0);
O_xClsReject := (NOT xClsValid) AND (xClsIndex <> 0);
O_xClsNoResult := (xClsIndex = 0);
O_xClsIndex := xClsIndex;
O_xClsStep := tSTEP;                (* 当前流程步号，方便和 CHAIN 对时间线 *)
"""


def _norm_crlf(s):
    return s.replace('\r\n', '\n').replace('\n', '\r\n')


def adapt():
    os.makedirs(SRC_DUMP, exist_ok=True)
    with zipfile.ZipFile(SRC_PCWEX, 'r') as zin:
        entries = {name: zin.read(name) for name in zin.namelist()}

    # 1) MainChain/CHAIN.st
    p_chain = 'PROJECT/Logical%20Elements/MainChain.pou/CHAIN.st'
    chain_txt = entries[p_chain].decode('utf-8')
    assert CHAIN_OLD_INIT in chain_txt, 'CHAIN_OLD_INIT not found'
    assert _norm_crlf(CHAIN_OLD_ESTART) in chain_txt, 'CHAIN_OLD_ESTART not found'
    assert _norm_crlf(CHAIN_OLD_STEP11) in chain_txt, 'CHAIN_OLD_STEP11 not found'
    assert _norm_crlf(CHAIN_OLD_STEP20) in chain_txt, 'CHAIN_OLD_STEP20 not found'
    m_start = chain_txt.index('    1:  // 信号复位')
    m_end = chain_txt.index('9:  // 检测伺服状态')
    chain_txt = chain_txt[:m_start] + _norm_crlf(CHAIN_NEW_BLOCK_1 + '\n') + chain_txt[m_end:]
    chain_txt = chain_txt.replace(CHAIN_OLD_INIT, _norm_crlf(CHAIN_NEW_INIT), 1)
    chain_txt = chain_txt.replace(_norm_crlf(CHAIN_OLD_ESTART), _norm_crlf(CHAIN_NEW_ESTART), 1)
    chain_txt = chain_txt.replace(_norm_crlf(CHAIN_OLD_STEP11), _norm_crlf(CHAIN_NEW_STEP11), 1)
    chain_txt = chain_txt.replace(_norm_crlf(CHAIN_OLD_STEP20), _norm_crlf(CHAIN_NEW_STEP20), 1)
    entries[p_chain] = chain_txt.encode('utf-8')

    # 2) MainChain/MAIN.st
    p_main = 'PROJECT/Logical%20Elements/MainChain.pou/MAIN.st'
    main_txt = entries[p_main].decode('utf-8')
    assert _norm_crlf(MAIN_OLD_CLEAR) in main_txt, 'MAIN_OLD_CLEAR not found'
    main_txt = main_txt.replace(_norm_crlf(MAIN_OLD_CLEAR), _norm_crlf(MAIN_NEW_CLEAR), 1)
    main_txt = main_txt + _norm_crlf(MAIN_ADD_TAIL)
    entries[p_main] = main_txt.encode('utf-8')

    # 3) MainChain/Variables.var
    p_mc_var = 'PROJECT/Logical%20Elements/MainChain.pou/Variables.var'
    mc_var = entries[p_mc_var].decode('utf-8')
    grp = "a04e0da4-75a3-431c-a769-2ffcda83b779"
    new_mc_vars = "\r\n".join([
        f"    xDirectSlotMode : BOOL := TRUE {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}}; (*TRUE=视觉直传库位1..12; FALSE=查SlotDefectMap*)",
        f"    SlotDefectMap : arrInt {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}}; (*国赛1..12库位掩码映射表*)",
        f"    xSlotMapInit : BOOL {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}};",
        f"    nCamRetry : INT {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}};",
        f"    nCamRetryMax : INT := INT#3 {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}};",
        f"    kSlot : INT {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}};",
        f"    TON_CamReset : TON {{ CustomGroupReference('{grp}') }} {{Id('{uuid.uuid4()}')}};",
        "END_VAR",
    ])
    idx = mc_var.rfind("END_VAR")
    assert idx != -1
    mc_var = mc_var[:idx] + new_mc_vars + mc_var[idx + len("END_VAR"):]
    entries[p_mc_var] = mc_var.encode('utf-8')

    # 4) imageClassify/Code.st & Variables.var
    p_ic_code = 'PROJECT/Logical%20Elements/imageClassify.pou/Code.st'
    entries[p_ic_code] = _norm_crlf(IMAGE_CLASSIFY_NEW).encode('utf-8')

    p_ic_var = 'PROJECT/Logical%20Elements/imageClassify.pou/Variables.var'
    ic_var = entries[p_ic_var].decode('utf-8')
    ic_grp = "460c6b2a-6062-486b-b9cb-9b39ea267ee8"
    new_ic_vars = f"    iMask : INT {{ CustomGroupReference('{ic_grp}') }} {{Id('{uuid.uuid4()}')}};\r\nEND_VAR"
    idx2 = ic_var.rfind("END_VAR")
    assert idx2 != -1
    ic_var = ic_var[:idx2] + new_ic_vars + ic_var[idx2 + len("END_VAR"):]
    entries[p_ic_var] = ic_var.encode('utf-8')

    # 5) GlobalVariables.var & DataList.dl: 标记 Rsc_xExecute / Camera / FULL / tSTEP 为 OPC 可见
    p_gv = 'PROJECT/Hardware/CFG_333E0DCD1AE543C4A1DBCBBA23E6798C/RES_F802B6ABC8704158911FDAE804D99418/GlobalVariables.var'
    gv_txt = entries[p_gv].decode('utf-8')
    for vname in ('Rsc_xExecute', 'Camera', 'FULL', 'tSTEP'):
        gv_txt = re.sub(
            rf"({vname}\s*:\s*[^;{{]+\{{\s*CustomGroupReference\([^)]+\))(\s*\}})",
            r"\1, OPC\2",
            gv_txt,
        )
    entries[p_gv] = gv_txt.encode('utf-8')

    p_dl = 'PROJECT/Hardware/CFG_333E0DCD1AE543C4A1DBCBBA23E6798C/DataList.dl'
    dl_txt = entries[p_dl].decode('utf-8')
    for vname in ('Rsc_xExecute', 'Camera', 'FULL', 'tSTEP'):
        dl_txt = re.sub(
            rf"(<IsOpc>)False(</IsOpc>(?:(?!<Role\b).)*?<Name>{vname}</Name>)",
            r"\1True\2",
            dl_txt,
            flags=re.S,
        )
    entries[p_dl] = dl_txt.encode('utf-8')

    # 写出新 .pcwex
    with zipfile.ZipFile(OUT_PCWEX, 'w', compression=zipfile.ZIP_DEFLATED) as zout:
        for name, data in entries.items():
            zout.writestr(name, data)

    # 导出明文源码供查阅/核对
    dumps = {
        'MainChain_CHAIN.st': entries[p_chain],
        'MainChain_MAIN.st': entries[p_main],
        'MainChain_Variables.var': entries[p_mc_var],
        'imageClassify_Code.st': entries[p_ic_code],
        'imageClassify_Variables.var': entries[p_ic_var],
        'GlobalVariables.var': entries[p_gv],
    }
    for fname, content in dumps.items():
        with open(os.path.join(SRC_DUMP, fname), 'wb') as f:
            f.write(content)

    print('已生成国赛 PLCnext 工程 ->', OUT_PCWEX)
    print('已导出明文源码目录   ->', SRC_DUMP)


if __name__ == '__main__':
    adapt()
