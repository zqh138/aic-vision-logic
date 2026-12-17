(* 取放控制程序 —— IEC 61131-3 ST 版
   视觉服务算好放几号库位，这边负责抓起来送过去放掉。
   要按平台填的只有 FB_TcpClient 一个（socket 各家库不一样），别的都是纯 ST。 *)

TYPE T_Pos : STRUCT
    X : REAL;  Y : REAL;  Z : REAL;      (* 0.01wu = 1mm *)
END_STRUCT END_TYPE

TYPE T_Axis : STRUCT
    SpeedSetting, PositionSetting : REAL;
    Start : BOOL;
    SpeedFeedback, PositionFeedback : REAL;
    Moving, Arrived : BOOL;
END_STRUCT END_TYPE

TYPE T_DIO : STRUCT
    SuctionEnable, SuctionDisable, MaterialFeed : BOOL;      (* 我们写的 *)
    SuctionEnabled, SuctionDisabled, MaterialInPosition, Start : BOOL;  (* 平台回的 *)
    StartPressed : BOOL;                   (* 平台画面按了开始，主程序取走后清 *)
END_STRUCT END_TYPE

TYPE T_Machine : STRUCT                    (* :50005 这台机器的全部状态 *)
    ServoX, ServoY, ServoZ : T_Axis;
    DIO : T_DIO;
END_STRUCT END_TYPE

TYPE T_Vision : STRUCT                     (* :50050 跟视觉打交道就这几个量 *)
    Trigger, ResetRequest : BOOL;          (* 置1发命令，发出去自动清回0 *)
    Result : INT;                          (* 1..12库位号，负数是出错 *)
END_STRUCT END_TYPE

(* 等一个条件，等不到就超时出来 *)
FUNCTION_BLOCK FB_StepWait
VAR_INPUT Condition : BOOL; Timeout : TIME; END_VAR
VAR_OUTPUT Done, TimedOut : BOOL; END_VAR
VAR tmr : TON; END_VAR
tmr(IN := NOT Condition, PT := Timeout);
Done := Condition;  TimedOut := tmr.Q;
END_FUNCTION_BLOCK

(* TCP 原始收发。整个程序里唯一要按平台填的地方：
   PLCnext 用 ComSockets，TwinCAT 用 TF6310，Codesys 用 SysSock，意思都一样 *)
FUNCTION_BLOCK FB_TcpClient
VAR_INPUT
    sHost : STRING;  uiPort : UINT;
    bConnect, bSend : BOOL;
    sTx : STRING;
END_VAR
VAR_OUTPUT
    bConnected, bSent, bGotData, bError : BOOL;
    sRx : STRING;                        (* 这次新收到的字节 *)
END_VAR
(* 填：连上 sHost:uiPort（bConnect 高就保持连接、断了重连）；
   bSend 上升沿把 sTx 发出去；收到的字节往 sRx 放并拉一拍 bGotData *)
END_FUNCTION_BLOCK

(* ---- 几个抠 JSON 字段的小函数（平台回包就是 JSON） ---- *)

(* "key":{...} 里面的那一段 *)
FUNCTION F_Block : STRING
VAR_INPUT sF : STRING; sK : STRING; END_VAR
VAR i, j, depth, start : INT; c : STRING; END_VAR
i := FIND(sF, CONCAT('"', sK, '":{'));
IF i = 0 THEN F_Block := ''; RETURN; END_IF
start := i + LEN(sK) + 3;  depth := 0;  j := start;
WHILE j <= LEN(sF) DO
    c := MID(sF, 1, j);
    IF c = '{' THEN depth := depth + 1;
    ELSIF c = '}' THEN depth := depth - 1;
        IF depth = 0 THEN EXIT; END_IF
    END_IF
    j := j + 1;
END_WHILE
F_Block := MID(sF, j - start, start);
END_FUNCTION

(* "key":数字 *)
FUNCTION F_Num : REAL
VAR_INPUT sF : STRING; sK : STRING; END_VAR
VAR i, j : INT; c : STRING; END_VAR
i := FIND(sF, CONCAT('"', sK, '":'));
IF i = 0 THEN F_Num := 0.0; RETURN; END_IF
i := i + LEN(sK) + 3;  j := i;
WHILE j <= LEN(sF) DO
    c := MID(sF, 1, j);
    IF c = ',' OR c = '}' OR c = ' ' THEN EXIT; END_IF
    j := j + 1;
