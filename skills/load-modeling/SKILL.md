---
name: load-modeling
version: 1.0.0
display_name: 负荷建模与参数辨识
display_name_en: Load Modeling and Identification
description: "负荷建模：静态 ZIP（恒阻抗+恒电流+恒功率）非负最小二乘辨识与指数模型（P=P0·V^n）对数回归，输出系数、电压灵敏度与拟合优度；动态指数恢复负荷(ERL)模型仿真，支持电压暂降/恢复事件，输出有功无功轨迹、暂态/稳态指数验证与恢复时间。当用户需要负荷建模、ZIP 系数辨识、电压静特性、负荷电压灵敏度、动态负荷模型或负荷恢复特性仿真时使用。Static ZIP/exponential load model identification from measured V-P-Q data and dynamic exponential recovery load (ERL) simulation."
description_zh: "负荷建模：静态 ZIP（恒阻抗+恒电流+恒功率）非负最小二乘辨识与指数模型（P=P0·V^n）对数回归，输出系数、电压灵敏度与拟合优度；动态指数恢复负荷(ERL)模型仿真，支持电压暂降/恢复事件，输出有功无功轨迹、暂态/稳态指数验证与恢复时间。适用于负荷电压特性分析、静态/动态负荷模型参数辨识与电压稳定研究的负荷侧建模。"
description_en: "Load modeling: static ZIP (non-negative least squares) and exponential (log-linear regression) identification of voltage-power characteristics with sensitivity and goodness-of-fit, plus dynamic exponential recovery load (ERL) simulation under voltage dip events."
category: power-simulation
tags: [负荷建模, ZIP模型, 指数模型, 参数辨识, 动态负荷, ERL, 电压灵敏度, 电力仿真]
author: szmfan
agent_created: true
---

# 负荷建模与参数辨识（load-modeling）

## 用途

1. **静态负荷模型辨识**：根据实测/仿真的 `(V, P, Q)` 测点曲线：
   - ZIP 模型 `P/P0 = zp·(V/V0)² + zi·(V/V0) + zc`（`zp+zi+zc=1`，非负），枚举子集的非负最小二乘，避免出现负系数；
   - 指数模型 `P = P0·(V/V0)^n`（对数线性回归）；
   - 输出 P 与 Q 各自的系数、`V0` 处电压灵敏度 `dP/dV`、RMSE、R² 与拟合优度校验。
2. **动态 ERL（Exponential Recovery Load）仿真**：给定电压扰动轨迹，积分恢复状态，输出 P/Q 时间轨迹、最低/最高值及出现时刻、恢复时间，并用阶跃响应独立校验暂态指数 `α_t`、稳态指数 `α_s` 与时间常数 `T_p`（63.2% 恢复点）。

## 适用场景

**适合：**
- 变电站/馈线负荷的电压静特性拟合（ZIP 或指数模型），为潮流/电压稳定分析提供负荷侧参数；
- 评估电压偏差下的负荷功率变化与电压灵敏度（如 `dP/dV` 用于静态电压稳定指标）；
- 电压暂降/恢复过程中空调、温控类负荷的功率恢复特性（ERL）仿真；
- 负荷模型参数的教学/实验数据拟合与验证。

**不适合：**
- 感应电动机动态（堵转、再加速、故障后电压恢复滞后）→ ERL 是聚合负荷功能模型，不解析电机电磁暂态；
- 短期（ms 级）电磁暂态负荷；
- 缺少 `(V,P,Q)` 测点时无法辨识参数——脚本不做文献取值替代。

## 输入输出

