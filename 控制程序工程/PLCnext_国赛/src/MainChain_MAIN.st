
// 拍照画面延长显示
TP1(IN := Rsc_xExecute, PT := T#1.5S,Q => HMI_XS);
T2(IN:=NOT T3.Q,PT:=T#0.3S);
T3(IN:=T2.Q,PT:=T#0.3S);
IF E_Reset AND E_ESTOP THEN
    tESTOP := TRUE;
ELSIF NOT E_ESTOP THEN
    tESTOP := FALSE;
END_IF
// 模式切换
IF NOT tESTOP
THEN                // Reset everything in case Control is Off
    MODE.Initial_Active := FALSE;
    MODE.Manual_Active := FALSE;
    MODE.Auto_Active := FALSE;
    MODE.ManualSelect := FALSE;
    MODE.AutoSelect := FALSE;
    MODE.Initial_Started := FALSE;
    MODE.AutomaticStarted := FALSE;
ELSE
    IF MODE.AutoSelect AND EA_Chain.GRDS.Reached
    THEN
        MODE.Auto_Active := TRUE;
        MODE.Initial_Active := FALSE;
        MODE.Manual_Active := FALSE;
        ELSIF MODE.AutoSelect AND NOT EA_Chain.GRDS.Reached
    AND NOT MODE.Auto_Active
    THEN
        MODE.Initial_Active := TRUE;
        MODE.Manual_Active := FALSE;
        MODE.Auto_Active := FALSE;
        MODE.AutomaticStarted := FALSE;
        // [修复9] 这个分支原来没清 Initial_Started。
        //   说明：Initial_Started 是"初始化启动按钮"（AUTO_Chain_Control 里
        //   拿它做 R_TRIG 上升沿），不清它不会出错，只是切回自动模式时
        //   可能残留上一次的高电平，导致下次按启动按钮不产生上升沿。
        //   不清也能跑，这行属于"顺手修好"。
        MODE.Initial_Started := FALSE;
    ELSIF MODE.ManualSelect
    THEN
        A_gLED := FALSE;
        MODE.Auto_Active := FALSE;
        MODE.Initial_Active := FALSE;
        MODE.Manual_Active := TRUE;
        MODE.Initial_Started := FALSE;
        MODE.AutomaticStarted := FALSE;
        MODE.AutoSelect := FALSE;
    END_IF;
END_IF;
// 自动启动
 IF MODE.Start AND MODE.Auto_Active AND tESTOP
 THEN
     MODE.AutomaticStarted := TRUE;
 END_IF;
 IF NOT E_Stop THEN
     MODE.AutomaticStarted := FALSE;
 END_IF;
 RTC_S1(EN := TRUE, CDT => LocalTime);
IF LEN(LocalTime) >= 19 THEN
    strDate := LEFT(LocalTime, 10);      // YYYY-MM-DD
    strTime := RIGHT(LocalTime, 8);      // hh:mm:ss
ELSE
    strDate := '';
    strTime := LocalTime;
END_IF
/* 备选版（工程里装了 RTSysTime 库时用，把上面这几行注释掉，
   同时在 Variables.var 里补上 rtClock / sysTime / strDateTime 三个变量）：
SysTimeGet(MS := rtClock, OUT => sysTime);
strDateTime := TO_STRING(sysTime);
strDate := LEFT(strDateTime, 10);
strTime := RIGHT(strDateTime, 8);
*/
TON1(IN := E_Reset, PT := t#2.5s);
IF E_Reset THEN
    A_gLED := TON1.Q AND T2.Q;
END_IF
R_TRIG_Clear(CLK := ClearStore);
IF R_TRIG_Clear.Q OR TON1.Q THEN
    // ---- 清空：12 个库位全部置空，拉低 FULL 并发送 Camera.Reset 脉冲通知视觉同步清轮 ----
    FOR I := 1 TO 12 DO
        MatState[I] := 0;
    END_FOR
    FULL := FALSE;
    Camera.Reset := TRUE;
ELSE
    // ---- 检测：12 个位全有料才算满 ----
    FULL := TRUE;
    FOR I := 1 TO 12 DO
        IF MatState[I] = 0 THEN
            FULL := FALSE;       // 找到空位 -> 不满
            EXIT;
        END_IF
    END_FOR
END_IF
TON_CamReset(IN := Camera.Reset, PT := T#0.6S);
IF TON_CamReset.Q THEN
    Camera.Reset := FALSE;
END_IF;
