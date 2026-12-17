---
name: transient-stability-analysis
version: 1.0.0
display_name: 电力系统暂态稳定分析
display_name_en: Transient Stability Analysis
description: "暂态稳定时域仿真与临界切除时间计算：支持单机无穷大(SMIB，等面积定则校验)与多机经典二阶模型(E'恒定、X'd 后电势、恒定阻抗负荷、Kron 降阶、RK4 积分)，输出最大相对功角差、稳定判定、摇摆曲线 CSV 与 CCT 二分搜索结果。当用户需要暂态稳定、功角稳定、摇摆曲线、临界切除时间 CCT、等面积定则或故障切除时间校验时使用。Transient stability time-domain simulation with classical second-order generator model (SMIB and multi-machine), RK4 integration, swing-curve CSV export, equal-area validation and critical clearing time bisection."
description_zh: "暂态稳定时域仿真与临界切除时间计算：支持单机无穷大(SMIB，等面积定则校验)与多机经典二阶模型(E'恒定、X'd 后电势、恒定阻抗负荷、Kron 降阶、RK4 积分)，输出最大相对功角差、稳定判定、摇摆曲线 CSV 与 CCT 二分搜索结果。"
description_en: "Transient stability simulation (classical model, SMIB and multi-machine) with Kron reduction, RK4 integration, equal-area verification and critical clearing time bisection."
category: power-simulation
tags: [暂态稳定, 功角稳定, 摇摆曲线, 临界切除时间, 等面积定则, 经典二阶模型, 电力仿真]
author: szmfan
agent_created: true
---

# 电力系统暂态稳定分析（transient-stability-analysis）

## 用途

在给定故障/切除方式下做暂态稳定时域仿真，回答"是否会失稳、最大功角差多大、临界切除时间多长"：

- `smib`：单机无穷大模型，给出功角轨迹、最大功角、等面积定则能量残差（独立校验）；
- `classical`：多机经典二阶模型，由潮流初始运行点计算 `E'∠δ0`，网络经 Kron 降阶到内电势节点，故障期间在故障母线注入并联阻抗支路，切除后恢复或跳开指定线路；
- 输出 `stable`、`max_angle_diff_deg`、`t_max_angle_s`、COI 频率范围、等面积残差（SMIB）、`critical_clearing_time`（`--cct`）与摇摆曲线（`--traj-csv`）。

## 适用场景

**适合：**
- 单一三相金属性/带阻抗故障的暂态稳定扫描（故障位置、切除时间、切除方式）；
- 临界切除时间 CCT 评估与保护动作时间裕度初筛；
- 经典模型下的多机相对功角轨迹、等面积定则教学与验证；
- 与 `power-flow-analysis` 相同算例格式的上层稳定筛查。

**不适合：**
- 含详细发电机模型（次暂态/励磁/调速/PSS/DFIG 等）的机电暂态 → 需 PSASP/BPA/PSS/E 等；
- 不对称故障、断线重合闸、中长期电压稳定 → 本技能仅三相故障（经 `zf_pu`）+ 恢复/跳线；
- 电磁暂态（波形级）→ 不适用。

## 输入输出

### 输入（算例 JSON）

公共字段：

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `meta.base_mva` / `meta.frequency_hz` | number | MVA / Hz | 否（100/50） | 基准 |
| `meta.model` | string | — | 是 | `smib` 或 `classical` |
| `fault.zf_pu` | number | pu | 否（0.001） | 故障点并联阻抗（≤0 时内部取 1e-6 模拟金属性接地） |
| `fault.t_fault_s` / `t_clear_s` | number | s | 否（1.0 / 1.1） | 故障发生与切除时刻（绝对时间），要求 `t_clear ≥ t_fault` |
| `fault.bus` | id | — | classical 必填 | 故障母线 |
| `fault.clear_mode` | string | — | 否（restore） | `restore` 恢复原网；`trip_branch` 切除后跳开 `trip_branch` 线路 |
| `fault.trip_branch` | `[from, to]` | — | trip_branch 必填 | 被切除支路（无序匹配） |
| `simulation.t_end_s` / `dt_s` | number | s | 否（5.0 / 0.005） | 仿真总时长与 RK4 步长（事件时刻自动取剩余小步长） |
| `simulation.traj_stride` | int | — | 否（10/20） | 轨迹抽样间隔（步） |
| `criteria.max_angle_diff_deg` | number | ° | 否（180） | 稳定判据阈值：最大相对功角差小于该值判稳定 |

