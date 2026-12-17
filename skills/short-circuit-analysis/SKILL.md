---
name: short-circuit-analysis
version: 1.0.0
display_name: 短路电流计算与故障筛查
display_name_en: Short-Circuit Analysis
description: "按 IEC 60909 等效电压源法（简化）与对称分量法计算三相短路(3ph)、单相接地(slg)、两相短路(ll)、两相接地(llg)电流，给出短路电流周期分量初始有效值 ikss、冲击峰值 ip、相电流与边界条件校验。当用户需要短路电流计算、故障电流筛查、短路容量校核、对称分量法故障分析或断路器开断能力初筛时使用。Short-circuit current calculation (IEC 60909 simplified equivalent voltage source + symmetrical components) for 3-phase, single-line-ground, line-line and double-line-ground faults with peak current and boundary-condition checks."
description_zh: "按 IEC 60909 等效电压源法（简化）与对称分量法计算 3ph/slg/ll/llg 四类短路故障的 ikss、冲击峰值 ip 与相电流，构建正/负/零序导纳矩阵并求逆得到节点阻抗矩阵。适用于变电所母线短路电流筛查、开关设备选型初筛与保护定值校验前计算。"
description_en: "Computes three-phase, single-line-to-ground, line-to-line and double-line-to-ground fault currents using the IEC 60909 equivalent voltage source method (simplified) and symmetrical components, including peak current, phase currents and fault-boundary consistency checks."
category: power-simulation
tags: [短路电流, IEC 60909, 对称分量法, 节点阻抗矩阵, 三相短路, 单相接地, 冲击电流, 电力仿真]
author: szmfan
agent_created: true
---

# 短路电流计算（short-circuit-analysis）

## 用途

对给定网络与故障点计算短路电流，输出：

- 三相短路 `3ph`：`ikss`（短路电流初始对称有效值）与冲击峰值 `ip = κ·√2·ikss`；
- 单相接地 `slg`、两相短路 `ll`、两相接地 `llg`：故障电流、各相电流幅值/相角、接地电流；
- 故障点正/负/零序等值阻抗（pu 与 Ω）与故障边界条件校验。

方法：IEC 60909 等效电压源法简化实现（E = c·Un/√3，c 取故障母线 `voltage_factor_c`）+ 对称分量法；正序/负序/零序节点导纳矩阵分别求逆得 Zbus。

## 适用场景

**适合：**
- 变电所/母线三相及不对称短路电流筛查、断路器遮断容量初筛；
- 110 kV/10 kV 等不同电压等级网络的故障电流对比（变压器按 pu 折算）；
- 保护整定前的最大/最小短路电流估算；
- 需要给出各序网模型与故障边界条件的教学/验证场景。

**不适合：**
- 需要完整 IEC 60909 阻抗修正系数（K_t、K_G、K_S）、电弧电阻、负荷电流与感应电动机反馈的正式设计计算 → 本技能为简化实现，结果仅用于初筛，正式设计需按标准逐项修正；
- 电磁暂态（波形、直流分量衰减时间常数详细计算）→ 应使用 EMTP/ATP 类工具；
- 仅需稳态潮流 → 用 `power-flow-analysis`。

## 输入输出

