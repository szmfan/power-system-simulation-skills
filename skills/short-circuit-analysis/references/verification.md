# short-circuit-analysis 验证说明

## 1. 等效电压源与阻抗基准

- 基准阻抗 `Zbase = base_kv² / base_mva`（Ω），基准电流 `Ibase = base_mva / (√3·base_kv)`（kA）。
- 等效电压源（IEC 60909）：`E = c·Un/√3`，标幺值 `E_pu = c`；`c` 取故障母线 `voltage_factor_c`。
- 电源内阻抗：`|z1| = base_mva / sc_mva`，`R/X = r_over_x` → `x1 = |z1|/√(1+(R/X)²)`，`r1 = (R/X)·x1`；
  负序 `z2 = r1 + j·k2·x1`，零序 `z0 = r1 + j·k0·x1`（`k2=x2_over_x1`，`k0=x0_over_x1`）。

## 2. 序网与故障电流公式

`Z1 = inv(Y1)`，`Z2 = inv(Y2)`，`Z0 = inv(Y0)`；记 `Z1kk, Z2kk, Z0kk` 为故障母线对角元，`Zf` 为故障阻抗。

| 故障 | 序电流/边界条件 | 故障电流 |
|---|---|---|
| 3ph | `I1 = E/(Z1kk+Zf)`，`I2=I0=0` | `Ia=Ib=Ic=I1`；`ikss = |I1|·Ibase` |
| slg | `I1=I2=I0=E/(Z1kk+Z2kk+Z0kk+3Zf)` | `Ia=3I1`，`Ib=Ic=0`；`ikss = 3|I1|·Ibase` |
| ll | `I1 = E/(Z1kk+Z2kk+Zf)`，`I2=−I1` | `Ib = −j√3·I1`，`Ic = +j√3·I1`，`Ia=0`；`ikss = √3|I1|·Ibase` |
| llg | `Z0' = Z0kk+3Zf`，`I1 = E/[Z1kk + Z2kk·Z0'/(Z2kk+Z0')]`，`I2=−I1·Z0'/(Z2kk+Z0')`，`I0=−I1·Z2kk/(Z2kk+Z0')` | `Ia=I1+I2+I0=0`，`Ib=a²I1+aI2+I0`，`Ic=aI1+a²I2+I0`；`ikss = max(|Ib|,|Ic|)·Ibase`，接地电流 `3|I0|·Ibase` |

对称分量反变换：`I_a = I1+I2+I0`，`I_b = a²I1 + aI2 + I0`，`I_c = aI1 + a²I2 + I_0`，`a = e^{j120°}`。

冲击峰值（3ph）：`κ = 1.02 + 0.98·exp(−3·R/X)`，`ip = κ·√2·ikss`，R/X 取自故障点正序等值阻抗 `Z1kk`（R<0 时取 0）。

## 3. 解析自检基准

**对称 2 母线**（selftest）：`z_src = 100/5000` 模值，R/X=0.1 → `z_src = 0.001990 + j0.019901`；线路 `0.02 + j0.10`；
`Zth = 0.021990 + j0.119901`，`|Zth| = 0.121900`；`E=1.1`，`Ibase = 100/(√3·110) = 0.524864 kA`
→ `ikss_3ph = 1.1/0.121900 × 0.524864 = 4.7362 kA`。
令 `Z0 = Z2 = Z1` 时：SLG = 3ph = 4.7362 kA；LL = (√3/2)×4.7362 = 4.1017 kA；LLG 相电流 = 4.7362 kA。

**不对称 SLG**：`Z1 = 0.01+j0.25`，`Z2 = Z1`，`Z0 = 0.03+j0.55`，`E=1.1`，10.5 kV
→ `Ia = 3×1.1/(0.04+j0.80) × 100/(√3×10.5) = 17.2617 kA`。

## 4. 模板算例参考结果（`templates/case_3bus_fault.json`）

母线 1：110 kV，5000 MVA 电网（R/X=0.1）电源；1-2 线路 `0.02+j0.08`，零序 `0.06+j0.24`；
2-3 变压器 `0.005+j0.2625`（40 MVA，uk=10.5%），零序同正序；c=1.1。

| 故障 | ikss (kA) | 附注 |
|---|---|---|
| Bus2 3ph | 5.6441 | κ=1.527，ip=12.183 kA |
| Bus2 slg | 3.6715 | Ia=3.6715，Ib=Ic=0 |
| Bus2 ll | 4.8880 | Ia=0，Ib=Ic=4.888 kA |
| Bus2 llg | 5.0929 | Ib=5.0929，Ic=5.0544，Ia=0 |
| Bus3 3ph | 16.6438 | κ=1.804，ip=42.457 kA |
| Bus3 slg | 14.4808 | Ia=14.4808，Ib=Ic=0 |

## 5. 校验项与容差

| check | 判据 |
|---|---|
| `fault_boundary_symmetry` | SLG: `|Ib|,|Ic| < 1e-3·max`；LL: `|Ia|<1e-3·max` 且 `||Ib|−|Ic||<1e-3·max`；LLG(Zf=0): `|Ia|<1e-3·max`；3ph: `|Ib|,|Ic| > 0.999·max` |
| `peak_factor_bounds` | 3ph 故障 `1.0 ≤ κ ≤ 2.0` 且 `ip > ikss` |
| `positive_fault_current` | 所有故障 `ikss > 0` |
