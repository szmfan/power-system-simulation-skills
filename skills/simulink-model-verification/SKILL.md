---
name: simulink-model-verification
version: 1.0.0
display_name: Simulink 仿真结果独立校验
display_name_en: Simulink Model Verification
description: "把 Simulink 导出的仿真数据（CSV：time + 信号列）与独立的 Python 参考解逐点比对：参考模型支持传递函数（转能控标准型状态空间）或直接状态空间（A/B/C/D），RK4 积分；输出 RMSE、最大误差、相对误差，以及阶跃响应指标（超调、上升时间、调节时间、稳态误差）并按阈值判据给 passed。当用户需要校验 Simulink 仿真结果、对比导出数据与理论/参考解、算阶跃响应指标、检查模型是否算对时使用。Independent verification of Simulink exported CSV data against a pure-Python state-space/tranfer-function RK4 reference, with RMSE and step-response metrics."
description_zh: "把 Simulink 导出的仿真数据（CSV：time + 信号列）与独立的 Python 参考解逐点比对：参考模型支持传递函数（转能控标准型状态空间）或直接状态空间（A/B/C/D），RK4 积分；输出 RMSE、最大误差、相对误差，以及阶跃响应指标（超调、上升时间、调节时间、稳态误差）并按阈值判据给 passed。适用于「Simulink 只是跑通、要证明算对」的交叉校验场景。"
description_en: "Compare Simulink-exported CSV signals against an independent Python RK4 reference solution (transfer function or state-space), reporting RMSE, max error, relative RMSE and step-response metrics (overshoot, rise time, settling time, steady-state error) with pass/fail thresholds."
category: simulink-simulation
tags: [Simulink, 仿真校验, 交叉验证, 阶跃响应, 超调, 调节时间, 状态空间, RK4, Simulink仿真]
author: szmfan
agent_created: true
---

# Simulink 仿真结果独立校验（simulink-model-verification）

## 用途

回答"Simulink 跑出来了，但算对了吗"：

1. 读取 Simulink 导出的 `CSV`（至少 `time` 与一个信号列）；
2. 用**纯 Python 独立实现**对同一模型积分：`reference.model = "transfer_function"`（`num/den` 转能控标准型状态空间）或 `"state_space"`（直接给 `A,B,C,D,x0`），输入支持阶跃/零输入，RK4 定步长 + 子步细分；
3. 在 Simulink 的采样时刻上逐点比对：`rmse`、`max_abs_error`（含出现时刻）、`relative_rmse`；
4. 计算阶跃响应指标（实测与参考各一份）：终值、峰值、超调%、峰值时间、上升时间(10–90%)、调节时间(±2%)；
5. 按 `evaluation.thresholds`（误差阈值 + 可选的阶跃指标阈值）逐项给出 `checks` 与 `passed`。

"第二实现"校验的价值：连线接错、符号反了、单位/增益写错、采样率不对，都会在 RMSE/指标上暴露。

## 适用场景

**适合：**
- `simulink-headless-modeling` 建完模型后把 `outputs.csv` 拿来对理论解/参考解（推荐组合）；
- 任意 Simulink 单输入单输出线性环节（RC/RL/RLC、一阶/二阶惯性、PI 闭环给定）导出数据的独立复核；
- 阶跃响应性能指标自动计算（超调、上升时间、调节时间）并与指标要求比对；
- 回归测试：改模型前后导出数据用同一算例复核。

**不适合：**
- 非线性/时变/开关模型（PWM 变流器、饱和限幅、变参数）——参考解是线性时不变状态空间；
- 多输入多输出（当前 B 为 n×1、C 为 1×n，单输出）；
- 代替 Simulink 本身做仿真（它只做参考解对比，不做 .slx 解析）。

## 输入输出

