---
name: simulink-headless-modeling
version: 1.1.0
display_name: Simulink 无头建模与仿真
display_name_en: Simulink Headless Modeling
description: "用算例 JSON 描述 Simulink 模型（块表+连线表+输出+验收判据），生成不依赖 MATLAB MCP Server 的 .m 建模脚本，做端口元数/重名/重叠/注入/脚本 lint 静态校验，并在本机有 MATLAB 时以 matlab -batch 无头建模、仿真、导出 CSV 并自动验收。面向 MATLAB R2025b（本机默认）与 R2020b 等版本，在无 MATLAB MCP Server、Simscape Electrical 不可用时用纯 Simulink 信号级块搭建控制/电路/电力环节模型。当用户需要 Simulink 建模、自动搭模型、无头批量跑仿真、生成 .slx、step 响应验收、R2025b/R2020b 兼容的 Simulink 脚本时使用。Headless Simulink model generation (JSON spec -> .m script -> static lint -> optional matlab -batch run with acceptance checks), no MCP server required."
description_zh: "用算例 JSON 描述 Simulink 模型（块表+连线表+输出+验收判据），生成不依赖 MATLAB MCP Server 的 .m 建模脚本，做端口元数/重名/重叠/注入/脚本 lint 静态校验，并在本机有 MATLAB 时以 matlab -batch 无头建模、仿真、导出 CSV 并自动验收。面向 MATLAB R2025b（默认）/R2020b 等版本场景。"
description_en: "Headless Simulink modeling from a JSON model spec: validates block/line arity, generates a self-contained MATLAB script (new_system/add_block/add_line/save_system/sim/writetable), lints it for known R2020b/R2025b pitfalls, and optionally runs matlab -batch to build .slx, export outputs.csv and evaluate acceptance metrics."
category: simulink-simulation
tags: [Simulink, 无头建模, matlab-batch, R2025b, R2020b, 自动建模, 阶跃响应, 验收判据, Simulink仿真]
author: szmfan
agent_created: true
---

# Simulink 无头建模与仿真（simulink-headless-modeling）

## 用途

把"要搭的 Simulink 模型"从图形界面操作变成一份可评审、可版本管理的 JSON 规格，然后：

1. **校验规格**：块类型/端口元数（Step 0入1出、Sum 按 `Inputs` 串、TransferFcn 1入1出…）、重名、连线端口范围、布局重叠、参数注入字符；
2. **生成 .m**：`new_system → set_param → add_block → add_line('autorouting','on') → save_system → sim(...,'ReturnWorkspaceOutputs','on') → writetable(outputs.csv)`，自动为每个输出追加 `To Workspace` 块并汇总成一张 CSV；
3. **静态 lint**：禁止 `try/catch` 吞异常、禁止脚本内局部 `function`、禁止掩膜 `fontsize`、必须 `Dirty off + close_system` 收尾；
4. **可选实跑**：`--run-matlab` 时自动定位本机 MATLAB，用 `matlab -batch "run('x.m')" -logfile` 无头执行，读 `outputs.csv` 算阶跃指标并按 `acceptance` 判定。
   无 MATLAB 时仍交付完整可运行的 .m 与静态校验结果（`executed=false`），不谎称已实机验证。

设计面向 **R2025b（当前默认）与 R2020b**：不依赖 MATLAB MCP Server 与 R2023a+ 新 API，只用经典函数（new_system/add_block/add_line/sim），因此跨版本通用；Simscape Electrical 不可用时用纯 Simulink 信号级块（传递函数/积分器/增益/求和）等效电路或控制环节。

## 适用场景

**适合：**
- 用脚本/JSON 规格无头搭建控制回路、RC/RL/RLC 等效传递函数、PID 闭环等 .slx 模型；
- 服务器/命令行批量生成并仿真模型（R2025b 默认、兼容 R2020b，`matlab -batch`），导出统一格式的 `outputs.csv`；
- 给模型设置数值验收判据（终值、超调、上升时间、调节时间）并自动判定；
- 已有模型结构（块表）但不想手点 GUI 的复现场景。

