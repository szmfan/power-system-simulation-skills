---
name: renewable-grid-integration
version: 1.0.0
display_name: 新能源并网分析（接纳能力与低电压穿越）
display_name_en: Renewable Grid Integration Analysis
description: "辐射状配电网新能源并网分析：前推回代交流潮流，支持恒功率负荷与 PV 逆变器注入（unity/fixed_pf/volt_var 无功控制），按电压与热稳限值用二分法计算分布式光伏接纳能力（统一比例接入与逐母线单点接入），并校核低电压穿越(LVRT)轨迹与动态无功电流需求。当用户需要新能源接纳能力、光伏渗透率、配电网电压越限、Volt-Var、LVRT 低穿曲线校核或并网影响评估时使用。Radial distribution feeder analysis with forward-backward sweep power flow, PV hosting capacity (voltage/thermal limits), Volt-Var control and LVRT ride-through screening."
description_zh: "辐射状配电网新能源并网分析：前推回代交流潮流，支持恒功率负荷与 PV 逆变器注入（unity/fixed_pf/volt_var 无功控制），按电压与热稳限值用二分法计算分布式光伏接纳能力（统一比例接入与逐母线单点接入），并校核低电压穿越(LVRT)轨迹与动态无功电流需求。"
description_en: "Renewable integration on radial distribution feeders: backward-forward sweep AC power flow with PV smart-inverter Q modes (unity, fixed power factor, Volt-Var), PV hosting capacity by bisection under voltage and thermal limits (uniform and per-bus), and LVRT trajectory screening with reactive-current requirement."
category: power-simulation
tags: [新能源并网, 接纳能力, 分布式光伏, 前推回代, 配电网潮流, Volt-Var, 低电压穿越, LVRT, 电力仿真]
author: szmfan
agent_created: true
---

# 新能源并网分析（renewable-grid-integration）

## 用途

面向 10 kV 等辐射状配电馈线，评估分布式光伏/新能源接入的影响：

1. **馈线潮流**：前推回代法（backward-forward sweep）求母线电压、支路功率、网损与载流；
2. **接纳能力（hosting capacity）**：按 `vmax/vmin` 电压限值与支路热稳限值二分搜索——(a) 所有 PV 按同一比例放大；(b) 逐母线单点接入；
3. **LVRT 校核**：给定低穿曲线 `t_max(V)` 与电压跌落轨迹，判定是否满足穿越要求，给出最低电压、低于 0.9 pu 持续时间、首次违规点与动态无功电流需求 `ΔIq = min(k·(0.9−V), I_max)`；
4. 输出 `checks`（功率平衡、接纳能力边界、曲线单调性）与 `passed`。

## 适用场景

**适合：**
- 10 kV 辐射状馈线分布式光伏可开放容量初算、越限瓶颈定位（哪条母线/哪条线路先越限）；
- 逆变器无功控制（unity / 恒功率因数 / Volt-Var）对电压与接纳能力的影响对比；
- 低电压穿越曲线符合性快速筛查与动态无功电流需求估算；
- 教学/研究中的配电网新能源并网算例。

**不适合：**
- 含环网、多电源的输配电网潮流 → 用 `power-flow-analysis`（NR 法）；
- 不对称故障/短路电流 → 用 `short-circuit-analysis`；
- 机电/电磁暂态级别的 LVRT 动态过程（锁相环、电流限幅、Chopper 等）→ 本技能的 LVRT 是对**给定电压轨迹**的规则校核，不求解逆变器详细控制动态；
- LVRT 曲线与并网标准条款请以项目所在电网最新标准为准，模板曲线仅为示例。

## 输入输出

