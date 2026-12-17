# renewable-grid-integration 验证说明

## 1. 辐射状馈线前推回代潮流

设负荷为恒功率、PV 注入为恒功率（Volt-Var 时无功随本地电压变化）。定义各母线净抽取功率 `S_d = S_load − S_PV`（pu），根节点（平衡母线）电压 `V_root` 固定。

**回代**（从末梢向根）：`I_i = conj(S_d,i / V_i)`，支路电流 `I_br(parent→child) = Σ_{j∈subtree(child)} I_j`。

**前推**（从根向末梢）：`V_child = V_parent − z_br · I_br`。

收敛判据：`max_i |V_i^{(k+1)} − V_i^{(k)}| < tol`。支路首端功率 `S_p = V_parent · conj(I_br)·S_base`，末端功率 `S_c = S_p − |I_br|²·z·S_base`。平衡母线注入 `S_slack = Σ_{root 出线} S_p`；功率平衡要求 `ΣS_slack + ΣS_PV = ΣS_load + ΣS_loss`。

**两母线解析校验**（自检）：`V₁=1∠0`，`z=0.03+j0.02`，负荷 `1.0+j0.3 MVA`，PV `0.5 MW`，基准 10 MVA：

```
V₂ = V₁ − z · conj(S_draw / V₂),   S_draw = (0.5 + j0.3)/10 pu
```

残差 4.2e-14 pu；且 V₂ 随 PV 注入单调上升（0.99639 → 0.99790 → 0.99940 pu）。

## 2. 接纳能力定义与判据

- **统一比例接入**：所有 PV 的 `rated_mw` 与 Volt-Var 无功容量同乘系数 `scale`，求满足全部约束的最大 `scale`；
- **逐母线单点接入**：仅保留一台候选母线 PV（单位功率因数、其余 PV 置零），求满足约束的最大 MW（上限 `hosting_search_max_mw`）；
- 约束：`vmin ≤ vm ≤ vmax`、支路负载率 ≤ `branch_loading_limit_pct`；
- 二分流程：先翻倍到越限，再在 `[可行下界, 越限上界]` 二分至 `hosting_tol_scale`；
- **边界校验**：`hosting_boundary` 要求 `scale_hc` 可行且 `scale_hc` 略增（二分上界）越限，`limiting_constraint` 取自越限侧首个违反项。

### 模板结果（`templates/case_feeder.json`，rating=30 MVA）

| 项目 | 结果 |
|---|---|
| 基准方式（无 PV） | 电压 0.9965~1.0000 pu，负荷 1.8 MW，网损小 |
| 统一比例接纳能力 | `scale=15.2334`，总 PV = 27.42 MW，限制：母线 5 过压 1.07 pu |
| 容量点状态 | max V=1.0700@bus5，worst loading=82.81%，loss=2.413 MW |
| 单点接入 bus2 | ≥ 20 MW（达搜索上限） |
| 单点接入 bus3 | ≥ 20 MW（达搜索上限） |
| 单点接入 bus4 | 12.67 MW（母线 4 过压 1.107 pu） |
| 单点接入 bus5 | 17.78 MW（母线 5 过压 1.078 pu） |

## 3. LVRT 校核

曲线语义：`t_max(V)` 为在电压 `V` 下允许切除的最晚时刻（分段线性插值，`V ≥ 曲线最高电压` 时 `t_max=∞`，要求不脱网）。轨迹采样（原始点 + 每段中点）满足 `t ≤ t_max(V(t))` 即通过；否则记录首次违规点。

- 低于 0.9 pu 持续时间：对相邻轨迹点分段积分（线性幅值穿过 0.9 pu 处精确断点）；
- 动态无功电流需求：`ΔIq = min(k·(0.9 − V), I_max)`（`V<0.9`），标幺基于额定电流，取轨迹上最大值；
- 模板曲线 `[[0.0,0.15],[0.2,0.625],[0.9,2.0]]` 为教学示例，非特定标准条款。

### 模板结果

| 事件 | 轨迹 | 结果 |
|---|---|---|
| `grid_dip_pass` | 0.2 pu 维持 0.3 s（0.02→0.32 s） | 通过；低于 0.9 时长 0.3438 s；max ΔIq = 1.05 pu |
| `grid_dip_fail` | 0.2 pu 维持 0.8 s（0.02→0.82 s） | 不通过；首次违规 t=0.82 s、V=0.2 pu（允许 0.625 s）；低于 0.9 时长 0.8437 s |

## 4. 校验项

| check | 判据 |
|---|---|
| `radial_power_balance` | 基准方式有功/无功平衡误差 < 1e-5（MW/Mvar） |
| `hosting_boundary` | 接纳能力点可行、略增即越限 |
| `lvrt_curve_monotonic` | 输入曲线满足 `v` 严格递增、`t_max` 单调不减（在算例解析阶段强制校验，检查项记录曲线电压断点） |
| `per_bus_hosting_nonnegative` | 逐母线接纳能力均 ≥ 0 |