### 输入（算例 JSON）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `meta.name` | string | 否 | 算例名 |
| `signal.file` | string | 是 | 导出 CSV 路径；相对路径相对**算例 JSON 所在目录** |
| `signal.time_col` / `value_col` | string | 否（`time` / `y`） | 时间列与信号列名；时间必须严格递增 |
| `reference.model` | string | 是 | `transfer_function` 或 `state_space` |
| `reference.num` / `den` | number[] | tf 时必填 | 降幂系数，`len(num) <= len(den)`，`den[0] != 0`（真分式或同阶） |
| `reference.A` / `B` / `C` / `D` | number[][] | ss 时必填 | `A n×n`、`B n×1`、`C 1×n`、`D 1×1`（默认 `[[0]]`） |
| `reference.x0` | number[] | 否（全 0） | 初始状态，长度 = n |
| `reference.input` | object | 否（幅值 1、t=0 阶跃） | `{"type":"step","amplitude":1.0,"t_step":0.0}` 或 `{"type":"zero"}` |
| `reference.rk4_max_step_s` | number | 否 | RK4 最大子步长；缺省 `(t_end−t_0)/(8N)`（如 dt=0.01 s 时约 1.25 ms） |
| `evaluation.thresholds` | object | 否 | `rmse_max`(0.02)、`max_abs_error_max`(0.05)、`relative_rmse_max`(0.05)；可选阶跃判据：`overshoot_pct_max`、`rise_time_s_min/max`、`settling_time_s_max`、`steady_state_rel_error_max` |
| `step_metrics.enabled` | bool | 否（true） | 是否计算阶跃指标（并启用可选阶跃判据） |
| `step_metrics.band_pct` | number | 否（2.0） | 调节时间误差带（%） |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `samples`、`time_range_s`、`signal_file` | 样本数与时间范围 |
| `reference` | `model/order/input/rk4_max_step_s`（tf 另含 `num/den`） |
| `errors` | `rmse, max_abs_error, max_abs_error_at_s, relative_rmse, reference_span` |
| `step_metrics.measured` / `.reference` | `initial_value, final_value, peak_value, overshoot_pct, peak_time_s, rise_time_s, settling_time_s` |
| `thresholds` | 实际生效阈值 |
| `checks[]` | `rmse`、`max_abs_error`、`relative_rmse`；按阈值追加 `step_overshoot_pct`、`step_rise_time_s`、`step_settling_time_s`、`steady_state_rel_error` |
| `passed` | 全部 `checks` 通过 |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 算例 / 结果路径 |
| `--selftest` | CLI | — | 内置自检 |
| `signal.*` | 算例 | `time`/`y` | 列名按实际 CSV 改（Simulink To Workspace + `writetable` 导出为 `time,<signal>`） |
| `reference.rk4_max_step_s` | 算例 | 自动 | 振荡较快（ζ 小/频率高）可显式给 0.0005 s |
| `evaluation.thresholds.*` | 算例 | 见上 | 阈值按模型对象精度/噪声水平设定；只给阶跃阈值也会自动启用相应检查 |
| `step_metrics.band_pct` | 算例 | 2.0 | 调节时间定义的误差带 |

## 工作流程

1. 解析算例，确定 CSV 路径（相对算例目录）与列名；读 CSV 并校验数值、时间严格递增。
2. 构建参考模型：`transfer_function` → 能控标准型（`A` 首行 `−a₁…−aₙ`、次对角 1；`B=[1,0…]ᵀ`；`C=[b₁−b₀a₁ … bₙ−b₀aₙ]`、`D=b₀`）；`state_space` → 直接采用。
3. RK4 积分至每个采样时刻（`u(t)` 阶跃在 `t ≥ t_step` 取幅值），得 `y_ref`。
4. 计算误差指标与阶跃指标；按阈值生成 `checks`。
5. 输出 JSON；退出码 0 通过 / 1 判据未通过 / 2 输入错误。

```bash
python scripts/model_verification.py --case templates/case_rc_step.json --out result.json
python scripts/model_verification.py --case templates/case_second_order.json --out result2.json
```

## 验证方式

