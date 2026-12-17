#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""负荷建模（静态 ZIP/指数模型辨识 + 动态指数恢复负荷 ERL 仿真）。

功能:
  1. 静态负荷模型辨识:
       ZIP: P/P0 = zp*(V/V0)^2 + zi*(V/V0) + zc  (zp+zi+zc=1, 非负最小二乘)
       指数: P = P0*(V/V0)^n                    (对数线性回归)
     同时给出电压灵敏度 dP/dV|_{V0} 与拟合优度 (RMSE, R2)。
  2. 动态指数恢复负荷 (Exponential Recovery Load, Hill & Hiskens):
       T_p * dx_p/dt = P0*[(V/V0)^as - (V/V0)^at] - x_p ,  P = x_p + P0*(V/V0)^at
       T_q * dx_q/dt = Q0*[(V/V0)^bs - (V/V0)^bt] - x_q ,  Q = x_q + Q0*(V/V0)^bt
     模拟电压暂降/恢复过程中的负荷功率动态，给出暂态/稳态指数、时间常数与恢复时间。

Python 3.8+，仅使用标准库。
命令行:
    python load_modeling.py --case templates/case_load.json --out result.json --mode all
    python load_modeling.py --selftest

退出码: 0 通过 / 1 校验失败 / 2 输入错误
"""
import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_SETTINGS = {
    "fit_max_rmse_pu": 0.02,
    "fit_min_r2": 0.98,
    "erl_equilibrium_tol": 1e-8,
    "erl_step_rel_tol": 0.02,
}


class CaseError(ValueError):
    """输入算例不合法。"""


def _gauss(a, b):
    n = len(b)
    m = [a[i][:] + [b[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-14:
            return None
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
        for r in range(col + 1, n):
            fac = m[r][col] / m[col][col]
            if fac != 0.0:
                for c in range(col, n + 1):
                    m[r][c] -= fac * m[col][c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        x[r] = (m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))) / m[r][r]
    return x


def _r2(y, y_hat):
    n = len(y)
    mean = sum(y) / n
    sst = sum((v - mean) ** 2 for v in y)
    sse = sum((v - h) ** 2 for v, h in zip(y, y_hat))
    return (1.0 - sse / sst) if sst > 1e-15 else (1.0 if sse < 1e-15 else 0.0), sse


# ---------------------------------------------------------------------------
# 静态模型
# ---------------------------------------------------------------------------

def _nnls_zip(vr, y):
    """非负最小二乘: y ~ a*vr^2 + b*vr + c，枚举 3 个系数的所有有效子集。"""
    n = len(vr)
    best = None
    basis = [(vr[i] ** 2, vr[i], 1.0) for i in range(n)]
    for mask in range(1, 8):
        cols = [k for k in range(3) if mask & (1 << k)]
        k = len(cols)
        xtx = [[sum(basis[i][cols[a]] * basis[i][cols[b]] for i in range(n)) for b in range(k)] for a in range(k)]
        xty = [sum(basis[i][cols[a]] * y[i] for i in range(n)) for a in range(k)]
        sol = _gauss(xtx, xty)
        if sol is None or any(v < -1e-10 for v in sol):
            continue
        coef = [0.0, 0.0, 0.0]
        for a, c in enumerate(cols):
            coef[c] = max(0.0, sol[a])
        y_hat = [coef[0] * vr[i] ** 2 + coef[1] * vr[i] + coef[2] for i in range(n)]
        sse = sum((y[i] - y_hat[i]) ** 2 for i in range(n))
        if best is None or sse < best[0]:
            best = (sse, coef, y_hat)
    if best is None:
        raise CaseError("ZIP 拟合失败：数据无法得到非负系数")
    return best


def _fit_channel(vr, y, v0, label):
    sse, coef, y_hat = _nnls_zip(vr, y)
    a, b, c = coef
    p0 = a + b + c
    if p0 <= 1e-12:
        raise CaseError("ZIP 拟合失败：%s 在 V0 处拟合值为零" % label)
    zp, zi, zc = a / p0, b / p0, c / p0
    r2, _ = _r2(y, y_hat)
    rmse = math.sqrt(sse / len(y))
    out = {"zip": {"zp": round(zp, 5), "zi": round(zi, 5), "zc": round(zc, 5),
                   "value_at_v0_pu": round(p0, 6),
                   "sensitivity_dp_dv_pu_per_pu": round((2 * a + b) / (p0 * v0), 5),
                   "rmse_pu": round(rmse, 6), "r2": round(r2, 6)},
           "exponential": None}
    if all(v > 1e-12 for v in y):
        xs = [math.log(v) for v in vr]
        try:
            ys = [math.log(v) for v in y]
            mx, my = sum(xs) / len(xs), sum(ys) / len(ys)
            sxx = sum((x - mx) ** 2 for x in xs)
            if sxx > 1e-15:
                slope = sum((x - mx) * (yy - my) for x, yy in zip(xs, ys)) / sxx
                icept = my - slope * mx
                y_hat_e = [math.exp(icept) * vr[i] ** slope for i in range(len(vr))]
                r2e, sse_e = _r2(y, y_hat_e)
                out["exponential"] = {"exponent_n": round(slope, 5),
                                      "value_at_v0_pu": round(math.exp(icept), 6),
                                      "rmse_pu": round(math.sqrt(sse_e / len(y)), 6),
                                      "r2": round(r2e, 6)}
        except (ValueError, OverflowError):
            out["exponential"] = None
    return out


def fit_static(case):
    sf = case["static_fit"]
    v0 = float(sf.get("v0_pu", 1.0))
    meas = sf.get("measurements") or []
    if len(meas) < 3:
        raise CaseError("static_fit.measurements 至少需要 3 个测点")
    vs = [float(m["v_pu"]) for m in meas]
    if any(v <= 0 for v in vs):
        raise CaseError("测点电压 v_pu 必须为正")
    vr = [v / v0 for v in vs]
    out = {"v0_pu": v0, "n_points": len(meas),
           "v_range_pu": [min(vs), max(vs)]}
    for key, label in (("p_pu", "P"), ("q_pu", "Q")):
        if any(key in m for m in meas):
            y = [float(m[key]) for m in meas]
            out[label] = _fit_channel(vr, y, v0, label)
    st = case["settings"]
    if not any("p_pu" in m for m in meas):
        raise CaseError("measurements 至少需要 p_pu")
    checks = []
    for label in ("P", "Q"):
        if label in out:
            z = out[label]["zip"]
            s = z["zp"] + z["zi"] + z["zc"]
            checks.append({"name": "zip_coeff_sum_%s" % label, "passed": abs(s - 1.0) < 1e-4,
                           "value": round(s, 6), "criterion": "zp+zi+zc = 1"})
            checks.append({"name": "fit_rmse_%s" % label,
                           "passed": z["rmse_pu"] <= float(st["fit_max_rmse_pu"]),
                           "value": z["rmse_pu"], "criterion": "RMSE <= %g pu" % float(st["fit_max_rmse_pu"])})
            checks.append({"name": "fit_r2_%s" % label,
                           "passed": z["r2"] >= float(st["fit_min_r2"]),
                           "value": z["r2"], "criterion": "R2 >= %g" % float(st["fit_min_r2"])})
            checks.append({"name": "zip_nonnegative_%s" % label,
                           "passed": z["zp"] >= 0 and z["zi"] >= 0 and z["zc"] >= 0,
                           "value": [z["zp"], z["zi"], z["zc"]], "criterion": "ZIP 系数非负"})
    out["checks"] = checks
    out["passed"] = all(c["passed"] for c in checks)
    return out


# ---------------------------------------------------------------------------
# 动态 ERL
# ---------------------------------------------------------------------------

def _v_at(points, t):
    if t <= points[0][0]:
        return points[0][1]
    if t >= points[-1][0]:
        return points[-1][1]
    for i in range(len(points) - 1):
        t0, v0 = points[i]
        t1, v1 = points[i + 1]
        if t0 <= t <= t1:
            if t1 == t0:
                return v1
            return v0 + (v1 - v0) * (t - t0) / (t1 - t0)
    return points[-1][1]


def _erl_simulate(erl, points, t_end, dt, p0=None, q0=None, alphas=None, stride=10):
    v0 = float(erl.get("v0_pu", 1.0))
    p0 = float(p0 if p0 is not None else erl["p0_pu"])
    q0 = float(q0 if q0 is not None else erl["q0_pu"])
    a_s, a_t, T_p = alphas if alphas else (float(erl["alpha_s"]), float(erl["alpha_t"]), float(erl["T_p_s"]))
    b_s, b_t, T_q = float(erl["beta_s"]), float(erl["beta_t"]), float(erl["T_q_s"])
    if T_p <= 0 or T_q <= 0:
        raise CaseError("T_p_s 和 T_q_s 必须为正")

    def rhs(state, v):
        xp, xq = state
        r = v / v0
        rp = r ** a_s if r > 0 else 0.0
        rt = r ** a_t if r > 0 else 0.0
        rpb = r ** b_s if r > 0 else 0.0
        rtb = r ** b_t if r > 0 else 0.0
        return [(p0 * (rp - rt) - xp) / T_p, (q0 * (rpb - rtb) - xq) / T_q]

    def p_of(state, v):
        r = v / v0
        return state[0] + p0 * (r ** a_t if r > 0 else 0.0)

    def q_of(state, v):
        r = v / v0
        return state[1] + q0 * (r ** b_t if r > 0 else 0.0)

    n_steps = int(round(t_end / dt))
    state = [0.0, 0.0]
    v_init = _v_at(points, 0.0)
    if abs(v_init - v0) > 1e-12:
        r = v_init / v0
        state = [p0 * (r ** a_s - r ** a_t), q0 * (r ** b_s - r ** b_t)]
    traj = [(0.0, v_init, p_of(state, v_init), q_of(state, v_init))]
    t = 0.0
    for k in range(1, n_steps + 1):
        t_new = k * dt
        h = t_new - t
        # RK4，节点电压在步内按下式插值：半步用中点电压
        v_start = _v_at(points, t)
        v_mid = _v_at(points, t + 0.5 * h)
        v_end = _v_at(points, t_new)
        k1 = rhs(state, v_start)
        s2 = [state[i] + 0.5 * h * k1[i] for i in range(2)]
        k2 = rhs(s2, v_mid)
        s3 = [state[i] + 0.5 * h * k2[i] for i in range(2)]
        k3 = rhs(s3, v_mid)
        s4 = [state[i] + h * k3[i] for i in range(2)]
        k4 = rhs(s4, v_end)
        state = [state[i] + h / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]) for i in range(2)]
        t = t_new
        if k % stride == 0 or k == n_steps:
            traj.append((round(t, 6), round(v_end, 5), round(p_of(state, v_end), 6), round(q_of(state, v_end), 6)))
    return traj, state


def simulate_erl(case):
    erl = case["dynamic_erl"]
    for key in ("p0_pu", "q0_pu", "alpha_s", "alpha_t", "T_p_s", "beta_s", "beta_t", "T_q_s"):
        if key not in erl:
            raise CaseError("dynamic_erl 缺少字段: %s" % key)
    points = sorted([[float(p[0]), float(p[1])] for p in erl.get("v_event", [[0.0, 1.0]])])
    if len(points) < 2 or any(points[i][0] >= points[i + 1][0] for i in range(len(points) - 1)):
        raise CaseError("v_event 需为时间严格递增的 [t_s, v_pu] 列表（至少两点）")
    sim = erl.get("simulation", {})
    t_end = float(sim.get("t_end_s", points[-1][0]))
    dt = float(sim.get("dt_s", 0.005))
    stride = max(1, int(sim.get("traj_stride", 20)))
    if dt <= 0 or t_end <= 0:
        raise CaseError("simulation.dt_s 与 t_end_s 必须为正")
    v0 = float(erl.get("v0_pu", 1.0))
    traj, state = _erl_simulate(erl, points, t_end, dt, stride=stride)
    p0, q0 = float(erl["p0_pu"]), float(erl["q0_pu"])
    p_vals = [row[2] for row in traj]
    q_vals = [row[3] for row in traj]
    p_min = min(p_vals)
    t_p_min = traj[p_vals.index(p_min)][0]
    p_max = max(p_vals)
    t_p_max = traj[p_vals.index(p_max)][0]
    # 恢复时间：电压回到 v0 后，|P-P0| 首次 <= 5% * |P_min - P0| 的时刻
    t_back = None
    for i in range(len(points) - 1):
        if abs(points[i][1] - v0) > 1e-9 and abs(points[i + 1][1] - v0) <= 1e-9:
            t_back = points[i + 1][0]
    recovery = None
    if t_back is not None:
        band = 0.05 * abs(p_min - p0)
        for (t, v, pv, qv) in traj:
            if t >= t_back and abs(pv - p0) <= max(band, 1e-6):
                recovery = round(t - t_back, 4)
                break
    v_final = _v_at(points, t_end)
    p_ss_pred = p0 * (v_final / v0) ** (float(erl["alpha_s"]) if abs(v_final - v0) > 1e-9 else 1.0)
    out = {
        "parameters": {"p0_pu": p0, "q0_pu": q0, "alpha_s": erl["alpha_s"], "alpha_t": erl["alpha_t"],
                       "T_p_s": erl["T_p_s"], "beta_s": erl["beta_s"], "beta_t": erl["beta_t"], "T_q_s": erl["T_q_s"]},
        "initial_p_pu": round(p0, 6), "initial_q_pu": round(q0, 6),
        "p_min_pu": round(p_min, 6), "t_p_min_s": round(t_p_min, 4),
        "p_max_pu": round(p_max, 6), "t_p_max_s": round(t_p_max, 4),
        "final_p_pu": round(p_vals[-1], 6), "final_q_pu": round(q_vals[-1], 6),
        "final_voltage_steady_state_p_pred_pu": round(p_ss_pred, 6),
        "recovery_time_after_voltage_return_s": recovery,
        "trajectory_columns": ["t_s", "v_pu", "p_pu", "q_pu"],
        "trajectory": [list(row) for row in traj],
    }
    return out


def _erl_checks(case, erl_out):
    st = case["settings"]
    erl = case["dynamic_erl"]
    p0, q0 = float(erl["p0_pu"]), float(erl["q0_pu"])
    v0 = float(erl.get("v0_pu", 1.0))
    a_s, a_t, T_p = float(erl["alpha_s"]), float(erl["alpha_t"]), float(erl["T_p_s"])
    checks = []
    checks.append({"name": "erl_initial_equilibrium", "passed": abs(erl_out["initial_p_pu"] - p0) < 1e-9,
                   "value": round(erl_out["initial_p_pu"] - p0, 10), "criterion": "P(0) = P0"})
    # 阶跃响应独立自检：V 从 v0 阶跃到 0.8*v0 并保持 8*T_p
    v_step = 0.8 * v0
    pts_step = [[0.0, v0], [0.001, v_step], [8.0 * T_p, v_step]]
    traj_s, _ = _erl_simulate(erl, pts_step, 8.0 * T_p, 0.002, stride=1)
    p_after = traj_s[1][2] if len(traj_s) > 1 else None
    # 更精确地取 t = 0.01 s 处的瞬时值
    traj_s2, _ = _erl_simulate(erl, pts_step, 0.02, 0.001, stride=1)
    p_jump = traj_s2[-1][2]
    p_t_target = p0 * (v_step / v0) ** a_t
    jump_ok = abs(p_jump - p_t_target) <= max(float(st["erl_step_rel_tol"]) * abs(p0 - p_t_target), 1e-5)
    checks.append({"name": "erl_transient_exponent", "passed": bool(jump_ok),
                   "value": round(p_jump, 5), "criterion": "阶跃后瞬时功率 ≈ P0*(V/V0)^alpha_t = %.5f" % p_t_target})
    p_ss_target = p0 * (v_step / v0) ** a_s
    p_end = traj_s[-1][2]
    ss_ok = abs(p_end - p_ss_target) <= max(0.01 * abs(p0 - p_ss_target), 1e-5)
    checks.append({"name": "erl_steady_state_exponent", "passed": bool(ss_ok),
                   "value": round(p_end, 5), "criterion": "稳态功率 ≈ P0*(V/V0)^alpha_s = %.5f" % p_ss_target})
    # t = T_p 时恢复比例 = 1 - e^-1
    traj_t, _ = _erl_simulate(erl, pts_step, T_p + 0.01, 0.002, stride=1)
    idx = min(range(len(traj_t)), key=lambda i: abs(traj_t[i][0] - T_p))
    p_at_tp = traj_t[idx][2]
    frac = (p_at_tp - p_t_target) / (p_ss_target - p_t_target) if abs(p_ss_target - p_t_target) > 1e-12 else 1.0
    frac_ok = abs(frac - (1.0 - math.exp(-1.0))) <= 0.01
    checks.append({"name": "erl_time_constant_63pct", "passed": bool(frac_ok),
                   "value": round(frac, 4), "criterion": "t=T_p 时恢复比例 ≈ 0.632"})
    return checks


def run_case(case, mode="all"):
    out = {"case": case["meta"].get("name", ""), "mode": mode}
    checks = []
    if mode in ("static", "all") and case.get("static_fit"):
        st = fit_static(case)
        out["static_fit"] = st
        checks += st["checks"]
    if mode in ("dynamic", "all") and case.get("dynamic_erl"):
        erl_out = simulate_erl(case)
        out["dynamic_erl"] = erl_out
        checks += _erl_checks(case, erl_out)
    out["checks"] = checks
    out["passed"] = all(c["passed"] for c in checks)
    return out


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _synth_measurements(zp, zi, zc, n_pow, noise=0.0):
    meas = []
    for k in range(-6, 7):
        v = 1.0 + 0.025 * k
        p = zp * v ** 2 + zi * v + zc
        q = v ** n_pow
        if noise:
            p += noise * math.sin(1.7 * k)
            q += noise * math.cos(1.3 * k)
        meas.append({"v_pu": round(v, 4), "p_pu": round(p, 6), "q_pu": round(q, 6)})
    return meas


def _selftest_case():
    return {
        "meta": {"name": "selftest load model", "base_mva": 10.0, "frequency_hz": 50.0},
        "settings": dict(DEFAULT_SETTINGS),
        "static_fit": {"v0_pu": 1.0, "measurements": _synth_measurements(0.4, 0.3, 0.3, 1.8, noise=0.002)},
        "dynamic_erl": {"v0_pu": 1.0, "p0_pu": 1.0, "q0_pu": 0.4,
                        "alpha_s": 1.5, "alpha_t": 0.5, "T_p_s": 60.0,
                        "beta_s": 2.0, "beta_t": 0.8, "T_q_s": 40.0,
                        "v_event": [[0.0, 1.0], [1.0, 1.0], [1.02, 0.8], [2.0, 0.8], [2.02, 1.0], [8.0, 1.0]],
                        "simulation": {"t_end_s": 8.0, "dt_s": 0.005, "traj_stride": 20}},
    }


def run_selftest():
    out = []
    case = _selftest_case()
    st = fit_static(case)
    z = st["P"]["zip"]
    ok_coef = abs(z["zp"] - 0.4) < 0.02 and abs(z["zi"] - 0.3) < 0.02 and abs(z["zc"] - 0.3) < 0.02
    out.append({"name": "zip_parameter_recovery", "passed": ok_coef,
                "detail": "zp=%.4f zi=%.4f zc=%.4f (true 0.4/0.3/0.3), rmse=%.5f" % (z["zp"], z["zi"], z["zc"], z["rmse_pu"])})
    ex = st["Q"]["exponential"]
    out.append({"name": "exponential_parameter_recovery",
                "passed": ex is not None and abs(ex["exponent_n"] - 1.8) < 0.03 and ex["r2"] > 0.999,
                "detail": "n=%.4f (true 1.8), r2=%.5f" % (ex["exponent_n"], ex["r2"]) if ex else "fit failed"})
    # 纯恒阻抗数据应给出 zp=1, zi=zc=0
    c2 = _selftest_case()
    c2["static_fit"]["measurements"] = _synth_measurements(1.0, 0.0, 0.0, 2.0)
    z2 = fit_static(c2)["P"]["zip"]
    out.append({"name": "pure_impedance_recovery", "passed": abs(z2["zp"] - 1.0) < 1e-4,
                "detail": "zp=%.5f zi=%.5f zc=%.5f" % (z2["zp"], z2["zi"], z2["zc"])})
    erl = simulate_erl(case)
    chk = _erl_checks(case, erl)
    for c in chk:
        out.append({"name": c["name"], "passed": c["passed"], "detail": c["criterion"] + " | value=%s" % c["value"]})
    # 电压暂降时应出现功率下降并在恢复后回升
    ok_shape = erl["p_min_pu"] < 0.9 and erl["final_p_pu"] > erl["p_min_pu"]
    out.append({"name": "erl_dip_trajectory_shape", "passed": ok_shape,
                "detail": "Pmin=%.4f at t=%.2fs, Pfinal=%.4f, recovery=%.2fs" % (
                    erl["p_min_pu"], erl["t_p_min_s"], erl["final_p_pu"], erl["recovery_time_after_voltage_return_s"] or -1)})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="负荷建模（ZIP/指数辨识 + ERL 动态仿真）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果输出 JSON 路径")
    ap.add_argument("--mode", choices=["static", "dynamic", "all"], default="all")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        res = run_selftest()
    else:
        if not args.case:
            ap.error("需要 --case 或 --selftest")
        try:
            raw = json.loads(Path(args.case).read_text(encoding="utf-8"))
            if not isinstance(raw, dict):
                raise CaseError("算例顶层必须是 JSON 对象")
            case = dict(raw)
            case["meta"] = raw.get("meta", {})
            settings = dict(DEFAULT_SETTINGS)
            settings.update(raw.get("settings", {}))
            case["settings"] = settings
            res = run_case(case, mode=args.mode)
        except (OSError, ValueError, KeyError) as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written: %s | passed=%s" % (args.out, res.get("passed")))
    else:
        print(text)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
