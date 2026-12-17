IF Rsc_xExecute AND NOT xClsShotSeen THEN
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