`smib` 专用字段（`smib` 对象）：

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `E_pu` / `V_inf_pu` | number | pu | 是 | 发电机内电势、无穷大母线电压 |
| `X_pre_pu` / `X_post_pu` | number | pu | 是 | 故障前/后总传输电抗（含 X'd + 线路） |
| `X_fault_pu` | number | pu | 是 | 故障期间等值电抗；≥1e6 表示机端金属性短路（Pe≈0） |
| `Pm_pu` | number | pu | 是 | 机械功率（要求 `Pm·X_pre/(E·V) < 1`） |
| `H_s` | number | s | 是 | 惯性时间常数（系统基准） |
| `D_pu` | number | pu | 否（0） | 阻尼系数 |

`classical` 专用字段：`buses[]`（`id, type: slack/pv/pq, vm_pu, va_deg, pd_mw, qd_mvar, gen_mw`）、`branches[]`（`from, to, r_pu, x_pu, b_pu, tap`）、`generators[]`：

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `id` / `bus` | string / id | — | 是 | 发电机编号与所在母线（每母线限一台机） |
| `H_s` | number | s | 是 | 惯性时间常数，**系统基准**（100 MVA 等） |
| `xd_prime_pu` | number | pu | 是 | d 轴暂态电抗（系统基准） |
| `pm_pu` | number/null | pu | 否 | 机械功率；`null` 时取初始潮流有功出力 |
| `D_pu` | number | pu | 否（0） | 阻尼系数 |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `result.model`、`result.stable` | 模型类型与稳定判定（`max_angle_diff < threshold`） |
| `result.max_angle_diff_deg` / `result.max_angle_deg` | 多机最大相对功角差 / SMIB 最大功角（绝对值） |
| `result.t_max_angle_s`、`result.threshold_deg` | 最大功角出现时刻、判据阈值 |
| `result.generators[]`（classical） | `id, bus, H_s, xd_prime_pu, pm_pu, pe0_pu, e_prime_pu, delta0_deg, delta_final_deg, delta_max_deg, speed_dev_final_hz` |
| `result.coi_freq_min_hz/max_hz`（classical） | 惯量中心频率范围 |
| `result.equal_area`（SMIB） | `accelerating_area_pu_rad, decelerating_area_pu_rad, relative_residual` |
| `result.trajectory` / `--traj-csv` | 抽样轨迹；CSV 列：多机 `time_s, delta_<id>_deg…, coi_freq_dev_hz`；SMIB `time_s, delta_deg, speed_dev_rad_s, pe_pu` |
| `critical_clearing_time` | `cct_s, bracket_s, note`（`--cct` 时输出；即使瞬时切除也不稳定时 `cct_s=null`） |
| `checks[]` / `passed` | 数值校验：`prefault_equilibrium`、`equal_area_energy_balance`、`cct_bisection_bracket`、`simulation_completed` |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 算例与结果路径 |
| `--cct` | CLI | 关 | 二分法求 CCT（精度约 2e-4 s，最多 16 次二分） |
| `--traj-csv` | CLI | — | 导出摇摆曲线 CSV |
| `--selftest` | CLI | — | 内置自检 |
| `simulation.dt_s` | 算例 | 0.005 s | 建议 ≤ 0.005 s（50 Hz 下每周期 ≥ 400 步）；改小可提高 CCT 精度 |
| `fault.zf_pu` | 算例 | 0.001 pu | 模拟过渡电阻/电弧；金属性故障取 1e-4~1e-3 |
| `criteria.max_angle_diff_deg` | 算例 | 180 | 首摆稳定判据；研究多摆时可按需放宽并延长 `t_end_s` |
| `generators[].pm_pu` | 算例 | null | 非空时将覆盖潮流出力，初始不平衡会在 `prefault_equilibrium` 检查中暴露 |

## 工作流程