1. **内置自检**（`python scripts/model_verification.py --selftest`，6 项全过）：

   | 自检项 | 判据 | 实测 |
   |---|---|---|
   | `first_order_analytic_consistency` | RK4 参考解 vs 解析 `1−e^{−2t}` 最大差 < 2e-3 | 4.9e-14 |
   | `first_order_step_metrics` | 上升 1.0986±0.01 s、±2% 调节 1.956±0.02 s、超调≈0 | rise 1.0983 s、settling 1.96 s、overshoot 0.0013% |
   | `state_space_equals_transfer_function` | `A=[−2],B=[2],C=[1]` 与传递函数结果一致 | 4.9e-14 |
   | `second_order_underdamped` | 数值 vs 解析最大差 < 3e-3；超调 ≈ 理论 30.92% ±0.5 | 1.46e-13，31.00% |
   | `drift_detection_and_clean_pass` | 注入 `0.05·t` 漂移 → 失败；去偏 → 通过 | 漂移 RMSE 0.0867 失败；干净 RMSE 0 通过 |
   | `non_increasing_time_rejected` | 重复时间戳 CSV → 报输入错误 | 抛出 CaseError |

2. **模板算例结果**：

   | 模板 | 条件 | 误差指标 | 阶跃指标（实测） | 结论 |
   |---|---|---|---|---|
   | `case_rc_step.json`（`G=1/(0.5s+1)`，0~3 s，dt=0.01，噪声 0.0015） | 301 点 | RMSE 0.001058、max 0.0015（t=2.42 s）、相对 RMSE 0.00106 | 终值 0.99733、超调 0.132%、上升 1.09495 s、调节 1.89 s | 7 项 checks 全过 |
   | `case_second_order.json`（`G=4/(s²+1.4s+4)`，ζ=0.35，0~10 s，噪声 0.002） | 1001 点 | RMSE 0.001415、max 0.002（t=5.72 s）、相对 RMSE 0.00108 | 终值 0.99945、超调 31.18%、峰值 1.3111、上升 0.69552 s、调节 5.52 s | 7 项 checks 全过 |

3. 公式（能控标准型变换、RK4、指标定义）与判据见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, csv, json, math, sys, pathlib`）；不需要 Simulink/MATLAB，可对任何来源的 CSV 做校验。

## 常见陷阱

- **相对误差的分母**：`relative_rmse = RMSE / (max(y_ref) − min(y_ref))`（参考信号变化幅度），不是除以终值；纯零输入时退化为 max(|y_ref|)。
- **终值取末尾 5% 采样均值**：采样窗口太短（如只到 3 s）时终值 < 稳态值，上升/超调/调节时间会随之偏移（模板 RC 3 s 末实测终值 0.9973，理论上升 1.0986 s 实测 1.0950 s）；对时间常数做验收时留出余量或把仿真时长取 ≥ 8τ。
- **调节时间为 null**：仿真结束时仍在 ±band 外（如欠阻尼调节太慢）→ `step_settling_time_s` 判失败，需延长仿真或改 `band_pct`。
- **dt 与 RK4 子步**：默认每采样间隔 8 个子步；输入阶跃时刻 `t_step` 若落在采样间隔中间，可显式给更小的 `rk4_max_step_s`。
- **首点对齐**：要求 CSV 第一行即 t0（阶跃前初始状态），否则 `y0`、超调/上升时间定义会错位。
- **`num/den` 顺序是降幂**（与 MATLAB `tf` 一致）：`[1] / [0.5 1]` 表示 `1/(0.5s+1)`。

## 目录结构

```
simulink-model-verification/
├── SKILL.md
├── references/verification.md          公式、指标定义、判据与实测结果
├── scripts/model_verification.py       CSV 读取 + 参考解 RK4 + 指标 + 判据 + 自检
└── templates/
    ├── case_rc_step.json               一阶 RC 模板（301 点）
    ├── rc_step_response.csv            配套导出数据
    ├── case_second_order.json          二阶 RLC 模板（1001 点）
    └── rlc_step_response.csv           配套导出数据
```
