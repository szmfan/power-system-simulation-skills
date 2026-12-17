---
name: power-flow-analysis
version: 1.0.0
display_name: 电力系统潮流计算
display_name_en: Power Flow Analysis
description: "Newton-Raphson 极坐标潮流计算：读取节点/支路算例 JSON，形成节点导纳矩阵，求解母线电压幅值与相角、支路功率与网损，支持 PV 母线无功限值转 PQ 与电压/热稳越限检查。当用户需要潮流计算、潮流分析、会计算例、节点电压、网损、支路负载率、无功限值切换或校验潮流结果时使用。Power flow solver (Newton-Raphson, polar form) with bus voltage magnitudes/angles, branch flows, losses, reactive-limit PV-to-PQ switching and voltage/thermal limit checks."
description_zh: "Newton-Raphson 极坐标潮流计算：读取节点/支路算例 JSON，形成节点导纳矩阵，求解母线电压幅值与相角、支路功率与网损，支持 PV 母线无功限值转 PQ 与电压/热稳越限检查。适用于输配电网稳态潮流、无功限值切换分析、网损与负载率评估。"
description_en: "Newton-Raphson polar power flow solver: builds the bus admittance matrix from a JSON case, solves bus voltage magnitudes/angles, branch flows and losses, handles PV-to-PQ reactive-limit switching, and reports voltage/thermal limit violations."
category: power-simulation
tags: [潮流计算, Newton-Raphson, 节点导纳矩阵, 网损, 无功限值, 电压校核, 电力仿真]
author: szmfan
agent_created: true
---

# 电力系统潮流计算（power-flow-analysis）

## 用途

对输/配电网给定算例做稳态交流潮流计算，输出：

- 各母线电压幅值 `vm_pu`、相角 `va_deg` 与注入有功/无功；
- 各支路两端有功/无功潮流、损耗、负载率；
- 全网发电、负荷、网损汇总与越限清单（电压、支路载流）；
- 结构化校验结果 `checks` 与总判定 `passed`。

求解方法：极坐标 Newton-Raphson；支路支持 `r/x/b`、from 侧非标准变比 `tap`；PV 母线无功越限时按限值转换为 PQ 再求解（单向切换）。

## 适用场景

**适合：**
- 输电网/配电网稳态潮流、基准方式与检修方式对比；
- 无功限值切换（PV→PQ）对电压水平的影响；
- 网损计算、支路负载率/电压越限筛查；
- 作为暂态稳定（`transient-stability-analysis`）等下游分析的初始运行点。

**不适合：**
- 辐射状配电馈线含分布式 PV 的接纳能力分析 → 用 `renewable-grid-integration`；
- 短路电流、不对称故障 → 用 `short-circuit-analysis`；
- 含详细发电机/励磁/调速器模型的机电暂态 → 本技能只做稳态。

## 输入输出

### 输入（算例 JSON）

