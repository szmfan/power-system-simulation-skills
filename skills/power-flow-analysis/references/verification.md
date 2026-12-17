# power-flow-analysis 验证说明

## 1. 数学模型

支路（from f → to t，串联阻抗 z = r + jx，总充电电纳 b，from 侧变比 τ）：

```
y = 1/z
Y_ff += y/τ² + j b/2      Y_ft += -y/τ
Y_tf += -y/τ              Y_tt += y + j b/2
```

极坐标 Newton-Raphson（状态量：非平衡母线相角 θ、PQ 母线幅值 V）：

```
P_i = V_i Σ_k V_k (G_ik cosθ_ik + B_ik sinθ_ik)
Q_i = V_i Σ_k V_k (G_ik sinθ_ik − B_ik cosθ_ik)
J · [Δθ; ΔV] = [P_spec − P_calc; Q_spec − Q_calc]
```

雅可比分块（i≠k 时 θ_ik = θ_i − θ_k）：

```
H_ik = V_i V_k (G_ik sinθ_ik − B_ik cosθ_ik)      H_ii = −Q_i − B_ii V_i²
N_ik = V_i (G_ik cosθ_ik + B_ik sinθ_ik)          N_ii = P_i/V_i + G_ii V_i
M_ik = −V_i V_k (G_ik cosθ_ik + B_ik sinθ_ik)     M_ii = P_i − G_ii V_i²
L_ik = V_i (G_ik sinθ_ik − B_ik cosθ_ik)          L_ii = Q_i/V_i − B_ii V_i
```

## 2. 解析基准（两母线）

平衡母线 V₁ = 1∠0，线路纯电抗 X = 0.5 pu，PQ 负荷 S_L = 0.5 + j0.2 pu。

由 P = V₁V₂ sinδ / X、Q = V₁V₂ cosδ / X − V₂²/X 消去 δ：

```
V₂⁴ − (1 − 2QX) V₂² + (P² + Q²) X² = 0
V₂² = [0.8 + sqrt(0.64 − 4×0.0725)] / 2 = 0.695837  →  V₂ = 0.834149 pu
δ  = asin(PX / V₂) = 17.440°  →  θ₂ = −17.440°
```

脚本自检项 `two_bus_analytic` 要求 V₂ 误差 < 1e-5 pu、θ₂ 误差 < 1e-3°。

## 3. 9 母线回归基准（WSCC / MATPOWER case9）

基准 100 MVA；负荷：母线 5 = 90+j30，母线 7 = 100+j35，母线 9 = 125+j50；发电：母线 2 = 163 MW，母线 3 = 85 MW，母线 1 为平衡机；线路数据与 `templates/case_9bus.json` 一致（含线路充电电纳）。

| 母线 | Vm (pu) | θ (°) | Pg (MW) | Qg (Mvar) |
|---|---|---|---|---|
| 1 | 1.040000 | 0.0000 | 71.641 | 27.046 |
| 2 | 1.025000 | 9.2800 | 163.000 | 6.654 |
| 3 | 1.025000 | 4.6648 | 85.000 | −10.860 |
| 4 | 1.025788 | −2.2168 | 0 | 0 |
| 5 | 1.012654 | −3.6874 | 0 | 0 |
| 6 | 1.032353 | 1.9667 | 0 | 0 |
| 7 | 1.015883 | 0.7275 | 0 | 0 |
| 8 | 1.025769 | 3.7197 | 0 | 0 |
| 9 | 0.995631 | −3.9888 | 0 | 0 |

汇总：总发电 319.641 MW，总负荷 315 MW，总网损 4.641 MW，总无功发电 22.84 Mvar，负荷无功 115 Mvar，线路充电无功使网损无功为 −92.16 Mvar。

## 4. 判据与容差

| check | 判据 |
|---|---|
| `convergence` | 最终最大功率不平衡 < `tol`（默认 1e-8 pu） |
| `active_power_balance` | \|ΣPgen − ΣPload − ΣPloss\| ≤ 1e-5 × max(1, Pload) MW |
| `reactive_power_balance` | \|ΣQgen − ΣQload − ΣQloss\| ≤ 1e-5 × max(1, Qload) Mvar |
| `voltage_limits` | 所有母线 `vmin_pu ≤ vm ≤ vmax_pu` |
| `branch_loading` | 提供 `rating_mva` 的支路 max(\|S_from\|,\|S_to\|)/rating ≤ 100% |

## 5. 已验证的边界情形

- **无功限值**：模板中把母线 2 的 `qmax_mvar` 改为 5（原出力约 6.65 Mvar）→ 该母线 `q_limit_hit=true`，转为 PQ 后用 8 轮总迭代收敛，且 `passed=true`。
- **PV 电压设定值**：PV 母线的 `vm_pu` 固定不变，`gen_mvar` 由收敛后注入无功反算。
- **非标准变比**：`tap` 仅作用于 from 侧，`tap=1` 时退化为标准模型。
