//AUTO_Chain_Control1(EA_Chain := EA_Chain);
AUTO_Chain_Control1(MODE := MODE, tESTOP := E_ESTOP,EA_Chain := EA_Chain);
(*=========================Initialize===============================*)
TON_CamReady(IN := (xCamReadyCheckEnable AND MODE.Initial_Active AND MODE.Initial_Started
                     AND EA_Chain.GRDS.Step = 7), PT := xCamReadyTimeout);
// [修复-C] TON_XSafe 原来只被读 .Q、从来没被调用过（没给 IN/PT）。
//   未调用的 TON 实例 IN 恒 FALSE、.Q 恒 FALSE，所以步3 的 FaultCode := 44
//   是死代码：一旦打开 xInitXSafeCheckEnable 且 X轴 < 3400，就会永远卡在
//   "X轴位置有碰撞风险"，既不记 44 也不结束初始化。这里补上调用。
//   开关默认 FALSE 时 IN 恒 FALSE，行为与修改前完全一致。
TON_XSafe(IN := (xInitXSafeCheckEnable AND MODE.Initial_Active AND MODE.Initial_Started
                 AND EA_Chain.GRDS.Step = 3), PT := T#60S);
IF MODE.Initial_Active AND MODE.Initial_Started THEN
    CASE  EA_Chain.GRDS.Step OF
        0:
            FaultCode := 0;
            IF tESTOP THEN
                //PB := FALSE;
                stControlAxis[1].xStartTask := FALSE;
                stControlAxis[2].xStartTask := FALSE;
                stControlAxis[3].xStartTask := FALSE;
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            ELSE
                // 报警
            END_IF
        1:
            IF Axis_Ready THEN
                Axis_Reset := FALSE;
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            ELSE
                Axis_Reset := TRUE;
                Message := Tips(0, "等待伺服复位");
            END_IF
2:  // 3轴回原点
            SERVO_Move_AbsY(E_TargetPOS := ServoPos[2][0], stStatus := stStateAxis[2], AxisCtrl := stControlAxis[2]);
            IF SERVO_INPOS(ServoPos[2][0], 1, stStateAxis[2]) AND SERVO_Move_AbsY.Done
            THEN
                stControlAxis[2].xStartTask := FALSE;
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            END_IF
            Message := Tips(0, "等待伺服Y回原位");
        3:  // X轴碰撞风险检查
            // [修复10] 这一整段在原稿里是被注释掉的 —— 是原作者自己关掉的。
            //   上一版直接把它恢复了，等于改了作者的行为；而且阈值 3400
            //   只是当时的实测值，换机械就得重测。
            //   现在改成开关：xInitXSafeCheckEnable = FALSE（默认）
            //   完全回到原来的"无条件往下走"；现场实测过阈值再打开。
            IF NOT xInitXSafeCheckEnable THEN
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            ELSIF stStateAxis[1].diActualPosition >= 3400 THEN
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            ELSIF TON_XSafe.Q THEN
                FaultCode := 44;              // 44 = 初始化时X轴未到安全位
                EA_Chain.GRDS.Step := 100;    // 初始化结束（带故障码）
            ELSE
                Message := Tips(0, "X轴位置有碰撞风险\n请手动移动X轴至安全位");
            END_IF
     4:
            SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][4], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
            IF SERVO_INPOS(ServoPos[1][4], 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
            THEN
                stControlAxis[1].xStartTask := FALSE;
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            END_IF
            Message := Tips(0, "等待伺服X回原位");
        5:
            SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][2], stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
            IF SERVO_INPOS(ServoPos[3][2], 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done
            THEN
                stControlAxis[3].xStartTask := FALSE;
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            END_IF
            Message := Tips(0, "等待伺服Z回原位");
        6:  // 磁铁失电
            A_Magnet := FALSE;
            EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
        7:  // 相机通讯状态检查 及 ready信号
            // [修复11] 原稿这个 IF 后面还跟着一句无条件的 +1，两句加起来：
            //    相机没就绪 -> +1（照样往下走，这个检查等于没有）
            //    相机就绪   -> +2（把步8 仓库满检查直接跳过去）  两句都有问题。
            //   上一版把那句无条件 +1 删了，改成"就绪才前进"。可是
            //   Camera.CommOK / Camera.Ready 全工程【一个写者都没有】
            //   （相机接口还没接），打开就等于初始化永远卡在步7。
            //   现在：默认仍然"不检查"（= 原行为，一拍就过），
            //   要严格检查就把 xCamReadyCheckEnable 打开，
            //   等 xCamReadyTimeout 还是没就绪就放行并记故障码 47。
            IF Camera.CommOK AND Camera.Ready THEN
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;    // -> 步8 仓库满检查
            ELSIF NOT xCamReadyCheckEnable THEN
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;    // 原行为：不检查，直接往下走
            ELSIF TON_CamReady.Q THEN
                FaultCode := 47;                                 // 47 = 相机未就绪
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;    // 超时 -> 放行并继续
            ELSE
                Message := Tips(0, "等待相机就绪");
            END_IF
             8:  // 仓库物料状态检查
            IF NOT FULL THEN
                EA_Chain.GRDS.Step := EA_Chain.GRDS.Step + 1;
            ELSE
                FaultCode := 43;                               // 43 = 仓库已满
                Message := Tips(0, "仓库物料已满\n请手动取走并清空");
                // 报警
            END_IF
        9:
            IF E_Start = FALSE THEN
                EA_Chain.GRDS.Step := 100;
            ELSE
                Message := Tips(0, "启动按钮故障，请检查");
                // 报警
            END_IF
        100:
            EA_Chain.GRDS.Reached := TRUE;
            EA_Chain.Busy := FALSE;
            A_gLED := FALSE;
            IF FaultCode <> 0 THEN
              // [修复] 原来这里只有一句"初始化结束，但有异常"，43/44/47 到底是
                //   哪一个被压掉了，屏上根本分辨不出来（FaultCode 是 INT，没绑屏）。
                //   现在按码给具体原因，复用 HMI 已绑好的 Message，不改 HMI。
                //   码表与步40 那张表保持一致（L462-L473）。
                CASE FaultCode OF
                    43: Message := Tips(0, "初始化异常：仓库已满\n请取走物料并清空货架");
                    44: Message := Tips(0, "初始化异常：X轴未到安全位\n请手动移X轴到安全位");
                    47: Message := Tips(0, "初始化异常：相机未就绪\n请检查相机通讯");
                ELSE
                    Message := Tips(0, "初始化结束，但有异常\n请检查后启动");
                END_CASE
            ELSE
                Message := Tips(0, "初始化结束");
            END_IF
    END_CASE
END_IF
IF NOT (EA_Chain.GRDS.Reached AND MODE.Auto_Active AND MODE.AutomaticStarted)
THEN
    RETURN;
END_IF;
mDelay(IN:= EA_Chain.Step=16 OR EA_Chain.Step=25,PT:=T#0.5S);
Photo_Delay(IN:=DLAY, PT:=T#1.2S);
T1(IN:=EA_Chain.Step=7, PT:=T#8S);
TimeOut(IN := (EA_Chain.Step = tempStep) AND EA_Chain.Busy
             AND (EA_Chain.Step <> xNoTimeoutStep), PT := T#1M);
tempStep := EA_Chain.Step;
IF TimeOut.Q AND (FaultCode = 0) THEN
    stControlAxis[1].xStartTask := FALSE;
    stControlAxis[2].xStartTask := FALSE;
    stControlAxis[3].xStartTask := FALSE;
    A_Magnet := FALSE;
    EA_Chain.Busy := FALSE;
    FaultCode := 40;                      // 40 = 步骤超时
    EA_Chain.Step := 40;
END_IF
xWaitServoStep := FALSE;
CASE EA_Chain.Step OF
    10, 12, 13, 14, 15, 17, 19, 21, 22, 23, 24, 26, 27, 28:
        xWaitServoStep := TRUE;
END_CASE;
TON_ServoWait(IN := (xServoStepTimeoutEnable AND xWaitServoStep), PT := xServoStepTimeout);
IF TON_ServoWait.Q AND (FaultCode = 0) THEN
    stControlAxis[1].xStartTask := FALSE;
    stControlAxis[2].xStartTask := FALSE;
    stControlAxis[3].xStartTask := FALSE;
    EA_Chain.Busy := FALSE;
    FaultCode := 46;                      // 46 = 等待伺服到位超时
    EA_Chain.Step := 40;
END_IF
IF NOT xSlotMapInit THEN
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
Message := WSTRING#"";
CASE EA_Chain.Step OF
    0:
              // [修复] 初始化失败留下的故障码(43/44/47)要到步1 才清零，
        //   切到自动模式后 EA_Chain.Step 还是 0，这里原本一律显示"请按拍照启动按钮"，
        //   把初始化故障原因盖掉了，屏上就什么都看不到。
        //   现在 FaultCode 还有值就先显示原因；按启动进步1 会自动清零并恢复正常提示。
        //   只用 Tips(0,"文字")，复用 HMI 已经绑好的 Message，不改 HMI。
        IF FaultCode <> 0 THEN
            CASE FaultCode OF
                43: Message := Tips(0, "初始化异常：仓库已满\n请取走物料并清空货架");
                44: Message := Tips(0, "初始化异常：X轴未到安全位\n请手动移X轴到安全位");
                47: Message := Tips(0, "初始化异常：相机未就绪\n请检查相机通讯");
            ELSE
                Message := Tips(0, "初始化异常，请检查后按启动");
            END_CASE
        ELSE
            Message := Tips(0, "请按拍照启动按钮");
        END_IF
        IF E_Start THEN
            nCamRetry := 0;
            nNoSlot := 0;
            A_gLED := TRUE;
            EA_Chain.Busy := TRUE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
        1:  // 信号复位（国赛适配：同步清 Camera.Data / Done / Prog，防读旧帧）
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
        END_IF
9:  // 检测伺服状态
        Message := Tips(0, "等待伺服复位");
        IF Axis_Ready THEN
            Axis_Reset := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        ELSE
            Axis_Reset := TRUE;
        END_IF
    10: // 伺服去取件位  0为取件位
        Message := Tips(0, "等待Y轴去取料位置");
        SERVO_Move_AbsY(E_TargetPOS := ServoPos[2][0], stStatus := stStateAxis[2], AxisCtrl := stControlAxis[2]);
        IF SERVO_INPOS(ServoPos[2][0], 1, stStateAxis[2]) AND SERVO_Move_AbsY.Done
        THEN
            EA_Chain.Step := EA_Chain.Step + 1;
            stControlAxis[2].xStartTask := FALSE;
        END_IF
    11:
        Message := Tips(0, "X/Z轴前往等待位置");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][0]+5000, stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][0]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        // [修复-竞态] 只有两轴都成功接单(.Done=TRUE)才进入等待到位，防止单拍被 xAxisMoving 拒单卡死
        IF SERVO_Move_AbsX.Done AND SERVO_Move_AbsZ.Done THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF;
    12:
        Message := Tips(0, "等待X轴去等待位置");
        IF SERVO_INPOS(ServoPos[1][0]+5000, 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
        THEN
            stControlAxis[1].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
        13:
        Message := Tips(0, "等待Z轴去等待位置");
        IF SERVO_INPOS(ServoPos[3][0]+1000, 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done
        THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    14:
        Message := Tips(0, "等待X轴去取料位置");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][0], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        IF SERVO_INPOS(ServoPos[1][0], 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
        THEN
            stControlAxis[1].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    15:
        Message := Tips(0, "等待Z轴去取料位置");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][0], stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        IF SERVO_INPOS(ServoPos[3][0], 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
         16: // 吸取模型 等待1s
        Message := Tips(0, "吸取模型");
        A_Magnet := TRUE;
        IF mDelay.Q THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    17: // 取完Z轴抬高
        Message := Tips(0, "等待Z轴抬高");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][0] + 3000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        IF SERVO_INPOS(ServoPos[3][0] + 3000, 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    18: // 检测是否已经取走
        Message := Tips(0, "模型未取走");
        // [修复4b] 原来这里只等 E_Detection，人不把模型拿走就一直卡死
        //   （全局 1 分钟超时是后加的，这里再给它一个 30 秒的快速版本）。
        TON_ModelWait(IN := (EA_Chain.Step = 18), PT := T#30S);
        IF NOT E_Detection THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        ELSIF TON_ModelWait.Q THEN
            FaultCode := 42;             // 42 = 模型未取走超时
            EA_Chain.Step := 40;
        END_IF
19: // X轴移出取料区域  此偏移需实测     b值   2024/12/27 新增
        Message := Tips(0, "等待X轴去安全位置");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][0] + 5000, stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        IF SERVO_INPOS(ServoPos[1][0] + 5000, 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
        THEN
            stControlAxis[1].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;   // [修复7] 原来是写死 ":= 20"
        END_IF
    20: // 去仓库放料
        Message := Tips(0, "前往库位放料");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][Pos]+1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][Pos], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        // [修复-竞态] 确保 Z/X 均成功下发后再切到步21
        IF SERVO_Move_AbsZ.Done AND SERVO_Move_AbsX.Done THEN
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF;
    21:
        Message := Tips(0, "等待X轴到等待位");
        IF SERVO_INPOS(ServoPos[1][Pos], 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
        THEN
            stControlAxis[1].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
22:
        Message := Tips(0, "等待Z轴到等待位");
        IF SERVO_INPOS(ServoPos[3][Pos]+1000, 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done
        THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    23:
        Message := Tips(0, "等待Y轴到位");
        SERVO_Move_AbsY(E_TargetPOS := ServoPos[2][Pos], stStatus := stStateAxis[2], AxisCtrl := stControlAxis[2]);
        IF SERVO_INPOS(ServoPos[2][Pos], 1, stStateAxis[2]) AND SERVO_Move_AbsY.Done
        THEN
            stControlAxis[2].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    24:
        Message := Tips(0, "等待Z轴到位");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][Pos], stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        IF SERVO_INPOS(ServoPos[3][Pos], 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done
        THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
25:
        Message := Tips(0, "放入库位");
        A_Magnet := FALSE;
        // [修复14] 原来 MatState[Pos] := Pos 写在 IF 外面，一进步25 就标记
        //   "这个库位有货了"，而磁铁断电的 0.5 秒延时还没到。
        //   现在等延时到了再标记。
        IF mDelay.Q THEN
            MatState[Pos] := Pos;   // 放完赋值
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    26: // 伺服回原位 先Z抬高
        Message := Tips(0, "等待Z轴抬高");
        SERVO_Move_AbsZ(E_TargetPOS := ServoPos[3][Pos] + 1000, stStatus := stStateAxis[3], AxisCtrl := stControlAxis[3]);
        IF SERVO_INPOS(ServoPos[3][Pos] + 1000, 1, stStateAxis[3]) AND SERVO_Move_AbsZ.Done THEN
            stControlAxis[3].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
    27:
        Message := Tips(0, "等待Y轴回原位");
        SERVO_Move_AbsY(E_TargetPOS := ServoPos[2][0], stStatus := stStateAxis[2], AxisCtrl := stControlAxis[2]);
        IF SERVO_INPOS(ServoPos[2][0], 1, stStateAxis[2]) AND SERVO_Move_AbsY.Done
        THEN
            stControlAxis[2].xStartTask := FALSE;
            EA_Chain.Step := EA_Chain.Step + 1;
        END_IF
        28:
        Message := Tips(0, "等待X轴回原位");
        SERVO_Move_AbsX(E_TargetPOS := ServoPos[1][4], stStatus := stStateAxis[1], AxisCtrl := stControlAxis[1]);
        IF SERVO_INPOS(ServoPos[1][4], 1, stStateAxis[1]) AND SERVO_Move_AbsX.Done
        THEN
            stControlAxis[1].xStartTask := FALSE;
            EA_Chain.Step := 100;
        END_IF
         40:
        A_gLED := T2.Q;                 // 故障灯闪烁
        EA_Chain.Busy := FALSE;
        CASE FaultCode OF
            40: Message := Tips(0, "步骤超时\n请检查机械或传感器");
            41: Message := Tips(0, "识别失败\n请清空后重新运行");
            42: Message := Tips(0, "模型未取走超时\n请取走模型");
            43: Message := Tips(0, "仓库已满\n请取走并清空");
            44: Message := Tips(0, "初始化时X轴未到安全位");
            45: Message := Tips(0, "库位分配失败\n请清空货架或减少投放");
            46: Message := Tips(0, "等待伺服到位超时\n请检查机械或伺服");
            47: Message := Tips(0, "相机未就绪\n请检查相机通讯");
        ELSE
            Message := Tips(0, "流程故障\n请检查后重新启动");
    END_CASE
     // 按复位键 -> 回到步1 重新开始一轮
        IF E_Reset THEN
            FaultCode := 0;
            EA_Chain.Step := 1;
        END_IF
    100:
        Message := Tips(0, "本轮完成，等待下次拍照");
        EA_Chain.Busy := FALSE;
        EA_Chain.Step := 1;
END_CASE