### 输入（算例 JSON）

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `meta.base_mva` / `meta.base_kv` | number | MVA / kV | 否（10/10） | 基准（Zbase = kV²/MVA） |
| `settings.vmax_pu` / `vmin_pu` | number | pu | 否（1.07/0.95） | 电压限值 |
| `settings.tol_pu` / `max_iter` | number/int | pu / — | 否（1e-9/80） | 前推回代收敛精度与上限 |
| `settings.branch_loading_limit_pct` | number | % | 否（100） | 支路热稳限值 |
| `settings.hosting_search_max_mw` | number | MW | 否（50） | 逐母线单点接入搜索上限 |
| `settings.hosting_scale_max` / `hosting_tol_scale` | number | — | 否（500 / 1e-4） | 统一比例接入搜索上限与收敛精度 |
| `buses[].id` | id | — | 是 | 母线唯一编号；恰有一个 `type="slack"`（可带 `vm_pu`，默认 1.0） |
| `buses[].pd_mw` / `qd_mvar` | number | MW / Mvar | 否（0） | 恒功率负荷 |
| `branches[].from` / `to` | id | — | 是 | 必须构成**连通无环**辐射网（支路数 = 母线数−1） |
| `branches[].r_pu` / `x_pu` | number | pu | 是 | 线路阻抗 |
| `branches[].rating_mva` | number | MVA | 否 | 额定容量；缺省不检查热稳 |
| `pv[].id` / `pv[].bus` | string / id | — | 是 | PV 编号与接入母线 |
| `pv[].rated_mw` | number | MW | 是 | 额定有功（`scale=1` 时的注入） |
| `pv[].q_mode` | string | — | 否（unity） | `unity`（Q=0）/ `fixed_pf`（恒功率因数）/ `volt_var`（按 `v_q_curve`） |
| `pv[].pf` | number | — | fixed_pf 时 | 功率因数（0<pf≤1），`Q = P·tan(acos(pf))` |
| `pv[].q_rated_mvar` | number | Mvar | 否 | Volt-Var 曲线倍率基准（缺省 0.44×rated_mw） |
| `pv[].v_q_curve` | `[[v_pu, q_pu], …]` | — | 否 | Volt-Var 曲线（q 为标幺，正=发出无功），电压严格递增；默认 `[[0.92,0.44],[0.98,0],[1.02,0],[1.08,-0.44]]` |
| `lvrt.curve` | `[[v_pu, t_max_s], …]` | — | lvrt 时 | 低穿曲线：电压越低允许切除时间越短；要求 v 严格递增且 `t_max` 单调不减；默认 `[[0.0,0.15],[0.2,0.625],[0.9,2.0]]` |
| `lvrt.reactive_k` / `max_reactive_pu` | number | — | 否（1.5 / 1.05） | 动态无功电流系数 `k` 与上限（标幺，基于额定电流） |
| `lvrt.events[].id` / `points` | string / `[[t_s, v_pu], …]` | — | 是 | 电压跌落轨迹（分段线性，时间严格递增） |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `hosting_uniform` | `base_case`（基准越限信息）、`scale_factor`、`total_pv_mw`、`limiting_constraint`、`at_capacity{max_voltage_pu, min_voltage_pu, total_loss_mw, worst_loading_pct, p_max_bus}`、`voltage_profile`、`reached_search_limit` |
| `per_bus.per_bus[]` | 每个非平衡母线：`bus, hosting_mw, reached_search_limit, limiting_constraint, max_voltage_pu`（其余 PV 置零、单点接入） |
| `lvrt.events[]` | `id, passed_ride_through, min_voltage_pu, t_min_voltage_s, duration_below_0p9_s, worst_time_margin_s, first_violation, max_reactive_current_requirement_pu, t_at_max_req_s, v_at_max_req_pu` |
| `base_voltage_profile[]` | 无 PV 时母线电压/相角 |
| `checks[]` / `passed` | `radial_power_balance`、`hosting_boundary`、`lvrt_curve_monotonic`、`per_bus_hosting_nonnegative` |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 算例/结果路径 |
| `--mode` | CLI | `all` | `hosting`（只算接纳能力）、`lvrt`（只算低穿）、`all` |
| `--selftest` | CLI | — | 内置自检 |
| `settings.vmax_pu` | 算例 | 1.07 | 过压是配电网光伏消纳最常见的约束 |
| `settings.hosting_search_max_mw` | 算例 | 50 | 逐母线搜索上限；达到上限记 `reached_search_limit=true` |
| `lvrt.reactive_k` | 算例 | 1.5 | 动态无功电流需求 `ΔIq ≥ k·(0.9−V)·In`，上限 `max_reactive_pu` |
| `lvrt.curve` | 算例 | 见上 | 典型示例曲线，不代表特定标准；请按项目并网标准替换 |

## 工作流程

1. **校验并建辐射树**：BFS 从平衡母线确定父子关系与遍历顺序；支路数 ≠ 母线数−1、不连通、有环均报错。
2. **前推回代潮流**：以 `s_draw = 负荷 − PV注入` 计算各母线注入电流 `conj(S/V)`；回代汇总支路电流；前推更新母线电压 `V_child = V_parent − z·I_br`；Volt-Var 的无功在每次迭代内按当前电压插值更新；收敛判据 `max|ΔV| < tol`。
3. **约束检查**：母线 `vmin ≤ vm ≤ vmax`；支路 `max(|S_from|,|S_to|)/rating ≤ 限值%`；记录越限清单。
4. **接纳能力二分**：统一比例接入从 1 倍起倍增至越限，再在 `[0, f_hi]` 上二分；逐母线单点接入在 `[0, search_max]` 上二分。边界处输出越限原因。
5. **LVRT 评估**：对轨迹插值加密采样，按 `t ≤ t_allowed(V(t))` 判穿越；计算低于 0.9 pu 时长、首次违规与动态无功需求。
6. **校验并输出**：`checks` 全过则 `passed=true`，退出码 0；否则 1；输入错误 2。