1. 规范化算例并校验（模型类型、发电机母线唯一、故障母线/支路存在、`t_clear ≥ t_fault`）。
2. `classical`：调用极坐标 NR 潮流求 `V∠θ` 与发电机出力 → `I = conj(S_gen/V)` → `E' = V + jX'd·I`；负荷按 `y_L = conj(S_L)/|V|²` 转恒阻抗；构建含内电势节点的增广导纳矩阵并 Kron 降阶。`smib`：由 `Pm = (EV/X_pre) sinδ0` 求初值。
3. 分段积分：`pre → fault → post`（故障段在故障母线并联 `1/zf`；post 段恢复或跳线后重新降阶），RK4 定步长，事件时刻用剩余小步长对齐。
4. 每步计算最大相对功角差与 COI 频率；超过阈值（`--cct` 时提前终止）判定失稳。
5. `--cct` 时在 `[t_fault, t_end]` 上二分并给夹逼区间 `bracket_s`。
6. 汇总指标、输出 `checks`；退出码 0/1/2（计算完成且校验通过 / 校验失败 / 输入错误；**系统失稳本身不影响退出码**）。

```bash
python scripts/transient_stability.py --case templates/case_smib.json --out result.json --cct
python scripts/transient_stability.py --case templates/case_9bus_classical.json --out result.json --cct --traj-csv swing.csv
```

## 验证方式

1. **内置自检**（必须通过）：

   ```bash
   python scripts/transient_stability.py --selftest
   ```

   | 自检项 | 判据 | 当前结果 |
   |---|---|---|
   | `smib_equal_area_energy` | 稳定且等面积相对残差 < 5% | 0.18 s 切除：稳定，max 119.02°，残差 0.0 |
   | `smib_monotonic_clearing_time` | 短切除稳定、长切除失稳 | 0.05 s 稳定 64.2°；0.45 s 失稳 |
   | `smib_cct_bracket` | CCT±0.01 s 分别稳定/失稳 | CCT=1.188 s（切除时长 0.188 s，解析等面积解 ≈0.188 s） |
   | `classical_9bus_equilibrium` | `max|Pe0−Pm| < 1e-5 pu` | 0.0 pu |
   | `classical_9bus_cct_bracket` | CCT±0.01 s 分别稳定/失稳 | CCT=1.294 s；1.1 s（0.1 s 切除）稳定，max 相对功角 42.89° |

2. **结果自带判据**：`prefault_equilibrium`（初始机械功率=电磁功率）、`equal_area_energy_balance`（SMIB、D=0、稳定摆开时）、`cct_bisection_bracket`（CCT 两侧分别稳定/失稳）。
3. **模板参考结果**：`case_smib.json`（t_clear=1.1 s）稳定、max 76.29°、等面积残差 0.0；`case_9bus_classical.json`（母线 7 故障、1.1 s 跳开 6-7 线）稳定、max 相对功角差 42.89°。
4. 模型推导与数值基准详见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, cmath, json, math, sys, pathlib`）。无 numpy/第三方求解器。
- `classical` 的潮流部分与 `power-flow-analysis` 使用同一极坐标 NR 约定；算例中母线/支路字段可直接复用。

## 常见陷阱

- **H 的基准**：`H_s` 必须与 `base_mva` 同基准，否则 CCT 与功角摆幅都会错；从电机基准换算：`H_sys = H_machine · S_machine / S_base`。
- **负荷模型**：经典模型把负荷转为恒阻抗（用故障前电压折算），大扰动下比恒功率负荷更乐观。
- **阻尼**：`D_pu=0` 时才有严格等面积关系；有阻尼时 `equal_area` 不输出。
- **跳线方式**：`trip_branch` 必须与故障位置配合，跳线后若系统解列/无平衡点，会表现为即使瞬时切除也失稳（`cct_s=null`）。
- **阈值**：默认 180° 为"失步"判据；若想观察系统是否能恢复第二摆，请增大 `t_end_s` 并保持阈值 180°。
- `traj_stride` 只影响抽样轨迹，不影响积分与判据。

## 目录结构

```
transient-stability-analysis/
├── SKILL.md
├── references/verification.md          模型方程、等面积校验、基准结果
├── scripts/transient_stability.py      仿真器 + 自检
└── templates/
    ├── case_smib.json                  SMIB 模板（机端故障 + 跳线）
    └── case_9bus_classical.json        WSCC 9 母线 3 机经典模型模板
```
