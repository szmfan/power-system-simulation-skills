#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulink 导出仿真数据校验：CSV vs 独立 Python 参考解 + 阶跃响应指标 + 验收判据。

用途：“第二实现”交叉验证。Simulink 只能证明模型“跑通了”，不能证明模型“算对了”；
本脚本用纯 Python 对同一传递函数/状态空间模型独立积分（RK4），与 Simulink 导出的 CSV
逐点比对 RMSE / 最大误差 / 相对误差，并计算阶跃响应指标（超调、上升时间、调节时间、稳态误差）。

参考模型（reference.model）:
  - "transfer_function": G(s) = num(s)/den(s)（降幂系数，len(num) <= len(den)，den[0] != 0），
     内部转能控标准型状态空间；
  - "state_space": dx/dt = A x + B u, y = C x + D u（B 为 n×1 列向量）。
激励 input: {"type": "step", "amplitude": 1.0, "t_step": 0.0} 或 {"type": "zero"}。

Python 3.8+，仅标准库。
命令行:
    python model_verification.py --case templates/case_rc_step.json --out result.json
    python model_verification.py --selftest
退出码: 0 通过 / 1 判据未通过 / 2 输入错误
"""
import argparse
import csv
import json
import math
import sys
from pathlib import Path

DEFAULT_THRESHOLDS = {
    "rmse_max": 0.02,
    "max_abs_error_max": 0.05,
    "relative_rmse_max": 0.05,
}
STEP_THRESHOLD_KEYS = ("overshoot_pct_max", "rise_time_s_min", "rise_time_s_max",
                       "settling_time_s_max", "steady_state_rel_error_max")


class CaseError(ValueError):
    """输入算例不合法。"""


def _num_list(obj, what, n_min=0):
    if not isinstance(obj, (list, tuple)) or len(obj) < n_min:
        raise CaseError("%s 至少需要 %d 个数字" % (what, n_min))
    out = []
    for v in obj:
        if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
            raise CaseError("%s 含非数字或非有限值: %r" % (what, v))
        out.append(float(v))
    return out


def _mat(obj, rows, cols, what):
    if not isinstance(obj, (list, tuple)) or len(obj) != rows:
        raise CaseError("%s 需为 %d×%d 矩阵" % (what, rows, cols))
    out = []
    for row in obj:
        if not isinstance(row, (list, tuple)) or len(row) != cols:
            raise CaseError("%s 需为 %d×%d 矩阵" % (what, rows, cols))
        for v in row:
            if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(float(v)):
                raise CaseError("%s 含非数字或非有限值: %r" % (what, v))
        out.append([float(v) for v in row])
    return out


def tf_to_ss(num, den):
    """传递函数（降幂系数）转能控标准型: A(n×n), B(n×1), C(1×n), D(1×1)。"""
    num = [float(v) for v in num]
    den = [float(v) for v in den]
    if len(den) < 2:
        raise CaseError("den 阶次至少为 1（至少 2 个系数）")
    if abs(den[0]) < 1e-15:
        raise CaseError("den[0] 不能为 0")
    if len(num) > len(den):
        raise CaseError("num 阶次不能高于 den（需为真分式或首项同阶）")
    n = len(den) - 1
    a = [c / den[0] for c in den]  # a[0]=1
    b = [0.0] * (n + 1)
    for i, c in enumerate(num):
        b[n - (len(num) - 1 - i)] = c / den[0]
    b0 = b[0]
    A = [[0.0] * n for _ in range(n)]
    A[0] = [-a[k + 1] for k in range(n)]
    for i in range(1, n):
        A[i][i - 1] = 1.0
    B = [[1.0 if i == 0 else 0.0] for i in range(n)]
    C = [[b[k + 1] - b0 * a[k + 1] for k in range(n)]]
    D = [[b0]]
    return A, B, C, D


def _matvec(M, v):
    return [sum(M[i][j] * v[j] for j in range(len(v))) for i in range(len(M))]


def _u_of(t, inp):
    if inp["type"] == "zero":
        return 0.0
    return inp["amplitude"] if t >= inp["t_step"] - 1e-12 else 0.0


def simulate_ref(A, B, C, D, x0, inp, times, h_max):
    """RK4 积分状态空间模型，返回 times 各时刻的输出 y。"""
    n = len(A)
    Bcol = [B[i][0] for i in range(n)]
    Crow = C[0]
    Dscalar = D[0][0]

    def deriv(x, t):
        ax = _matvec(A, x)
        u = _u_of(t, inp)
        return [ax[i] + Bcol[i] * u for i in range(n)]

    def rk4(x, t, h):
        k1 = deriv(x, t)
        x2 = [x[i] + 0.5 * h * k1[i] for i in range(n)]
        k2 = deriv(x2, t + 0.5 * h)
        x3 = [x[i] + 0.5 * h * k2[i] for i in range(n)]
        k3 = deriv(x3, t + 0.5 * h)
        x4 = [x[i] + h * k3[i] for i in range(n)]
        k4 = deriv(x4, t + h)
        return [x[i] + h / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]) for i in range(n)]

    x = list(x0)
    ys = []
    t = times[0]
    ys.append(sum(Crow[i] * x[i] for i in range(n)) + Dscalar * _u_of(t, inp))
    for k in range(1, len(times)):
        target = times[k]
        span = target - t
        if span <= 0:
            ys.append(ys[-1])
            continue
        steps = max(1, int(math.ceil(span / h_max - 1e-12)))
        h = span / steps
        tt = t
        for _ in range(steps):
            x = rk4(x, tt, h)
            tt += h
        ys.append(sum(Crow[i] * x[i] for i in range(n)) + Dscalar * _u_of(target, inp))
        t = target
    return ys


# ---------------------------------------------------------------------------
# 指标
# ---------------------------------------------------------------------------

def fill_metrics(t, y, band_pct=2.0, lo_pct=10.0, hi_pct=90.0):
    """阶跃响应指标（对上升/下降阶跃均适用，归一化 yn=(y-y0)/(y_final-y0)）。"""
    n = len(t)
    if n < 3:
        raise CaseError("采样点不足（至少 3 个）")
    y0 = y[0]
    tail = max(1, n // 20)
    final = sum(y[-tail:]) / tail
    delta = final - y0
    out = {"initial_value": round(y0, 6), "final_value": round(final, 6),
           "peak_value": round(max(y), 6), "overshoot_pct": 0.0,
           "peak_time_s": None, "rise_time_s": None, "settling_time_s": None}
    if abs(delta) < 1e-12:
        return out
    yn = [(v - y0) / delta for v in y]
    peak_v = max(yn)
    peak_i = yn.index(peak_v)
    out["peak_time_s"] = round(t[peak_i] - t[0], 5)
    out["overshoot_pct"] = round(max(0.0, (peak_v - 1.0) * 100.0), 4)

    def cross(level):
        for i in range(1, n):
            a, b = yn[i - 1] - level, yn[i] - level
            if a < 0.0 <= b:
                if abs(b - a) < 1e-15:
                    return t[i]
                return t[i - 1] + (t[i] - t[i - 1]) * (-a) / (b - a)
        return None

    t_lo, t_hi = cross(lo_pct / 100.0), cross(hi_pct / 100.0)
    if t_lo is not None and t_hi is not None:
        out["rise_time_s"] = round(t_hi - t_lo, 5)
    band = band_pct / 100.0
    last_out = -1
    for i, v in enumerate(yn):
        if abs(v - 1.0) > band:
            last_out = i
    if last_out < 0:
        out["settling_time_s"] = 0.0
    elif last_out < n - 1:
        out["settling_time_s"] = round(t[last_out + 1] - t[0], 5)
    else:
        out["settling_time_s"] = None  # 仿真结束仍未进入误差带
    return out


# ---------------------------------------------------------------------------
# 算例处理
# ---------------------------------------------------------------------------

def load_signal(csv_path, time_col, value_col):
    if not Path(csv_path).is_file():
        raise CaseError("找不到信号文件: %s" % csv_path)
    with open(csv_path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        for c in (time_col, value_col):
            if c not in cols:
                raise CaseError("CSV 缺少列 %r（现有列: %s）" % (c, cols))
        t, y = [], []
        for i, row in enumerate(reader, 2):
            try:
                tv, yv = float(row[time_col]), float(row[value_col])
            except (TypeError, ValueError):
                raise CaseError("CSV 第 %d 行不是数值: %r" % (i, row))
            if not (math.isfinite(tv) and math.isfinite(yv)):
                raise CaseError("CSV 第 %d 行含 NaN/Inf" % i)
            t.append(tv)
            y.append(yv)
    if len(t) < 3:
        raise CaseError("CSV 采样点不足（至少 3 行）")
    for i in range(1, len(t)):
        if t[i] <= t[i - 1]:
            raise CaseError("CSV 时间列必须严格递增（第 %d 行）" % (i + 2))
    return t, y


def build_reference(ref):
    model = str(ref.get("model", "")).lower()
    inp = ref.get("input", {"type": "step", "amplitude": 1.0, "t_step": 0.0})
    itype = str(inp.get("type", "step")).lower()
    if itype not in ("step", "zero"):
        raise CaseError("reference.input.type 仅支持 step / zero: %r" % (itype,))
    if itype == "step":
        inp = {"type": "step", "amplitude": float(inp.get("amplitude", 1.0)),
               "t_step": float(inp.get("t_step", 0.0))}
    else:
        inp = {"type": "zero"}
    if model == "transfer_function":
        num = _num_list(ref.get("num"), "reference.num", 1)
        den = _num_list(ref.get("den"), "reference.den", 2)
        A, B, C, D = tf_to_ss(num, den)
        info = {"model": "transfer_function", "num": num, "den": den, "order": len(A)}
        x0 = [0.0] * len(A)
    elif model == "state_space":
        A = ref.get("A")
        if not isinstance(A, (list, tuple)) or not A or not isinstance(A[0], (list, tuple)):
            raise CaseError("reference.A 必须是非空方阵")
        n = len(A)
        A = _mat(A, n, n, "reference.A")
        B = _mat(ref.get("B"), n, 1, "reference.B")
        C = _mat(ref.get("C"), 1, n, "reference.C")
        D = _mat(ref.get("D", [[0.0]]), 1, 1, "reference.D")
        x0 = _num_list(ref.get("x0", [0.0] * n), "reference.x0", n)
        if len(x0) != n:
            raise CaseError("reference.x0 长度需等于状态维数 %d" % n)
        info = {"model": "state_space", "order": n}
    else:
        raise CaseError("reference.model 必须是 transfer_function 或 state_space: %r" % (model,))
    return {"A": A, "B": B, "C": C, "D": D, "x0": x0, "input": inp, "info": info}


def run_case(raw, case_dir=None):
    if not isinstance(raw, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("signal", "reference"):
        if key not in raw:
            raise CaseError("缺少必需字段: %s" % key)
    sig = raw["signal"]
    csv_rel = sig.get("file")
    if not csv_rel:
        raise CaseError("signal.file 必填（CSV 路径，相对算例文件所在目录）")
    case_dir = Path(case_dir) if case_dir else Path(".")
    csv_path = Path(csv_rel) if Path(csv_rel).is_absolute() else (case_dir / csv_rel)
    tcol, vcol = sig.get("time_col", "time"), sig.get("value_col", "y")
    t, y = load_signal(csv_path, tcol, vcol)
    ref = build_reference(raw["reference"])
    n = len(t)
    h_auto = max(1e-5, (t[-1] - t[0]) / (n * 8.0))
    h_max = raw["reference"].get("rk4_max_step_s") or h_auto
    h_max = float(h_max)
    if h_max <= 0:
        raise CaseError("reference.rk4_max_step_s 必须为正")
    y_ref = simulate_ref(ref["A"], ref["B"], ref["C"], ref["D"], ref["x0"], ref["input"], t, h_max)

    err = [a - b for a, b in zip(y, y_ref)]
    nerr = n
    mse = sum(e * e for e in err) / nerr
    rmse = math.sqrt(mse)
    max_abs = max(abs(e) for e in err)
    idx_max = max(range(n), key=lambda i: abs(err[i]))
    span = max(y_ref) - min(y_ref)
    denom = span if span > 1e-9 else max(1e-9, max(abs(v) for v in y_ref))
    rel_rmse = rmse / denom

    evaluation = raw.get("evaluation") or {}
    th = dict(DEFAULT_THRESHOLDS)
    th.update({k: float(v) for k, v in (evaluation.get("thresholds") or {}).items() if k in DEFAULT_THRESHOLDS or k in STEP_THRESHOLD_KEYS})
    sm_cfg = raw.get("step_metrics") or {}
    sm_enabled = bool(sm_cfg.get("enabled", True))
    band_pct = float(sm_cfg.get("band_pct", 2.0))
    meas_m = fill_metrics(t, y, band_pct=band_pct) if sm_enabled else None
    ref_m = fill_metrics(t, y_ref, band_pct=band_pct) if sm_enabled else None

    checks = [
        {"name": "rmse", "passed": rmse <= th["rmse_max"], "value": round(rmse, 6),
         "criterion": "RMSE <= %g" % th["rmse_max"]},
        {"name": "max_abs_error", "passed": max_abs <= th["max_abs_error_max"], "value": round(max_abs, 6),
         "criterion": "max|y - y_ref| <= %g（发生于 t=%.4g s）" % (th["max_abs_error_max"], t[idx_max])},
        {"name": "relative_rmse", "passed": rel_rmse <= th["relative_rmse_max"], "value": round(rel_rmse, 6),
         "criterion": "RMSE / 参考值变化幅度 <= %g" % th["relative_rmse_max"]},
    ]
    if sm_enabled and meas_m is not None:
        if "overshoot_pct_max" in th:
            checks.append({"name": "step_overshoot_pct", "passed": meas_m["overshoot_pct"] <= th["overshoot_pct_max"],
                           "value": meas_m["overshoot_pct"], "criterion": "超调 <= %g%%" % th["overshoot_pct_max"]})
        if "rise_time_s_min" in th or "rise_time_s_max" in th:
            rt = meas_m["rise_time_s"]
            lo = th.get("rise_time_s_min", -float("inf"))
            hi = th.get("rise_time_s_max", float("inf"))
            checks.append({"name": "step_rise_time_s", "passed": rt is not None and lo <= rt <= hi,
                           "value": rt, "criterion": "上升时间(10-90%%) ∈ [%g, %g] s" % (lo, hi)})
        if "settling_time_s_max" in th:
            st = meas_m["settling_time_s"]
            checks.append({"name": "step_settling_time_s", "passed": st is not None and st <= th["settling_time_s_max"],
                           "value": st, "criterion": "调节时间(±%g%%) <= %g s" % (band_pct, th["settling_time_s_max"])})
        if "steady_state_rel_error_max" in th:
            ss_err = abs(meas_m["final_value"] - ref_m["final_value"]) / denom
            checks.append({"name": "steady_state_rel_error", "passed": ss_err <= th["steady_state_rel_error_max"],
                           "value": round(ss_err, 6),
                           "criterion": "|终值(实测) - 终值(参考)| / 变化幅度 <= %g" % th["steady_state_rel_error_max"]})

    return {
        "case": (raw.get("meta") or {}).get("name", ""),
        "signal_file": str(csv_path), "samples": n,
        "time_range_s": [t[0], t[-1]],
        "reference": {**ref["info"], "input": ref["input"], "rk4_max_step_s": h_max},
        "errors": {"rmse": round(rmse, 6), "max_abs_error": round(max_abs, 6),
                   "max_abs_error_at_s": t[idx_max], "relative_rmse": round(rel_rmse, 6),
                   "reference_span": round(span, 6)},
        "step_metrics": ({"measured": meas_m, "reference": ref_m} if sm_enabled else None),
        "thresholds": th,
        "checks": checks,
        "passed": all(c["passed"] for c in checks),
    }


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _analytic_first_order(t):
    return [1.0 - math.exp(-2.0 * ti) for ti in t]


def _analytic_second_order(t, wn=2.0, zeta=0.35):
    wd = wn * math.sqrt(1.0 - zeta * zeta)
    out = []
    for ti in t:
        e = math.exp(-zeta * wn * ti)
        out.append(1.0 - e * (math.cos(wd * ti) + zeta / math.sqrt(1.0 - zeta * zeta) * math.sin(wd * ti)))
    return out


def run_selftest():
    import tempfile
    out = []
    t = [i * 0.01 for i in range(301)]

    # 1) 一阶传递函数 [1]/[0.5 1] 阶跃：数值参考解 vs 解析 y=1-exp(-2t)
    A, B, C, D = tf_to_ss([1.0], [0.5, 1.0])
    y_num = simulate_ref(A, B, C, D, [0.0], {"type": "step", "amplitude": 1.0, "t_step": 0.0}, t, 0.001)
    y_an = _analytic_first_order(t)
    err1 = max(abs(a - b) for a, b in zip(y_num, y_an))
    out.append({"name": "first_order_analytic_consistency", "passed": err1 < 2e-3,
                "detail": "max|RK4 - analytic| = %.2e" % err1})

    # 2) 指标：一阶 上升 10-90% ≈ 1.0986 s，±2% 调节 ≈ 1.956 s，超调 0（取 5 s 时长使终值接近稳态 1）
    t5 = [i * 0.01 for i in range(501)]
    m1 = fill_metrics(t5, _analytic_first_order(t5))
    ok1 = (abs(m1["rise_time_s"] - 1.0986) < 0.01 and abs(m1["settling_time_s"] - 1.9560) < 0.02 and
           m1["overshoot_pct"] < 0.01 and abs(m1["final_value"] - 1.0) < 0.001)
    out.append({"name": "first_order_step_metrics", "passed": bool(ok1),
                "detail": "rise=%s settling=%s overshoot=%s final=%s" % (
                    m1["rise_time_s"], m1["settling_time_s"], m1["overshoot_pct"], m1["final_value"])})

    # 3) 状态空间写法与传递函数等价（A=-2, B=2, C=1, D=0）
    y_ss = simulate_ref([[-2.0]], [[2.0]], [[1.0]], [[0.0]], [0.0], {"type": "step", "amplitude": 1.0, "t_step": 0.0}, t, 0.001)
    err3 = max(abs(a - b) for a, b in zip(y_ss, y_an))
    out.append({"name": "state_space_equals_transfer_function", "passed": err3 < 2e-3,
                "detail": "max diff = %.2e" % err3})

    # 4) 二阶欠阻尼：数值 vs 解析（wn=2, zeta=0.35 → 超调 ≈ 30.9%）
    t2 = [i * 0.01 for i in range(1001)]
    A2, B2, C2, D2 = tf_to_ss([4.0], [1.0, 1.4, 4.0])
    y2_num = simulate_ref(A2, B2, C2, D2, [0.0, 0.0], {"type": "step", "amplitude": 1.0, "t_step": 0.0}, t2, 0.001)
    y2_an = _analytic_second_order(t2)
    err4 = max(abs(a - b) for a, b in zip(y2_num, y2_an))
    m2 = fill_metrics(t2, y2_an)
    theo_os = math.exp(-math.pi * 0.35 / math.sqrt(1 - 0.35 ** 2)) * 100.0
    ok4 = err4 < 3e-3 and abs(m2["overshoot_pct"] - theo_os) < 0.5
    out.append({"name": "second_order_underdamped", "passed": bool(ok4),
                "detail": "max diff=%.2e, overshoot=%.2f%% (theory %.2f%%), rise=%s, settling=%s" % (
                    err4, m2["overshoot_pct"], theo_os, m2["rise_time_s"], m2["settling_time_s"])})

    # 5) 误差注入应被检出（用案例驱动完整 run_case）
    with tempfile.TemporaryDirectory() as td:
        csv_p = Path(td) / "sig.csv"
        with open(csv_p, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["time", "y"])
            for ti, yi in zip(t, y_an):
                w.writerow(["%.4f" % ti, "%.6f" % (yi + 0.05 * ti)])  # 逐渐偏大 0.05t
        raw = {"meta": {"name": "drift detection"},
               "signal": {"file": "sig.csv", "time_col": "time", "value_col": "y"},
               "reference": {"model": "transfer_function", "num": [1.0], "den": [0.5, 1.0],
                             "input": {"type": "step", "amplitude": 1.0, "t_step": 0.0}},
               "evaluation": {"thresholds": {"rmse_max": 0.02, "max_abs_error_max": 0.05, "relative_rmse_max": 0.05}}}
        res_bad = run_case(raw, case_dir=td)
        # 同一数据去偏后应通过
        with open(csv_p, "w", encoding="utf-8", newline="") as f:
            w = csv.writer(f)
            w.writerow(["time", "y"])
            for ti, yi in zip(t, y_an):
                w.writerow(["%.4f" % ti, "%.6f" % yi])
        res_ok = run_case(raw, case_dir=td)
        caught = (not res_bad["passed"]) and res_ok["passed"]
        out.append({"name": "drift_detection_and_clean_pass", "passed": bool(caught),
                    "detail": "bad: rmse=%.4f passed=%s | clean: rmse=%.2e passed=%s" % (
                        res_bad["errors"]["rmse"], res_bad["passed"],
                        res_ok["errors"]["rmse"], res_ok["passed"])})

    # 6) 非法输入：非递增时间应报 CaseError
    with tempfile.TemporaryDirectory() as td:
        p = Path(td) / "bad.csv"
        p.write_text("time,y\n0,0\n0.1,0.2\n0.1,0.3\n", encoding="utf-8")
        try:
            load_signal(p, "time", "y")
            caught6 = False
        except CaseError:
            caught6 = True
        out.append({"name": "non_increasing_time_rejected", "passed": caught6,
                    "detail": "CaseError raised=%s" % caught6})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Simulink 导出数据校验（CSV vs 独立 Python 参考解）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果 JSON 路径")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        res = run_selftest()
    else:
        if not args.case:
            ap.error("需要 --case 或 --selftest")
        try:
            case_path = Path(args.case).resolve()
            raw = json.loads(case_path.read_text(encoding="utf-8"))
            res = run_case(raw, case_dir=case_path.parent)
        except (OSError, ValueError) as exc:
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
