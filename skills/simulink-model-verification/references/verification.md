# simulink-model-verification 验证说明

## 1. 传递函数 → 能控标准型状态空间

对严格真分式或同阶有理函数（降幂系数，`den[0] ≠ 0`）：

```
G(s) = (b0·sⁿ + b1·sⁿ⁻¹ + … + bn) / (sⁿ + a1·sⁿ⁻¹ + … + an)
```

（先将 `num/den` 同除以 `den[0]`，不足阶次前补零使 `num` 长度 = `len(den)`）

```
A = [ -a1  -a2  …  -an ]      B = [ 1 ]      C = [ b1 - b0·a1,  b2 - b0·a2, …, bn - b0·an ]      D = [ b0 ]
    [  1    0   …   0  ]          [ 0 ]
    [  0    1   …   0  ]          [ ⋮ ]
    [  ⋮    ⋮   ⋱   0  ]          [ 0 ]
    [  0    0   …   0  ]
```

传递函数为严格真分式时 `b0 = 0`：`D = 0`，`C = [b1 … bn]`。例：`1/(0.5s+1)` → `A=[-2], B=[1], C=[2], D=[0]`（与 `A=[-2],B=[2],C=[1]` 等价，仅状态缩放不同，输出一致——自检项 3 验证）。

## 2. 参考解积分

`dx/dt = A x + B u(t)`，`y = C x + D u(t)`；RK4 定步长，子步长 `h ≤ rk4_max_step_s`（缺省 `(t_end−t0)/(8N)`），每个采样间隔内均分 `ceil(span/h)` 步；阶跃输入 `u(t) = amplitude (t ≥ t_step)`，否则 0；`zero` 输入恒 0。`D u(t)` 在采样时刻单独加入。

## 3. 指标定义

- `rmse = sqrt(mean((y − y_ref)²))`；`max_abs_error = max|y − y_ref|`（记录时刻）；
- `relative_rmse = rmse / denom`，`denom = max(y_ref) − min(y_ref)`；若 `denom < 1e-9`（纯零输入）则取 `max(1e-9, max|y_ref|)`；
- 阶跃指标（对实测 `y` 与参考 `y_ref` 各自计算）：
  - `y0 = y[0]`；`final = mean(last max(1, N/20) 个点)`；`delta = final − y0`；`yn = (y − y0)/delta`；
  - `overshoot_pct = max(0, max(yn) − 1) × 100`；`peak_time_s = t[argmax yn] − t0`；
  - `rise_time_s`：`yn` 线性插值穿过 10% 与 90% 的时刻差；
  - `settling_time_s`：最后一个 `|yn − 1| > band` 的采样点之后首个采样时刻 `− t0`（全程在带内为 0；结束仍在带外为 `null`）；
- `steady_state_rel_error = |final_meas − final_ref| / denom`。

## 4. 自检（`python scripts/model_verification.py --selftest`）

| 自检项 | 判据 | 实测 |
|---|---|---|
| `first_order_analytic_consistency` | RK4 参考解 vs `1−e^{−2t}` 最大差 < 2e-3 | 4.90e-14 |
| `first_order_step_metrics` | （0~5 s，dt=0.01）上升 1.0986±0.01 s、±2% 调节 1.956±0.02 s、超调 <0.01%、终值 ≈1 | rise 1.09834、settling 1.96、overshoot 0.0013%、final 0.999942 |
| `state_space_equals_transfer_function` | `A=[-2],B=[2],C=[1]` 与 `[1]/[0.5 1]` 输出一致 | 4.90e-14 |
| `second_order_underdamped` | `4/(s²+1.4s+4)`（ζ=0.35）与解析解最大差 < 3e-3；超调 ≈ 30.92%±0.5 | 1.46e-13；31.00%；rise 0.69407 s、settling 5.51 s |
| `drift_detection_and_clean_pass` | 叠加 `0.05·t` 漂移 → 判失败；干净数据 → 通过 | 漂移 RMSE 0.0867 失败；干净 RMSE 0 通过 |
| `non_increasing_time_rejected` | 重复时间戳 CSV → 输入错误 | 抛出 CaseError |

## 5. 模板结果

### 5.1 `case_rc_step.json`（一阶，`G=1/(0.5s+1)`，0~3 s，dt=0.01，确定性噪声 ±0.0015）

301 点；参考幅值跨度 0.997521。

| 项 | 值 |
|---|---|
| RMSE / max / 相对 RMSE | 0.001058 / 0.0015（t=2.42 s）/ 0.001061 |
| 实测阶跃指标 | 终值 0.997333、峰值 0.998648、超调 0.1318%、上升 1.09495 s、调节 1.89 s |
| 稳态相对误差 | 0.000195 |
| 阈值 | rmse≤0.005、max≤0.01、rel≤0.01、超调≤1%、上升∈[1.05,1.15] s、调节≤2.1 s、稳态≤0.01 |

### 5.2 `case_second_order.json`（二阶，`G=4/(s²+1.4s+4)`，ζ=0.35、ωn=2，0~10 s，dt=0.01，噪声 ±0.002）

1001 点；参考幅值跨度 1.309183。

| 项 | 值 |
|---|---|
| RMSE / max / 相对 RMSE | 0.001415 / 0.002（t=5.72 s）/ 0.001080 |
| 实测阶跃指标 | 终值 0.999451、峰值 1.311082、超调 31.18%（理论 30.92%）、上升 0.69552 s、调节 5.52 s |
| 阈值 | rmse≤0.005、max≤0.01、rel≤0.01、超调≤32.5%、上升∈[0.55,0.85] s、调节≤6.0 s、稳态≤0.01 |

两模板 checks 全部通过（各 7 项：3 项误差 + 4 项阶跃/稳态）。

## 6. 判据说明与边界

| check | 判据 |
|---|---|
| `rmse` / `max_abs_error` / `relative_rmse` | 与 `evaluation.thresholds` 的 `rmse_max`/`max_abs_error_max`/`relative_rmse_max` 比较（缺省 0.02/0.05/0.05） |
| `step_overshoot_pct` | `overshoot_pct ≤ overshoot_pct_max`（仅当阈值给出） |
| `step_rise_time_s` | `rise_time_s ∈ [rise_time_s_min, rise_time_s_max]`（给一个界即可；`null` 判失败） |
| `step_settling_time_s` | `settling_time_s ≤ settling_time_s_max`（`null` 判失败） |
| `steady_state_rel_error` | `|final_meas − final_ref| / denom ≤ steady_state_rel_error_max` |

边界：仅支持线性时不变、单输入单输出、标量输出模型；`input` 仅阶跃/零输入；若 CSV 起点不在阶跃前（`y0` 非初始稳态），超调/上升时间定义会偏移；阶跃时刻落在采样间隔内时建议显式调小 `rk4_max_step_s`。