```bash
python scripts/renewable_integration.py --case templates/case_feeder.json --out result.json --mode all
```

## 验证方式

1. **内置自检**（必须通过）：

   ```bash
   python scripts/renewable_integration.py --selftest
   ```

   | 自检项 | 判据 | 当前结果 |
   |---|---|---|
   | `two_bus_voltage_equation` | `|V₂ − (V₁ − z·conj(S/V₂))| < 1e-8 pu` | 4.2e-14 pu，4 次迭代 |
   | `power_balance` | 有功/无功平衡误差 < 1e-6 | 约 1e-11 |
   | `voltage_rises_with_pv` | V₂ 随 PV 增大严格上升 | 0.99639 → 0.99790 → 0.99940 pu |
   | `hosting_boundary` | f_hc 可行、略增即越限 | scale=11.98，5.99 MW，1-2 支路热稳越限 |
   | `lvrt_classification` | 0.2 pu 持续 0.3 s 通过；0.8 s 不通过 | 通过/不通过符合预期，max ΔIq=1.05 pu |
   | `lvrt_reactive_current` | V=0.2 pu 时 `min(1.5×0.7,1.05)=1.05` | 1.050 pu |

2. **结果自带判据**：`radial_power_balance`（功率平衡）、`hosting_boundary`（接纳能力点可行且略增即越限）、`lvrt_curve_monotonic`、`per_bus_hosting_nonnegative`。
3. **模板算例参考结果**（`templates/case_feeder.json`，5 母线 10 kV，PV1=1.0 MW@5 恒单位功率因数，PV2=0.8 MW@4 Volt-Var）：
   - 统一比例接纳能力：`scale_factor = 15.2334`，总 PV = **27.42 MW**，限制因素 `overvoltage bus 5: 1.0700 pu`，此时最大电压 1.07 pu（母线 5）、最重支路负载率 82.81%、网损 2.413 MW；
   - 逐母线单点接入（其余 PV=0）：母线 2 ≥20 MW（达搜索上限），母线 3 ≥20 MW（达上限），母线 4 = 12.67 MW（母线 4 过压 1.107 pu），母线 5 = 17.78 MW（母线 5 过压 1.078 pu）；
   - LVRT：`grid_dip_pass`（0.2 pu/0.3 s，低于 0.9 pu 时长 0.3438 s）通过，max ΔIq=1.05 pu；`grid_dip_fail`（0.2 pu/0.8 s）不通过，首次违规 t=0.82 s、V=0.2 pu（允许 0.625 s）。
4. 公式、判据与推导详见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, json, math, sys, pathlib`）。前推回代自实现，无需 numpy/OpenDSS。

## 常见陷阱

- **只能算辐射网**：支路数 ≠ 母线数−1、不连通或有环直接报错；环网请用 NR 法技能。
- **平衡母线电压**：`slack` 母线 `vm_pu` 是电压基准，tol 收敛后不会改变；PV 注入不改变平衡母线电压。
- **Volt-Var 的 q 符号**：`v_q_curve` 正值为发出无功（抬电压），负值为吸收无功（压电压）；高压时吸收无功的曲线段应为负值。
- **热稳限值**：模板支路额定容量为示例值（30 MVA），真实馈线通常 6~10 MVA；改小后限制因素常从过压转为线路载流。
- **LVRT 是规则校核不是动态仿真**：只判断给定电压轨迹是否在曲线允许范围内，并估算无功电流需求；曲线语义为"在电压 V 下最早允许切除时间为 t_max(V)"。
- 逐母线接纳能力是"单点接入、其余 PV 置零"的口径，与统一比例接入结果不可直接相加。

## 目录结构

```
renewable-grid-integration/
├── SKILL.md
├── references/verification.md         前推回代方程、接纳能力与 LVRT 判据
├── scripts/renewable_integration.py   潮流/接纳能力/LVRT + 自检
└── templates/case_feeder.json         5 母线 10 kV 馈线模板
```