**不适合：**
- 已有 `.slx` 的增量修改/读取（需要 `Simulink.Agentic Toolkit`/MCP 或人工，本技能是"从规格新建"）；
- 子系统/Stateflow/Simscape 物理网络/Bus/向量信号/多速率（当前仅标量单速率模型）；
- 块参数语义校验（例如 `Gain` 写成不存在的参数名只在 MATLAB 运行时报错；静态阶段只校验参数名/值语法）；
- 需要自动布局优化的复杂大模型（Position 需在算例中给出）。

## 输入输出

### 输入（算例 JSON，模型规格）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `meta.name` | string | 否 | 算例名 |
| `meta.model_name` | string | 是 | 模型名（≥3 字符 MATLAB 标识符，文件名 `<model_name>.slx`） |
| `meta.notes` | string | 否 | 说明/解析基准 |
| `blocks[].type` | string | 是 | 块类型，见下方支持表 |
| `blocks[].name` | string | 是 | 块名（`[A-Za-z][A-Za-z0-9_]*`，全局唯一，无 `/`） |
| `blocks[].position` | `[l,t,r,b]` | 是 | 画布位置（像素），要求 `r>l, b>t`，用户块矩形不得重叠 |
| `blocks[].params` | object | 否 | 块参数（名=`[A-Za-z]\w*`；值为数字或字符串；值里禁止 `; 换行 %`） |
| `lines[]` | `["Src/port","Dst/port"]` | 是 | 连线；端口号为 1 起整数，源/目标端口必须在元数范围内，同一输入端口不可被两条线占用 |
| `sim` | object | 否 | 模型配置：`StopTime`（默认 `"10"`）、`StartTime`、`Solver`、`SolverType`、`MaxStep`、`RelTol`、`AbsTol`、`FixedStep` |
| `outputs[]` | `{name, block, port}` | 是（≥1） | 采集的输出信号；脚本自动加 `To Workspace` 块（`VariableName=name`），CSV 列 `time,<name>…` |
| `acceptance[]` | `{metric, signal, op, value, tol?}` | 否 | 实跑后的验收判据；`metric ∈ {final_value, peak_value, overshoot_pct, rise_time_s, settling_time_s}`；`op ∈ {approx(需 tol), lte, gte}` |

**支持的块与端口元数**：

| type | 库路径（R2020b/R2025b 通用） | 输入×输出 | 备注 |
|---|---|---|---|
| Step / Constant / Clock / Ramp / SineWave / Ground / Inport | `simulink/Sources/*` | 0×1 | 源 |
| Outport / Terminator / Scope | `simulink/Sinks/*` | 1×0 | 汇 |
| Gain / Integrator / Derivative / TransferFcn / StateSpace / Saturation / PID | 对应 `simulink/Math Operations\|Continuous\|Discontinuities` | 1×1 | TransferFcn 必须给 `Numerator`、`Denominator` |
| Sum | `simulink/Math Operations/Sum` | n×1 | n = `Inputs` 串里 `+`/`-` 个数（默认 `++`→2） |
| Product | `simulink/Math Operations/Product` | n×1 | `Inputs` 为数字或 `*`/`/` 串（默认 `"2"`） |
| Mux / Demux | `simulink/Signal Routing/*` | n×1 / 1×n | `Inputs`/`Outputs` 为 ≥2 整数 |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `model_name`, `script_file`, `generated_script` | 模型名、生成 .m 路径与全文 |
| `block_count`, `line_count`, `outputs` | 规模与输出信号名 |
| `executed` | 是否实际调用了 MATLAB |
| `checks[]` | 静态：`unique_block_names`、`port_arity_and_lines`、`layout_no_overlap`、`script_lint`；实跑追加：`matlab_run`、`outputs_csv_written`、`accept_<signal>_<metric>` |
| `matlab` | 实跑时的 `exe, returncode, marker, error_lines, log_tail` |
| `metrics` | 实跑时每个信号的 `final_value, peak_value, overshoot_pct, rise_time_s, settling_time_s, initial_value` |
| `passed` | 全部 `checks` 通过 |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 规格 JSON / 结果 JSON |
| `--emit-m <path>` | CLI | 临时目录 | 把生成的 .m 落盘（.slx、outputs.csv、matlab.log 写到同目录） |
| `--run-matlab` | CLI | 关 | 调用 MATLAB 实跑；未找到 MATLAB 时 `matlab_available` 判失败 |
| `--matlab-exe` | CLI | 自动探测 | 显式指定 `matlab.exe`；也读环境变量 `MATLAB_EXE`，再查 PATH，再查 `C:/Program Files/MATLAB/*/bin/matlab.exe`（版本号倒序，默认取最新，如 R2025b），最后退回 `D:/Matlab 2020b/bin/matlab.exe` |
| `--timeout` | CLI | 420 s | MATLAB 超时（冷启动常 30~90 s） |
| `--selftest` | CLI | — | 内置自检 |
| `sim.*` | 算例 | `StopTime=10` | 写入 `set_param(mdl, ...)` |
| `acceptance[]` | 算例 | 空 | 实跑后逐条评估；无 MATLAB 时不评估、也不阻塞 `passed` |