END_WHILE
F_Num := STRING_TO_REAL(MID(sF, j - i, i));
END_FUNCTION

(* "key":true/false *)
FUNCTION F_Bool : BOOL
VAR_INPUT sF : STRING; sK : STRING; END_VAR
VAR i : INT; END_VAR
i := FIND(sF, CONCAT('"', sK, '":'));
F_Bool := i > 0 AND MID(sF, 1, i + LEN(sK) + 3) = 't';
END_FUNCTION

FUNCTION F_AxisJson : STRING
VAR_INPUT sN : STRING; A : T_Axis; END_VAR
F_AxisJson := CONCAT('"', sN, '":{"SpeedSetting":', REAL_TO_STRING(A.SpeedSetting),
    ',"PositionSetting":', REAL_TO_STRING(A.PositionSetting),
    ',"Start":', SEL(A.Start, 'false', 'true'), '}');
END_FUNCTION

(* 机器链路：拼指令发出去，把回包解出来填到 M 里。
   平台不会主动推状态，指令没变也得每秒催一帧（重发没有副作用）。 *)
FUNCTION_BLOCK FB_MachineLink
VAR_INPUT stHost : STRING; uiPort : UINT; END_VAR
VAR_IN_OUT M : T_Machine; END_VAR
VAR_OUTPUT bConnected : BOOL; END_VAR
VAR
    fbTcp : FB_TcpClient;
    sCur, sLast, sPend, sAx, sD, sF : STRING;
    tmrBeat : TON;
    j, depth, start, consumed : INT;  c : STRING;  inStr : BOOL;
    bRxStart, lastRxStart : BOOL;
END_VAR

sCur := CONCAT('{',
    F_AxisJson('ServoX', M.ServoX), ',',
    F_AxisJson('ServoY', M.ServoY), ',',
    F_AxisJson('ServoZ', M.ServoZ),
    ',"DIO":{"SuctionEnable":',  SEL(M.DIO.SuctionEnable, 'false', 'true'),
    ',"SuctionDisable":',        SEL(M.DIO.SuctionDisable, 'false', 'true'),
    ',"MaterialFeed":',          SEL(M.DIO.MaterialFeed, 'false', 'true'),
    ',"Start":',                 SEL(M.DIO.Start, 'false', 'true'), '}}');

