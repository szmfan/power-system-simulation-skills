# simulink-headless-modeling 验证说明

## 1. 生成的 .m 脚本结构

```matlab
mdl = '<model_name>'; outdir = '<emit-m 所在目录或临时目录>';
if bdIsLoaded(mdl), close_system(mdl, 0); end
new_system(mdl);
set_param(mdl, 'StopTime', '...');                       % sim 字段逐项写入
add_block('simulink/Continuous/Transfer Fcn', '<mdl>/Plant', 'Position', [...], 'Numerator', '[1]', 'Denominator', '[0.5 1]');
add_block('simulink/Sinks/To Workspace', '<mdl>/ToWs_y', 'Position', [...], 'VariableName', 'y');
add_line(mdl, 'Step/1', 'Sum/1', 'autorouting', 'on');   % 用户连线
add_line(mdl, 'Plant/1', 'ToWs_y/1', 'autorouting', 'on'); % 输出采集
save_system(mdl, fullfile(outdir, [mdl '.slx']));
simOut = sim(mdl, 'ReturnWorkspaceOutputs', 'on');
v = simOut.get('y');                                     % timeseries 或 StructureWithTime
t_y = v.Time(:); y_y = reshape(double(v.Data), [], 1);
tbl = table(t_y, y_y); tbl.Properties.VariableNames = {'time','y'};
writetable(tbl, fullfile(outdir, 'outputs.csv'));
disp('SIMULINK_MODEL_OK');
set_param(mdl, 'Dirty', 'off');
close_system(mdl, 0);
```

要点：
- 块先 `add_block` 后 `add_line`；连线用 `'autorouting','on'` 字符串端点形式（块名/端口号），不使用坐标形式（坐标形式不能带 `autorouting` 参数）。
- 所有输出自动接 `To Workspace`（`VariableName = output.name`），`ReturnWorkspaceOutputs='on'` 后从 `simOut.get(name)` 取回；R2020b/R2025b 默认 `Timeseries`，脚本同时兼容 `StructureWithTime`。
- 不生成 `try/catch`，任何块参数错误都由 MATLAB 直接报出。
- 脚本无局部 `function`，可由 `matlab -batch "run('<file>')"` 直接执行。

## 2. 块与端口元数

| type | 库路径（R2020b/R2025b 通用） | 输入 | 输出 | 元数依据 |
|---|---|---|---|---|
| Step / Constant / Clock / Ramp / SineWave / Ground / Inport | `simulink/Sources/<Block>`（SineWave → `Sine Wave`；Inport → `In1`） | 0 | 1 | 固定 |
| Outport / Terminator / Scope | `simulink/Sinks/<Block>`（Outport → `Out1`） | 1 | 0 | 固定 |
| Gain | `simulink/Math Operations/Gain` | 1 | 1 | 固定 |
| Integrator / Derivative / TransferFcn / StateSpace | `simulink/Continuous/*` | 1 | 1 | 固定；TransferFcn 必填 `Numerator/Denominator` |
| Saturation | `simulink/Discontinuities/Saturation` | 1 | 1 | 固定 |
| PID | `simulink/Continuous/PID Controller` | 1 | 1 | 固定 |
| Sum | `simulink/Math Operations/Sum` | n | 1 | n = `Inputs` 串中 `+`/`-` 个数（`\|` 为端口分隔符，不计数） |
| Product | `simulink/Math Operations/Product` | n | 1 | `Inputs` 为数字字符串取整数；或 `*`/`/` 串取长度；默认 `"2"` |
| Mux | `simulink/Signal Routing/Mux` | n | 1 | `Inputs` ≥2 整数 |
| Demux | `simulink/Signal Routing/Demux` | 1 | n | `Outputs` ≥2 整数 |

## 3. 静态检查判据

| check | 判据 |
|---|---|
| `unique_block_names` | 块名唯一且匹配 `^[A-Za-z][A-Za-z0-9_]*$`（解析阶段强校验） |
| `port_arity_and_lines` | 每条线的源端口 ≤ 源块输出数、目标端口 ≤ 目标块输入数；同一目标端口只被一条线占用（解析阶段强校验，失败退出码 2） |
| `layout_no_overlap` | 用户块 `[l,t,r,b]` 矩形两两不相交（`a.l<b.r && b.l<a.r && a.t<b.b && b.t<a.b`） |
| `script_lint` | 生成脚本中无 `try/catch`、无顶层 `function`、无 `fontsize`、无 `patch(`、`plot(...'k')` 式颜色参数、含 `ReturnWorkspaceOutputs`、含 `Dirty off` 与 `close_system(mdl,0)` |
| `matlab_run`（实跑） | `matlab -batch` 退出码 0 且日志含 `SIMULINK_MODEL_OK` |
| `outputs_csv_written`（实跑） | `outputs.csv` 存在且含 `time` 与全部输出列 |
| `accept_<sig>_<metric>`（实跑） | 按 `approx`（`|v-target|≤tol`）/`lte`/`gte` 评估；指标为 `None` 判失败 |

## 4. 指标定义（outputs.csv）