### 输入（算例 JSON）

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `meta.base_mva` | number | MVA | 否（100） | 基准容量 |
| `buses[].id` | id | — | 是 | 母线唯一编号 |
| `buses[].base_kv` | number | kV | 是（>0） | 母线基准电压，用于电流基准与欧姆换算 |
| `buses[].voltage_factor_c` | number | — | 否（1.1） | IEC 等效电压源系数 c |
| `branches[].from/to` | id | — | 是 | 支路两端 |
| `branches[].r_pu/x_pu` | number | pu | 是 | 正序（负序同）阻抗 |
| `branches[].b_pu` | number | pu | 否（0） | 正序充电电纳 |
| `branches[].tap` | number | — | 否（1.0） | 变比（零序同用） |
| `branches[].zero_seq` | bool | — | 否 | 是否参与零序网；省略时若给了 `r0_pu/x0_pu` 则视为 true |
| `branches[].r0_pu/x0_pu/b0_pu` | number | pu | 零序故障时必需 | 支路零序阻抗/电纳 |
| `sources[].bus` | id | — | 是 | 电源接入母线 |
| `sources[].sc_mva` | number | MVA | 与 `z1_pu` 二选一 | 电源短路容量；`\|z1_pu\| = base_mva / sc_mva` |
| `sources[].r_over_x` | number | — | 否（0.1） | R/X 比，用于拆分 `sc_mva` 对应的阻抗 |
| `sources[].x0_over_x1` / `x2_over_x1` | number | — | 否（1.0） | 零序/负序电抗相对正序电抗的比例 |
| `sources[].z1_pu` | number 或 `{r_pu,x_pu}` 或 `[r,x]` | pu | 与 `sc_mva` 二选一 | 直接给正序内阻抗 |
| `faults[].bus` | id | — | 是 | 故障母线 |
| `faults[].type` | string | — | 否（3ph） | `3ph` / `slg` / `ll` / `llg` |
| `faults[].zf_pu` | number / `{r_pu,x_pu}` / `[r,x]` | pu | 否（0） | 故障阻抗；slg 中按 3Zf 计入，ll/llg 中串入相间/接地支路 |
| `faults[].name` | string | — | 否 | 故障标签 |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `faults[]` | 每个故障：`name, bus, type, base_kv, voltage_factor_c, z1_pu, z1_ohm, zf_pu, i1_pu, ikss_pu, ikss_ka, phase_currents_ka{a,b,c:{mag_ka, angle_deg}}`；`3ph` 另含 `peak{rx, kappa, ip_ka}`；`slg/llg` 另含 `z0_pu, z2_pu`（`llg` 还含 `earth_current_ka`） |
| `checks[]` | `fault_boundary_symmetry`（故障边界条件）、`peak_factor_bounds`（1.0≤κ≤2.0 且 ip>ikss）、`positive_fault_current` |
| `passed` | 全部 `checks` 通过 |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` | CLI | — | 算例 JSON 路径 |
| `--out` | CLI | stdout | 结果 JSON 路径 |
| `--list-faults` | CLI | — | 仅列出解析后的故障清单 |
| `--selftest` | CLI | — | 内置自检 |
| `voltage_factor_c` | 算例母线 | 1.1 | 最大短路电流取 1.1（中高压），最小短路电流分析可改 1.0 或按标准取值 |
| `sc_mva` + `r_over_x` | 算例电源 | — | 系统等值电源；`z1 = base/sc_mva`，`x1 = z1/√(1+(R/X)²)` |
| `x0_over_x1` / `x2_over_x1` | 算例电源 | 1.0 | 发电机/电网零序、负序比例，`z2 = r1 + j·x1·k2`，`z0 = r1 + j·x1·k0` |
| `zero_seq` + `r0_pu/x0_pu` | 算例支路 | 不参与零序 | 线路/变压器零序通道；slg/llg 需要至少一条零序接地通路，否则报"矩阵奇异" |

## 工作流程

1. 解析并校验算例（母线 id、`base_kv>0`、故障类型、电源参数）。
2. 构建正序 `Y1`（支路 + 电源内阻抗并联）；负序 `Y2`（支路同正序，电源用 `z2`）；若存在 `slg/llg` 故障则构建零序 `Y0`（仅 `zero_seq=true` 的支路 + 电源 `z0`）。
3. 高斯-约当求逆得 `Z1/Z2/Z0`，取故障母线对角元 `Z1kk/Z2kk/Z0kk`。
4. 按故障类型套用对称分量边界条件计算序电流，再经对称分量反变换得相电流；`3ph` 另算冲击峰值。
5. 执行边界条件与峰值范围校验，输出 JSON；退出码 0/1/2（通过 / 校验失败 / 输入错误）。

```bash
python scripts/short_circuit.py --case templates/case_3bus_fault.json --out result.json
```

## 验证方式

1. **内置自检**（必须通过）：

   ```bash
   python scripts/short_circuit.py --selftest
   ```

   | 自检项 | 判据 | 说明 |
   |---|---|---|
   | `3ph_analytic_2bus` | 与解析值差 < 1e-3 kA | 2 母线网络 `Z = z_src + z_line`，ikss = 4.7362 kA |
   | `slg_equals_3ph_when_z0_eq_z1` | 相对误差 < 1e-3 | 对称序网下 `Ia = 3E/(Z1+Z2+Z0) = E/Z1` |
   | `ll_ratio_sqrt3_over_2` | 相对误差 < 1e-3 | LL 故障电流 = (√3/2)·I₃φ |
   | `llg_phase_current_equals_3ph` | 相对误差 < 1e-3 | 对称序网下 LLG 相电流 = 三相短路电流 |
   | `peak_current_formula` | 与解析差 < 5e-3 kA | ip = κ·√2·ikss，κ = 1.02+0.98e^(−3R/X) |
   | `slg_asymmetric_analytic` | 与解析差 < 2e-3 kA | 不对称零序（x0=2x1）下 `3E/(Z1+Z2+Z0)` = 17.2617 kA |

2. **结果自带判据**：`fault_boundary_symmetry`（SLG: Ib=Ic=0；LL: Ia=0, |Ib|=|Ic|；LLG: Zf=0 时 Ia=0；3ph 三相对称）、`peak_factor_bounds`、`positive_fault_current`。
3. **模板算例参考结果**（`templates/case_3bus_fault.json`）：母线 2（110 kV）三相 5.6441 kA、ip 12.183 kA；SLG 3.6715 kA；LL 4.888 kA；LLG 5.093 kA；母线 3（10.5 kV）三相 16.6438 kA、ip 42.457 kA；SLG 14.481 kA。
4. 公式与边界条件推导见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, cmath, json, math, sys, pathlib`）。

## 常见陷阱

- **零序通路**：变压器 Δ 接线会隔断零序，应把该支路 `zero_seq` 设为 false；若故障母线零序网无接地通路，`Y0` 奇异会报错，这是物理上"无零序电流"的提示而非程序缺陷。
- **`sc_mva` 与 `c` 不要重复计入**：本实现把 c 放在等效电压源 `E = c·Un/√3`，电源阻抗按 `base/sc_mva` 计算（不含 c）。
- **不同电压等级**：`base_kv` 必须与 `base_mva` 配套（Zbase = base_kv²/base_mva），变压器变比按 pu 变比 1.0 处理。
- **冲击峰值只对 3φ 输出**：非对称故障的 ip 需按相应支路 R/X 另行估算。
- 模板中变压器零序阻抗取等于正序（接地星-星简化），用于 Δ 接线或自耦变时请替换为实际零序数据。

## 目录结构

```
short-circuit-analysis/
├── SKILL.md
├── references/verification.md      对称分量公式、边界条件与基准
├── scripts/short_circuit.py        计算器 + 自检
└── templates/case_3bus_fault.json  3 母线 110/10.5 kV 模板
```