tmrBeat(IN := NOT tmrBeat.Q, PT := T#1s);
fbTcp(sHost := stHost, uiPort := uiPort, bConnect := TRUE,
      sTx := sCur, bSend := (sCur <> sLast) OR tmrBeat.Q);
IF fbTcp.bSent THEN sLast := sCur; END_IF

IF fbTcp.bGotData THEN
    sPend := CONCAT(sPend, fbTcp.sRx);
    (* 数花括号切完整的一帧，拆半的先攒着 *)
    depth := 0; start := 0; consumed := 0; inStr := FALSE;
    FOR j := 1 TO LEN(sPend) DO
        c := MID(sPend, 1, j);
        IF inStr THEN
            IF c = '\' THEN j := j + 1; ELSIF c = '"' THEN inStr := FALSE; END_IF
        ELSIF c = '"' THEN inStr := TRUE;
        ELSIF c = '{' THEN IF depth = 0 THEN start := j; END_IF depth := depth + 1;
        ELSIF c = '}' AND depth > 0 THEN depth := depth - 1;
            IF depth = 0 THEN
                sF := MID(sPend, j - start + 1, start);  consumed := j;
                sAx := F_Block(sF, 'ServoX');
                M.ServoX.PositionFeedback := F_Num(sAx, 'PositionFeedback');
                M.ServoX.Arrived := F_Bool(sAx, 'Arrived');
                M.ServoX.Moving  := F_Bool(sAx, 'Moving');
                sAx := F_Block(sF, 'ServoY');
                M.ServoY.PositionFeedback := F_Num(sAx, 'PositionFeedback');
                M.ServoY.Arrived := F_Bool(sAx, 'Arrived');
                M.ServoY.Moving  := F_Bool(sAx, 'Moving');
                sAx := F_Block(sF, 'ServoZ');
                M.ServoZ.PositionFeedback := F_Num(sAx, 'PositionFeedback');
                M.ServoZ.Arrived := F_Bool(sAx, 'Arrived');
                M.ServoZ.Moving  := F_Bool(sAx, 'Moving');
                sD := F_Block(sF, 'DIO');
                M.DIO.SuctionEnabled     := F_Bool(sD, 'SuctionEnabled');
                M.DIO.SuctionDisabled    := F_Bool(sD, 'SuctionDisabled');
                M.DIO.MaterialInPosition := F_Bool(sD, 'MaterialInPosition');
                (* Start 是电平：平台按着就一直回 true，只认上升沿，按一下算一次 *)
                bRxStart := F_Bool(sD, 'Start');
                IF bRxStart AND NOT lastRxStart THEN M.DIO.StartPressed := TRUE; END_IF
                lastRxStart := bRxStart;
            END_IF
        END_IF
    END_FOR
    IF consumed > 0 THEN sPend := DELETE(sPend, consumed, 1); END_IF
    IF LEN(sPend) > 1048576 THEN sPend := ''; END_IF   (* 兜底，别让缓存无限涨 *)
END_IF
bConnected := fbTcp.bConnected;
END_FUNCTION_BLOCK

(* 视觉链路：Trigger 发拍照命令，ResetRequest 发清轮命令，回来的是 Result=几号 *)
FUNCTION_BLOCK FB_VisionLink
VAR_INPUT stHost : STRING; uiPort : UINT; END_VAR
VAR_IN_OUT V : T_Vision; END_VAR
VAR_OUTPUT bConnected : BOOL; END_VAR
VAR fbTcp : FB_TcpClient; rT, rR : R_TRIG; i : INT; END_VAR

rT(CLK := V.Trigger);  rR(CLK := V.ResetRequest);
fbTcp(sHost := stHost, uiPort := uiPort, bConnect := TRUE,
      bSend := rT.Q OR rR.Q,
      sTx := SEL(rR.Q, 'Camera:Trigger=True', 'Camera:Reset=True'));
IF fbTcp.bSent THEN V.Trigger := FALSE; V.ResetRequest := FALSE; END_IF

IF fbTcp.bGotData THEN
    i := FIND(fbTcp.sRx, 'Result=');
    IF i > 0 THEN
        V.Result := STRING_TO_INT(MID(fbTcp.sRx, LEN(fbTcp.sRx) - i - 6, i + 7));
    END_IF
END_IF
bConnected := fbTcp.bConnected;
END_FUNCTION_BLOCK

(* 去某个库位：先把 Z 抬起来，走 XY，到位了再降下去
   （不抬的话会带着件从货架上面擦过去） *)
FUNCTION_BLOCK FB_MoveToSlot
VAR_INPUT Execute : BOOL; Target : T_Pos; END_VAR
VAR_IN_OUT M : T_Machine; END_VAR
VAR_OUTPUT Done, Busy : BOOL; END_VAR
VAR iPhase : INT; rEx : R_TRIG; END_VAR

rEx(CLK := Execute);
IF rEx.Q THEN iPhase := 0; Busy := TRUE; Done := FALSE; END_IF
IF NOT Busy THEN RETURN; END_IF

CASE iPhase OF
0:  M.ServoZ.PositionSetting := 48.0;  M.ServoZ.Start := TRUE;
    IF M.ServoZ.Arrived AND ABS(M.ServoZ.PositionFeedback - 48.0) < 0.5
    THEN iPhase := 1; END_IF
1:  M.ServoX.PositionSetting := Target.X;  M.ServoX.Start := TRUE;
    M.ServoY.PositionSetting := Target.Y;  M.ServoY.Start := TRUE;
    IF M.ServoX.Arrived AND M.ServoY.Arrived
       AND ABS(M.ServoX.PositionFeedback - Target.X) < 0.5
       AND ABS(M.ServoY.PositionFeedback - Target.Y) < 0.5
    THEN iPhase := 2; END_IF
2:  M.ServoZ.PositionSetting := Target.Z;  M.ServoZ.Start := TRUE;
    IF M.ServoZ.Arrived AND ABS(M.ServoZ.PositionFeedback - Target.Z) < 0.5
    THEN Busy := FALSE; Done := TRUE; END_IF
END_CASE
END_FUNCTION_BLOCK

(* 三个轴一起下目标位 *)
FUNCTION F_Move : BOOL
VAR_IN_OUT M : T_Machine; END_VAR
VAR_INPUT P : T_Pos; END_VAR
M.ServoX.PositionSetting := P.X;  M.ServoX.Start := TRUE;
M.ServoY.PositionSetting := P.Y;  M.ServoY.Start := TRUE;
M.ServoZ.PositionSetting := P.Z;  M.ServoZ.Start := TRUE;
F_Move := TRUE;
END_FUNCTION

FUNCTION F_Arrived : BOOL
VAR_INPUT M : T_Machine; P : T_Pos; END_VAR
F_Arrived := M.ServoX.Arrived AND M.ServoY.Arrived AND M.ServoZ.Arrived
    AND ABS(M.ServoX.PositionFeedback - P.X) < 0.5
    AND ABS(M.ServoY.PositionFeedback - P.Y) < 0.5
    AND ABS(M.ServoZ.PositionFeedback - P.Z) < 0.5;
END_FUNCTION

(* ==================== 主程序 ==================== *)
PROGRAM PRG_PickAndPlace
VAR
    fbMachine : FB_MachineLink;
    fbVision  : FB_VisionLink;
    M : T_Machine;
    V : T_Vision;

    (* 点位：等待位 / 抓取上方 / 抓取位 / 12个库位（列优先 1-3,4-6,7-9,10-12） *)
    WaitingPos : T_Pos := (X:=0,   Y:=240, Z:=48);
    GripAbove  : T_Pos := (X:=266, Y:=240, Z:=48);
    GripPos    : T_Pos := (X:=266, Y:=283, Z:=48);
    aSlotPos   : ARRAY[1..12] OF T_Pos := [
        (X:=19, Y:=30, Z:=184), (X:=19, Y:=150, Z:=184), (X:=19, Y:=270, Z:=184),
        (X:=84, Y:=30, Z:=184), (X:=84, Y:=150, Z:=184), (X:=84, Y:=270, Z:=184),
        (X:=149,Y:=30, Z:=184), (X:=149,Y:=150, Z:=184), (X:=149,Y:=270, Z:=184),
        (X:=214,Y:=30, Z:=184), (X:=214,Y:=150, Z:=184), (X:=214,Y:=270, Z:=184)];

    iStep : INT := 0;
    isRunning, startSignal, stopSignal, resetSignal : BOOL;
    slotUsed : ARRAY[1..12] OF BOOL;     (* 放过了就标上，不许一件位放两件 *)
    placedCount, lastResult, i : INT;

    fbWaitMove, fbWaitFeed, fbWaitVis, fbWaitSuck, fbWaitRel, fbWaitPlace : FB_StepWait;
    fbMoveSlot : FB_MoveToSlot;
    rReset : R_TRIG;
END_VAR

(* 两条链路每个周期都跑一下，数据直接在 M、V 里更新 *)
fbMachine(stHost := '127.0.0.1', uiPort := 50005, M := M);
fbVision (stHost := '127.0.0.1', uiPort := 50050, V := V);

(* 启动：面板按钮或平台的"开始"都行；12件放满了就先复位再说 *)
(* 平台重置不会通知我们，所以一轮放满后再按开始就当新一轮 *)
IF M.DIO.StartPressed AND NOT isRunning AND placedCount >= 12 THEN
    FOR i := 1 TO 12 DO slotUsed[i] := FALSE; END_FOR
    placedCount := 0;  iStep := 0;  V.ResetRequest := TRUE;
END_IF
IF (startSignal OR M.DIO.StartPressed) AND NOT isRunning AND placedCount < 12 THEN
    isRunning := TRUE;  M.DIO.Start := TRUE;
    M.ServoX.SpeedSetting := 5;
    M.ServoY.SpeedSetting := 5;
    M.ServoZ.SpeedSetting := 5;
END_IF
M.DIO.StartPressed := FALSE;
IF stopSignal THEN isRunning := FALSE;  M.DIO.Start := FALSE; END_IF

(* 复位：自己清表清计数，同时让视觉那边也清轮 *)
rReset(CLK := resetSignal);
IF rReset.Q AND NOT isRunning THEN
    V.Trigger := FALSE;  V.Result := 0;  V.ResetRequest := TRUE;
    M.DIO.MaterialFeed := FALSE;  M.DIO.SuctionEnable := FALSE;
    F_Move(M, WaitingPos);
    FOR i := 1 TO 12 DO slotUsed[i] := FALSE; END_FOR
    placedCount := 0;  iStep := 0;
END_IF

IF NOT isRunning THEN RETURN; END_IF

CASE iStep OF

0:  (* 先回等待位，然后下料 *)
    IF placedCount >= 12 THEN
        isRunning := FALSE;  M.DIO.Start := FALSE;
    ELSE
        F_Move(M, WaitingPos);
        fbWaitMove(Condition := F_Arrived(M, WaitingPos), Timeout := T#8s);
        IF fbWaitMove.Done OR fbWaitMove.TimedOut THEN
            M.DIO.MaterialFeed := TRUE;
            iStep := 1;
        END_IF
    END_IF

1:  (* 等料到位。MaterialFeed 是电平的，到位就得马上关 *)
    fbWaitFeed(Condition := M.DIO.MaterialInPosition, Timeout := T#6s);
    IF fbWaitFeed.Done THEN
        M.DIO.MaterialFeed := FALSE;  iStep := 2;
    ELSIF fbWaitFeed.TimedOut THEN
        M.DIO.MaterialFeed := FALSE;  iStep := 0;
    END_IF

2:  (* 叫视觉拍照。结果先清0，不然下面 <>0 直接当有新结果了 *)
    V.Result := 0;  V.Trigger := TRUE;  iStep := 3;

3:  (* 等视觉回库位号 *)
    fbWaitVis(Condition := V.Result <> 0, Timeout := T#20s);
    IF fbWaitVis.Done THEN
        lastResult := V.Result;
        (* 负数是出错码；库位已经有件也不能再往里堆 *)
        IF lastResult < 1 OR lastResult > 12 OR slotUsed[lastResult] THEN
            iStep := 0;
        ELSE
            iStep := 4;
        END_IF
    ELSIF fbWaitVis.TimedOut THEN
        V.Trigger := FALSE;  iStep := 0;
    END_IF

4:  (* 到抓取位上方 *)
    F_Move(M, GripAbove);
    fbWaitMove(Condition := F_Arrived(M, GripAbove), Timeout := T#8s);
    IF fbWaitMove.Done OR fbWaitMove.TimedOut THEN iStep := 5; END_IF

5:  (* 下去抓 *)
    M.ServoZ.PositionSetting := GripPos.Z;  M.ServoZ.Start := TRUE;
    fbWaitMove(Condition := F_Arrived(M, GripPos), Timeout := T#6s);
    IF fbWaitMove.Done OR fbWaitMove.TimedOut THEN iStep := 6; END_IF

6:  (* 吸 *)
    M.DIO.SuctionEnable := TRUE;
    fbWaitSuck(Condition := M.DIO.SuctionEnabled, Timeout := T#5s);
    IF fbWaitSuck.Done OR fbWaitSuck.TimedOut THEN iStep := 7; END_IF

7:  (* 抬起来 *)
    M.ServoZ.PositionSetting := GripAbove.Z;  M.ServoZ.Start := TRUE;
    fbWaitMove(Condition := F_Arrived(M, GripAbove), Timeout := T#6s);
    IF fbWaitMove.Done OR fbWaitMove.TimedOut THEN iStep := 8; END_IF

8:  (* 送到库位放掉，标上这个位有件了 *)
    fbMoveSlot(Execute := TRUE, Target := aSlotPos[lastResult], M := M);
    fbWaitPlace(Condition := fbMoveSlot.Done, Timeout := T#10s);
    IF fbWaitPlace.Done THEN
        IF NOT M.DIO.SuctionEnabled THEN
            iStep := 0;  (* 吸盘上没东西了，多半是中途被重置，别记占用 *)
        ELSE
            M.DIO.SuctionEnable := FALSE;
            fbWaitRel(Condition := NOT M.DIO.SuctionEnabled, Timeout := T#4s);
            IF fbWaitRel.Done OR fbWaitRel.TimedOut THEN
                slotUsed[lastResult] := TRUE;
                placedCount := placedCount + 1;
                iStep := 0;
            END_IF
        END_IF
    ELSIF fbWaitPlace.TimedOut THEN
        iStep := 0;
    END_IF

END_CASE
END_PROGRAM