## 工作流程

1. 解析规格：块类型/名字/位置/参数 → 端口元数；校验连线、端口占用、输出；非法输入退出码 2。
2. 生成 .m（New model → blocks → 自动 To Workspace → lines → save → sim → 提取 timeseries → CSV → `SIMULINK_MODEL_OK` → Dirty off/close）。
3. 静态检查：布局重叠、脚本 lint（try/catch、局部 function、fontsize、patch、Dirty/close 收尾、ReturnWorkspaceOutputs）。
4. `--run-matlab`：定位 MATLAB → `matlab -batch "run('<m>')" -logfile matlab.log` → 解析日志与退出码 → 读 `outputs.csv` → 计算指标 → 评估 `acceptance`。
5. 输出结果 JSON；退出码 0 通过 / 1 校验或验收失败 / 2 输入错误。

```bash
# 仅静态校验（无 MATLAB 也可）
python scripts/simulink_modeling.py --case templates/case_rc_step.json --out result.json --emit-m out/rc_build.m
# 实跑（本机默认 R2025b 已验证；R2020b 同样通过）
python scripts/simulink_modeling.py --case templates/case_rc_step.json --out result.json --emit-m out/rc_build.m --run-matlab
```

## 验证方式

1. **内置自检**（`python scripts/simulink_modeling.py --selftest`，7 项全过）：

   | 自检项 | 判据 |
   |---|---|
   | `spec_to_script_generation` | 闭环一阶规格生成脚本含 `add_block('simulink/Continuous/Transfer Fcn'`、反馈线 `add_line(mdl, 'Plant/1', 'Sum/2', ...)`、To Workspace、`ReturnWorkspaceOutputs`、`Dirty off` |
   | `port_arity_rejection` | 连线引用 `Plant/2`（TransferFcn 只有 1 个输出）→ 报"端口号超出范围" |
   | `param_injection_rejection` | 参数值含 `; system('calc')` → 报"含非法字符" |
   | `overlap_detection` | 两个块 Position 重叠 → `layout_no_overlap` 判失败 |
   | `lint_negative_cases` | 含局部 function/try-catch/fontsize/plot 颜色参数的脚本 → lint 报 ≥4 条 |
   | `matlab_command_and_log_parse` | 生成的 `matlab -batch run('…') -logfile …` 命令格式正确；日志解析出 `SIMULINK_MODEL_OK` 与"错误使用"行 |
   | `acceptance_evaluation` | 三条验收判据中 `approx`/`lte` 通过、超限的 `lte` 失败 |