### 输入（算例 JSON）

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `meta.name` | string | — | 否 | 算例名 |
| `settings.fit_max_rmse_pu` / `fit_min_r2` | number | pu / — | 否（0.02 / 0.98） | 静态拟合通过阈值 |
| `settings.erl_step_rel_tol` | number | — | 否（0.02） | ERL 阶跃校验相对容差 |
| `static_fit.v0_pu` | number | pu | 否（1.0） | 参考电压（灵敏度与归一化基准） |
| `static_fit.measurements[]` | `{v_pu, p_pu, q_pu?}` | pu | 是（≥3 点） | 测点：电压（>0）与对应的 P（≥0）、Q（可选但建议给） |
| `dynamic_erl.p0_pu` / `q0_pu` | number | pu | 是 | 参考电压下的有功/无功基值（`P = x_p + P0·(V/V0)^α_t`） |
| `dynamic_erl.alpha_s` / `alpha_t` | number | — | 是 | 有功稳态/暂态电压指数 |
| `dynamic_erl.T_p_s` | number | s | 是 | 有功恢复时间常数（>0） |
| `dynamic_erl.beta_s` / `beta_t` / `T_q_s` | number | — / s | 是 | 无功对应的稳态/暂态指数与时间常数 |
| `dynamic_erl.v0_pu` | number | pu | 否（1.0） | 参考电压 |
| `dynamic_erl.v_event[]` | `[[t_s, v_pu], …]` | s / pu | 否 | 电压轨迹（分段线性，时间严格递增，≥2 点；缺省恒定 `v0`） |
| `dynamic_erl.simulation.t_end_s` / `dt_s` / `traj_stride` | number | s / s / — | 否 | 仿真时长（默认 `v_event` 末点）、步长（0.005）、轨迹抽样间隔（20） |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `static_fit.P` / `.Q` | `zip{zp, zi, zc, value_at_v0_pu, sensitivity_dp_dv_pu_per_pu, rmse_pu, r2}`、`exponential{exponent_n, value_at_v0_pu, rmse_pu, r2}` |
| `static_fit.checks` / `passed` | `zip_coeff_sum_*`、`fit_rmse_*`、`fit_r2_*`、`zip_nonnegative_*` |
| `dynamic_erl` | `parameters`、`initial_p_pu/q_pu`、`p_min_pu`/`t_p_min_s`、`p_max_pu`/`t_p_max_s`、`final_p_pu/q_pu`、`final_voltage_steady_state_p_pred_pu`、`recovery_time_after_voltage_return_s`、`trajectory{t_s,v_pu,p_pu,q_pu}` |
| `checks[]` / `passed` | 静态拟合判据 + `erl_initial_equilibrium`、`erl_transient_exponent`、`erl_steady_state_exponent`、`erl_time_constant_63pct` |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 算例/结果路径 |
| `--mode` | CLI | `all` | `static` 仅静态辨识；`dynamic` 仅 ERL；`all` 两者 |
| `--selftest` | CLI | — | 内置自检 |
| `static_fit.v0_pu` | 算例 | 1.0 | 归一化基准；ZIP 系数回归得到的是 `P/P0` 形式的比例系数 |
| `settings.fit_max_rmse_pu` / `fit_min_r2` | 算例 | 0.02 / 0.98 | 现场数据噪声大时可放宽并记录说明 |
| `dynamic_erl.alpha_s/alpha_t` 等 | 算例 | — | 典型聚合负荷范围：`α_s≈1.2~2.5`、`α_t≈0.3~1.0`、`T_p≈20~120 s`；须由实测/文献给出，本技能不代填 |
| `dynamic_erl.v_event` | 算例 | 恒定 `v0` | 分段线性电压轨迹；事件时间点自动对齐（RK4 子步取中点电压） |

## 工作流程

1. 校验输入：测点数量 ≥3、电压 >0；ERL 参数齐全、时间常数 >0、`v_event` 时间严格递增。
2. 静态辨识：对每个通道（P、Q）做 ZIP 非负最小二乘（枚举 3 个系数的 7 个非空子集，取可行且 SSE 最小者），并归一化得 `zp/zi/zc`；若测点全部为正，另做指数模型对数回归。
3. 计算拟合优度、V₀ 处灵敏度 `dP/dV = (2a+b)/P0/V0`（a、b 为回归系数），生成静态校验项。
4. 动态 ERL：初值 `x_p(0)=0`（V(0)=V0 时）；RK4 积分，P/Q 由状态与瞬时电压合成；统计极值、终值与恢复时间。
5. ERL 独立校验：额外做 0.8×V0 阶跃试验，核验 t→0⁺ 瞬时值符合 `α_t`、稳态符合 `α_s`、`t=T_p` 恢复 63.2%、初始 `P(0)=P0`。
6. 输出 JSON；退出码 0/1/2（通过 / 校验失败 / 输入错误）。