- `final_value`：末尾 5% 采样点（至少 1 个）的均值；
- `peak_value`：全程最大值；
- `overshoot_pct`：`max(0, max(y_n)−1)×100`，其中 `y_n=(y−y0)/(final−y0)`（对上升/下降阶跃同式）；
- `rise_time_s`：`y_n` 从 10% 到 90% 的线性插值过零时间差；
- `settling_time_s`：最后一次离开 `|y_n−1|>2%` 之后的首个采样时刻减 `t0`（全程在带内为 0；结束仍在带外为 `null` 并判失败）。

## 5. MATLAB 实跑记录（R2025b 默认 + R2020b）

命令：

```bash
python scripts/simulink_modeling.py --case templates/case_rc_step.json \
  --out out/result.json --emit-m out/rc_step_model_build.m --run-matlab
```

环境：默认 `C:\Program Files\MATLAB\R2025b\bin\matlab.exe`（MATLAB 25.2.0.2998904 (R2025b)）；兼容旧版 `D:\Matlab 2020b\bin\matlab.exe`（R2020b）。两者均无 MATLAB MCP Server、无 Simscape 授权。`--matlab-exe` 省略时自动探测，优先 `C:/Program Files/MATLAB/` 下版本号最新者（即 R2025b）。

模板模型（`case_rc_step.json`，6 块 6 线）：
`Step(0→1) → Sum(+ −) → Kp(1) → Plant(1/(0.5s+1)) → Scope`，`Plant → Sum/2` 反馈，`Kp → Terminator`，`Plant/1 → ToWs_y`；`StopTime=3`、`ode45`、`RelTol=1e-6`。

闭环传递函数：`Y/U = Kp·G/(1+Kp·G) = 0.5/(0.25s+1)`（一阶无超调）。

| 指标 | 理论 | R2025b 实测 | R2020b 实测 | 判据 | 结论 |
|---|---|---|---|---|---|
| 终值 | 0.5 | 0.499997 | 0.499997 | 0.5±0.002 | 通过 |
| 超调 | 0 | 0.0001 % | 0.0001 % | ≤0.5 % | 通过 |
| 上升时间 10–90% | 0.25·ln9 = 0.54931 s | 0.55081 s | 0.55081 s | 0.5493±0.05 s | 通过 |
| 调节时间 ±2% | 0.25·ln50 = 0.978 s | 1.02741 s | 1.02741 s | ≤1.2 s | 通过 |

产物：`rc_step_model.slx`、`outputs.csv`（末行 `3, 0.4999969`）、`matlab.log`（`SIMULINK_MODEL_OK`）；两版本均 `executed=true, passed=true`（10/10 checks），且到小数点后 5 位的指标完全一致。
说明：实测调节时间略大于理想 0.978 s，源于 ode45 变步长输出采样与"末尾 5% 均值"作为终值的指标定义；判据留有相应余量。

## 6. 无头建模坑清单（R2025b/R2020b 实测，本技能 lint/生成器已内置规避）

| 现象 | 根因 | 本技能的处理 |
|---|---|---|
| 设参"成功"但编译报参数非法 | `try/catch` 吞异常；`set_param` 对部分非法枚举不立即报错 | 不生成 try/catch；由 MATLAB 直接报错 |
| `run('x.m')` 报未定义匿名函数名 | 脚本内局部 `function` 与同名变量/匿名函数冲突 | lint 禁止脚本内 `function` |
| 退出时 `Cannot close the model ... changed` | 退出流程自动关 dirty 模型 | 末尾 `Dirty off` + `close_system(mdl,0)`（lint 强制） |
| 坐标形式 `add_line` 报参数过多 | 坐标形式不支持 `'autorouting'` | 只用 `'Block/port'` 字符串形式 + `autorouting on` |
| 端口/块明明存在却报路径错 | 库路径与块名不一致（`Transfer Fcn`、`PID Controller`、`Sine Wave` 带空格） | `FIXED_BLOCKS` 表统一映射 |
| Mask 中 plot 带颜色参数报 "Invalid arguments" | MaskDisplay 的 plot 只接受数值 | 另一个技能 `simulink-mask-drawing` 的 lint 检查 |
| Mask 中 `text(...,'fontsize',12)` 整条不渲染 | R2020b 的 text 不支持字号（R2025b 同样按 3 参数规则校验以保持跨版本兼容） | 同上；字号只能靠块级 `FontSize` |
| 仿真输出只有 1 帧 | `update` 后停在 compiled 状态 | 不调用 `update`，直接 `sim` 新模型 |
| `sim` 结果取不到 To Workspace 变量 | 未开 `ReturnWorkspaceOutputs` | 强制 `'ReturnWorkspaceOutputs','on'` 并 `simOut.get(name)` |

## 7. 无 MATLAB 模式

`--run-matlab` 未给出或找不到 MATLAB 时：`executed=false`，`passed` 只取决于 4 项静态检查；`generated_script` 可直接交人在有 MATLAB 的机器上 `run`。此时不得声称"已仿真验证"。

## 8. 适用边界

- 仅标量单速率；不支持 Subsystem/Stateflow/Simscape/Bus/向量线；
- 块参数名正确性依赖 MATLAB 运行时；`acceptance` 仅在实跑时生效；
- 不自动布局（不调用 `arrangeSystem`），Position 由算例给出。
