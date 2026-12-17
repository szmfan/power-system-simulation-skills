# transient-stability-analysis 验证说明

## 1. 模型方程

### 1.1 单机无穷大（SMIB）

```
Pe(δ) = (E'·V∞ / X) · sinδ
dδ/dt  = Δω
dΔω/dt = (ω_s / 2H)·(Pm − Pe) − (D / 2H)·Δω ,   ω_s = 2π f
δ0 = asin(Pm·X_pre / (E'·V∞))
```

分段电抗：故障前 `X_pre`，故障中 `X_fault`（≥1e6 表示 Pe≈0），切除后 `X_post`。

**等面积定则**：当 `D=0`、系统首摆稳定时，加速面积 `A_acc = ∫_{δ0}^{δc} (Pm − Pe_fault) dδ` 与减速面积 `A_dec = ∫_{δc}^{δmax} (Pe_post − Pm) dδ` 应相等。脚本在故障段/故障后段对轨迹做梯形积分并输出 `relative_residual = |A_acc − A_dec| / A_acc`（判据 < 0.05）。

### 1.2 多机经典二阶模型

1. 潮流解出 `V_i∠θ_i`、发电机出力 `S_gi = P_gi + jQ_gi`（`P_gi = 母线净注入 + 本地负荷`）；
2. 内电势 `E'_i = V_i + jX'_{di}·I_i`，`I_i = conj(S_gi / V_i)`，`δ_i0 = ∠E'_i`，`|E'_i|` 恒定；
3. 负荷按恒阻抗处理：`y_Li = conj(S_Li)/|V_i0|²` 并入网络；
4. 增广网络：每条发电机母线经 `jX'_{di}` 接内电势节点，Kron 降阶：
   `Y_red = Y_GG − Y_GN · inv(Y_NN) · Y_NG`；
5. 故障：故障母线对角元加 `1/zf` 后重新降阶；`restore` 用故障前 `Y_red`，`trip_branch` 重建去线网络后重新降阶；
6. 摆动方程：`dδ_i/dt = Δω_i`，`dΔω_i/dt = (ω_s/2H_i)(Pm_i − Pe_i) − (D_i/2H_i)Δω_i`，
   `Pe_i = Re(E_i · conj(Σ_j Y_red,ij E_j))`，`E_i = |E'_i|∠δ_i`；
7. 指标：相对功角差 `max_{i<j}|δ_i − δ_j|`；稳定判据 `max_t max_{i<j}|δ_i−δ_j| < 180°`；
   COI 频率 `f_coi = (ω_s + Σ H_i Δω_i / Σ H_i) / 2π`。

积分器：经典 RK4，事件时刻（`t_fault`、`t_clear`）自动把步长截断为剩余时间；`--cct` 采用二分法（最多 16 次，精度约 2e-4 s），失稳判据提前终止以加速。

## 2. 基准与自检

| 算例 | 配置 | 结果 |
|---|---|---|
| SMIB 自检 | E'=1.2, V∞=1.0, X_pre=0.6, X_fault=∞, X_post=0.9, Pm=0.9, H=5 s, D=0 | δ0=26.744°；解析 CCT ≈ 0.188 s；数值 CCT 1.1881 s（即切除时长 0.1881 s） |
| SMIB 自检（0.18 s 切除） | 同上 | 稳定，max 119.02°，等面积残差 0.0 |
| SMIB 自检（0.05 / 0.45 s） | 同上 | 稳定 max 64.2° / 失稳 |
| SMIB 模板（0.10 s 切除） | 同上，`t_fault=1.0`，`t_clear=1.1` | 稳定，max 76.29° |

SMIB 解析 CCT 推导：`δ0=asin(0.45)=0.4668 rad`，`δmax=π−asin(0.9/1.333)=2.398 rad`，令 `A_acc=A_dec` 得 `cosδc=0.568 → δc=0.9665 rad`；故障期间 `δ''=ω_s·Pm/(2H)=28.27 rad/s²` → `t_c=√(2(δc−δ0)/28.27)=0.188 s`。脚本数值 CCT 与之一致（0.1881 s）。

## 3. 9 母线经典模型模板（`templates/case_9bus_classical.json`）

初始潮流与 `power-flow-analysis` 的 WSCC 9 母线一致（1.040/1.025/1.025…，负荷 90+j30 @5、100+j35 @7、125+j50 @9）；发电机 `H=[23.64, 6.4, 3.01] s`、`X'd=[0.0608, 0.1198, 0.1813] pu`（均按 100 MVA 系统基准确认，仅作教学/验证）。故障：母线 7、`zf=0.001 pu`、1.0 s 发生、1.1 s 切除并跳开 6-7 线路。

| 指标 | 结果 |
|---|---|
| 初始平衡 `max|Pe0 − Pm|` | 0.0 pu |
| 稳定判定（t_clear=1.1 s） | 稳定 |
| 最大相对功角差 | 42.89° |
| 临界切除时间 | 1.294 s（切除时长 0.294 s），夹逼验证 ±0.01 s 通过 |

## 4. 校验项

| check | 判据 |
|---|---|
| `prefault_equilibrium`（classical） | `max|Pe0 − Pm| < 1e-5 pu`，确保初值自洽（恒定阻抗负荷与 E' 构造一致时应为 0） |
| `equal_area_energy_balance`（SMIB） | D=0、稳定且完整摆开时等面积相对残差 < 5%；否则记"不适用"且通过 |
| `cct_bisection_bracket` | 若 `t_fault+0.01 < CCT < t_end−0.01`：`CCT−0.01` 稳定且 `CCT+0.01` 失稳 |
| `simulation_completed` | `t_end ≥ t_clear` |

## 5. 数值注意事项

- `dt=0.005 s` 为默认；求精确 CCT 或强非线性摆开时建议 `dt ≤ 0.002 s`。
- 金属性故障 `zf_pu` 过小（<1e-6）会使 `Y_red` 病态，脚本在 `|zf|<1e-9` 时自动取 `1e-6`。
- `D_pu`非零时能量不再守恒，等面积项自动跳过。
- 若用户给 `generators[].pm_pu` 与潮流出力不同，`prefault_equilibrium` 会给出误差并判失败——这是提醒先把运行点调平。