```bash
python scripts/load_modeling.py --case templates/case_load.json --out result.json --mode all
```

## 验证方式

1. **内置自检**（必须通过）：

   ```bash
   python scripts/load_modeling.py --selftest
   ```

   | 自检项 | 判据 | 当前结果 |
   |---|---|---|
   | `zip_parameter_recovery` | 带噪合成数据恢复 `zp=0.4, zi=0.3, zc=0.3`（误差 < 0.02） | 0.4000 / 0.2995 / 0.3005，RMSE 0.0014 |
   | `exponential_parameter_recovery` | 恢复 `n=1.8`（误差 < 0.03）且 R²>0.999 | n=1.7989，R²=0.99994 |
   | `pure_impedance_recovery` | 恒阻抗数据给出 `zp=1, zi=zc=0` | zp=1.00000，其余 0 |
   | `erl_initial_equilibrium` | P(0)=P0 | 误差 0 |
   | `erl_transient_exponent` | 阶跃后瞬时值 ≈ `P0·0.8^α_t = 0.89443`（相对容差 2%） | 0.89437 |
   | `erl_steady_state_exponent` | 8T_p 后 ≈ `P0·0.8^α_s = 0.71554`（1%） | 0.71560 |
   | `erl_time_constant_63pct` | `t=T_p` 恢复比例 ≈ 0.632（±0.01） | 0.6321 |
   | `erl_dip_trajectory_shape` | 暂降期间 P 下降、恢复后回升 | Pmin=0.8915，最终 0.9973 |

2. **结果自带判据**：ZIP 系数和=1、非负、RMSE ≤ 阈值、R² ≥ 阈值；ERL 的 4 项物理一致性校验。
3. **模板算例参考结果**（`templates/case_load.json`）：
   - 静态 `P`：ZIP `zp=0.3499, zi=0.2450, zc=0.4051`，RMSE 0.0021，R² 0.99944，`dP/dV=0.9448`；指数 `n=0.9377`，R² 0.99831（合成真值 0.35/0.25/0.40）；
   - 静态 `Q`：ZIP `zp=0.4533, zi=0.2933, zc=0.2535`，RMSE 0.0013，R² 0.99987；指数 `n=1.1928`；
   - 动态 ERL（V 在 1.0→1.02 s 降至 0.8，2.0→2.02 s 恢复 1.0）：`p_min=0.8915 @ t=2.0 s`，final `P=0.9973`（T_p=60 s，尚未完全恢复），恢复带内时间 0.08 s。
4. 公式与判据推导见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, json, math, sys, pathlib`），线性求解自实现。

## 常见陷阱

- **ZIP 归一化**：`zp/zi/zc` 是以 `V0` 处功率为基值的比例系数，三者之和为 1；若测点 P 本身带量纲（MW），回归后会自动除以 `P0`。
- **负系数**：普通最小二乘在数据有噪声时可能给出负的 zp/zi/zc，本技能用非负最小二乘保证物理解可解释；若仍拟合差，请检查测点是否混入不同工况。
- **指数模型要求 P>0**：有零功率测点时跳过指数拟合（输出 `exponential: null`）。
- **ERL 指数顺序**：电压下降时，`α_t < α_s` 表示"先按较小幅度跌落、随后继续恢复下降"（温控负荷典型特征）；混淆 `α_t/α_s` 会导致暂态方向反了。
- **恢复时间定义**：电压回到 `v0` 后 P 首次进入 `|P−P0| ≤ 5%·|P_min−P0|` 的时刻；若 `t_end` 内未恢复返回 `null`，请延长仿真时长。
- 模板中的 ERL 参数为典型教学值，工程使用请以实测辨识结果替换。

## 目录结构

```
load-modeling/
├── SKILL.md
├── references/verification.md      ZIP/指数/ERL 方程、校验基准
├── scripts/load_modeling.py        辨识 + ERL 仿真 + 自检
└── templates/case_load.json        静态测点 + ERL 事件模板
```