2. **模板实机验证（默认 MATLAB R2025b，`C:\Program Files\MATLAB\R2025b\bin\matlab.exe`；兼容 R2020b，`D:\Matlab 2020b\bin\matlab.exe`）**：`templates/case_rc_step.json`（6 块 6 线，RC 对象 `1/(0.5s+1)` + Kp=1 比例反馈，闭环 `0.5/(0.25s+1)`，StopTime 3 s，ode45）：

   | 指标 | 理论值（闭环 `0.5/(0.25s+1)`） | 实测（Simulink→CSV） | 验收判据 |
   |---|---|---|---|
   | 终值 | 0.5 | 0.499997 | approx 0.5 ±0.002 |
   | 超调 | 0 % | 0.0001 % | ≤ 0.5 % |
   | 上升时间 10–90% | 0.25·ln9 = 0.5493 s | 0.55081 s | approx 0.5493 ±0.05 s |
   | 调节时间 ±2% | 0.25·ln50 = 0.978 s | 1.02741 s | ≤ 1.2 s |

   实跑记录：R2025b（25.2.0.2998904）与 R2020b 均 `matlab_run` returncode=0、日志 `SIMULINK_MODEL_OK`、生成 `rc_step_model.slx` 与 `outputs.csv`，`executed=true, passed=true`；两版本指标到小数点后 5 位完全一致（终值 0.499997、超调 0.0001%、上升 0.55081 s、调节 1.02741 s）。未装 MATLAB 的机器上该模板只走静态校验（`passed=true, executed=false`）。

3. **公式、判据与版本坑清单（R2025b/R2020b 实测）**见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, csv, json, math, os, re, shutil, subprocess, sys, tempfile, pathlib`）。
- MATLAB/Simulink **可选**：仅 `--run-matlab` 时需要（R2025b 与 R2020b 实测通过；R2016b+ 理论上可用，未逐一验证）；无需 MATLAB MCP Server、无需 Simscape/Simscape Electrical 授权。

## 常见陷阱

- **反馈线别把极性接反**：`Sum` 的 `Inputs` 用 `"+-"` 时端口 1 为正、端口 2 为负；闭环直流增益 = `Kp·G(0)/(1+Kp·G(0))`（模板 Kp=1 所以终值是 0.5 不是 1）。
- **参数值是 MATLAB 表达式字符串**：`Denominator: "[0.5 1]"`、`Gain: "2"` 要按字符串写；不要塞分号/`%`/换行，脚本直接拒绝以防注入。
- **不要用 `try/catch` 包 `add_block/set_param`**：它会把"参数名写错/枚举非法"静默吞掉，留下能编译但物理错误的模型；让 MATLAB 直接报错。
- **无头脚本收尾**：末尾必须 `set_param(mdl,'Dirty','off'); close_system(mdl,0);`，否则 `-batch` 退出会报 `Cannot close the model ... because it has been changed`。
- **Cold start 时间**：`matlab -batch` 冷启动 30~90 s，超时默认 420 s；同一 MATLAB 进程内连续跑多个算例可自己封装外层循环。
- **模块路径按实测版本核对**：`Transfer Fcn`、`PID Controller`、`Sine Wave` 等库路径与块名不同（块名带空格）；R2025b 与 R2020b 的块库路径在本技能的块表中通用，但新增块或跨大版本时先用 `--emit-m` 检查生成脚本。
- **静态通过 ≠ 实跑通过**：块参数名的拼写/取值范围只有 MATLAB 才知道；交付前有 MATLAB 就加 `--run-matlab`。

## 目录结构

```
simulink-headless-modeling/
├── SKILL.md
├── references/verification.md      块元数表、生成脚本结构、R2025b/R2020b 实测记录与坑
├── scripts/simulink_modeling.py    规格校验 + .m 生成 + lint + MATLAB 运行 + 自检
└── templates/case_rc_step.json     RC 比例反馈阶跃响应模板（R2025b/R2020b 实跑通过）
```