| 字段 | 类型 | 单位 | 必填 | 说明 |
|---|---|---|---|---|
| `meta.base_mva` | number | MVA | 否（默认 100） | 基准容量，所有 pu 值按此折算 |
| `meta.name` | string | — | 否 | 算例名称 |
| `settings.tol` | number | pu | 否（1e-8） | 功率不平衡收敛精度 |
| `settings.max_iter` | int | — | 否（30） | 最大迭代次数 |
| `settings.vmin_pu` / `vmax_pu` | number | pu | 否（0.95/1.05） | 全局电压限值，可被母线字段覆盖 |
| `settings.enforce_q_limits` | bool | — | 否（true） | 是否启用 PV→PQ 无功限值切换 |
| `buses[].id` | int/string | — | 是 | 母线唯一编号 |
| `buses[].type` | string | — | 否（pq） | `slack` / `pv` / `pq`（兼容 `ref`、`1/2/3`）；必须恰有一个 slack |
| `buses[].vm_pu` / `va_deg` | number | pu / ° | pv/slack 必填 | PV 电压设定值；slack 电压与相角（默认 1.0/0） |
| `buses[].pd_mw` / `qd_mvar` | number | MW / Mvar | 否 | 负荷（正值为用电） |
| `buses[].gen_mw` / `gen_mvar` | number | MW / Mvar | 否 | 发电计划；PQ 母线一般置 0 |
| `buses[].qmax_mvar` / `qmin_mvar` | number | Mvar | 否（±∞） | PV 母线无功上下限 |
| `buses[].vmin_pu` / `vmax_pu` | number | pu | 否 | 单母线电压限值 |
| `branches[].from` / `to` | id | — | 是 | 支路两端母线 id |
| `branches[].r_pu` / `x_pu` | number | pu | 是（至少一个非零） | 串联阻抗 |
| `branches[].b_pu` | number | pu | 否（0） | 线路总充电电纳（两端各一半） |
| `branches[].tap` | number | — | 否（1.0） | from 侧非标准变比（>0） |
| `branches[].rating_mva` | number | MVA | 否 | 额定容量，用于负载率检查；缺省不检查 |

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `converged` / `iterations` / `max_mismatch_pu` | 收敛标志、迭代次数、最终最大功率不平衡 |
| `buses[]` | `id, name, type, vm_pu, va_deg, p_inj_mw, q_inj_mvar, gen_mw, gen_mvar, vmin_pu, vmax_pu, q_limit_hit` |
| `branches[]` | `from, to, p_from_mw, q_from_mvar, p_to_mw, q_to_mvar, loss_mw, loss_mvar, loading_pct` |
| `summary` | `total_gen_mw/mvar, total_load_mw/mvar, total_loss_mw/mvar, max_vm_pu, min_vm_pu, worst_loading_pct, violations[]` |
| `checks[]` | 每条含 `name, passed, value, criterion`：`convergence`、`active_power_balance`、`reactive_power_balance`、`voltage_limits`、`branch_loading` |
| `passed` | 全部 `checks` 通过才为 `true` |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` | CLI | — | 算例 JSON 路径 |
| `--out` | CLI | stdout | 结果 JSON 输出路径 |
| `--tol` | CLI | 算例 `settings.tol` | 覆盖收敛精度（pu） |
| `--max-iter` | CLI | 算例 `settings.max_iter` | 覆盖最大迭代次数 |
| `--no-q-limits` | CLI | 关闭 | 禁用 PV→PQ 切换（保留 PV 设定电压） |
| `--selftest` | CLI | — | 运行内置自检（不读算例） |
| `qmax_mvar/qmin_mvar` | 算例 `buses[]` | ±∞ | 触发 `q_limit_hit=true` 并按限值转为 PQ |
| `rating_mva` | 算例 `branches[]` | 0（不检查） | 负载率 = max(\|S_from\|,\|S_to\|)/rating×100% |

## 工作流程

1. **校验算例**：`normalize_case` 检查必填字段、母线 id 唯一、slack 数量、支路阻抗/变比合法性；非法输入退出码 2。
2. **形成导纳矩阵**：按 `tap` 与 `b_pu` 组装 `Ybus`。
3. **Newton-Raphson 迭代**：状态量为非平衡母线相角 + PQ 母线电压幅值，极坐标雅可比 + 列主元高斯消去；电压幅值骤降时自动减半步长。
4. **无功限值切换**：收敛后检查 PV 母线 `Qg = Q_inj + Qd` 是否越限；越限则固定 `gen_mvar` 为限值、母线转 PQ 并重解（最多 n+2 轮）。
5. **结果汇总**：支路两端功率与损耗、系统功率平衡、电压/负载率越限清单、`checks` 判定。
6. 退出码：0 通过；1 未收敛或判据未通过；2 输入错误。

```bash
python scripts/power_flow.py --case templates/case_9bus.json --out result.json
```

## 验证方式

1. **内置自检**（必须通过）：

   ```bash
   python scripts/power_flow.py --selftest
   ```

   | 自检项 | 判据 | 说明 |
   |---|---|---|
   | `two_bus_analytic` | 误差 < 1e-5 pu / 1e-3° | 两母线解析解 V₂=0.834149∠−17.44° 对比 |
   | `case9_matches_matpower_reference` | max\|ΔVm\|<2e-4 pu，max\|Δθ\|<0.02° | WSCC 9 母线模板与 MATPOWER case9 基准比对 |
   | `pv_to_pq_q_limit` | 收敛且恰有 1 台机触发 | 收紧 2 号机 qmax 至 5 Mvar 后应转 PQ |

2. **结果自带判据**（`checks`）：收敛残差 < `tol`；有功/无功平衡误差 ≤ 1e-5×max(1, 负荷)；电压限值；支路负载率 ≤ 100%。`passed=true` 才视为算例合格，退出码 0。
3. **9 母线模板参考值**（100 MVA 基准）：母线电压 1.040/1.025/1.025/1.025788/1.012654/1.032353/1.015883/1.025769/0.995631 pu；总网损 4.641 MW；平衡机出力 71.641 MW。
4. 公式推导、解析解与判据细节见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, json, math, sys, pathlib`），无第三方包、无 MATLAB 依赖。
- 输入/输出均为 UTF-8 JSON；脚本可在任意工作目录通过绝对/相对路径调用。

## 常见陷阱

- 支路 `b_pu` 给的是**总**充电电纳（两端各一半），不要把单端值当总值填。
- 算例把负荷写成负发电也能收敛，但 `total_gen/total_load` 汇总会失真——负荷请填 `pd_mw/qd_mvar`。
- 初始 PV 电压设定值低于电压下限会被 `voltage_limits` 判失败，这是有意暴露越限。
- 无功限值切换为单向（PV→PQ），不自动回切；需要双向切换时请手动调整限值后重算。

## 目录结构

```
power-flow-analysis/
├── SKILL.md
├── references/verification.md     公式、解析基准与判据说明
├── scripts/power_flow.py          求解器 + 自检
└── templates/case_9bus.json       WSCC 9 母线模板
```
