#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""暂态稳定分析（经典二阶模型 + RK4）。

两种模型:
  - smib:      单机无穷大系统（解析 Pe = E'V/X sinδ），用于等面积定则校验；
  - classical: 多机经典模型（E' 恒定、X'd 后电势、恒定阻抗负荷、Kron 降阶到内电势节点）。

Python 3.8+，仅使用标准库。
命令行:
    python transient_stability.py --case templates/case_smib.json --out result.json
    python transient_stability.py --case templates/case_9bus_classical.json --out result.json --cct
    python transient_stability.py --selftest

退出码: 0 计算完成且数值校验通过 / 1 校验失败 / 2 输入错误
（注：系统失稳属于有效计算结果，判据见结果中的 stable 字段，不影响退出码 0）
"""
import argparse
import cmath
import json
import math
import sys
from pathlib import Path

TYPE_ALIASES = {"slack": "slack", "ref": "slack", "reference": "slack", "swing": "slack",
                "pv": "pv", "pq": "pq"}


class CaseError(ValueError):
    """输入算例不合法。"""


# ---------------------------------------------------------------------------
# 输入规整
# ---------------------------------------------------------------------------

def normalize_case(case):
    if not isinstance(case, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("meta", "fault", "simulation"):
        if key not in case:
            raise CaseError("缺少必需字段: %s" % key)
    base = float(case["meta"].get("base_mva", 100.0))
    freq = float(case["meta"].get("frequency_hz", 50.0))
    model = str(case["meta"].get("model", "")).lower()
    if model not in ("smib", "classical"):
        raise CaseError("meta.model 必须是 'smib' 或 'classical'")
    case = dict(case)
    case["base_mva"], case["frequency_hz"], case["model"] = base, freq, model
    fault = dict(case["fault"])
    fault.setdefault("zf_pu", 0.001)
    fault.setdefault("t_fault_s", 1.0)
    fault.setdefault("t_clear_s", fault["t_fault_s"] + 0.1)
    fault.setdefault("clear_mode", "restore")
    if fault["t_clear_s"] < fault["t_fault_s"]:
        raise CaseError("fault.t_clear_s 不能早于 fault.t_fault_s")
    case["fault"] = fault
    sim = dict(case["simulation"])
    sim.setdefault("t_end_s", 5.0)
    sim.setdefault("dt_s", 0.005)
    sim.setdefault("traj_stride", 10)
    if sim["dt_s"] <= 0 or sim["t_end_s"] <= fault["t_fault_s"]:
        raise CaseError("simulation 参数不合法（需 dt>0 且 t_end > t_fault）")
    case["simulation"] = sim
    crit = {"max_angle_diff_deg": 180.0}
    crit.update(case.get("criteria", {}))
    case["criteria"] = crit
    if model == "smib":
        sm = dict(case.get("smib") or {})
        for key in ("E_pu", "V_inf_pu", "X_pre_pu", "X_fault_pu", "X_post_pu", "Pm_pu", "H_s"):
            if key not in sm:
                raise CaseError("smib 缺少字段: %s" % key)
        sm.setdefault("D_pu", 0.0)
        case["smib"] = sm
    else:
        for key in ("buses", "branches", "generators"):
            if key not in case or not case[key]:
                raise CaseError("classical 模型缺少字段: %s" % key)
        buses, seen = [], set()
        for b in case["buses"]:
            if "id" not in b or b["id"] in seen:
                raise CaseError("母线 id 缺失或重复: %r" % (b.get("id"),))
            seen.add(b["id"])
            t = TYPE_ALIASES.get(str(b.get("type", "pq")).lower())
            if t is None:
                raise CaseError("未知母线类型: %r" % (b.get("type"),))
            buses.append({"id": b["id"], "type": t, "vm_pu": float(b.get("vm_pu", 1.0)),
                          "va_deg": float(b.get("va_deg", 0.0)),
                          "pd_mw": float(b.get("pd_mw", 0.0)), "qd_mvar": float(b.get("qd_mvar", 0.0)),
                          "gen_mw": float(b.get("gen_mw", 0.0))})
        if sum(1 for b in buses if b["type"] == "slack") != 1:
            raise CaseError("classical 模型必须且只能有一个 slack 母线")
        branches = []
        for br in case["branches"]:
            if br.get("from") not in seen or br.get("to") not in seen:
                raise CaseError("支路引用了不存在的母线")
            branches.append({"from": br["from"], "to": br["to"],
                             "r_pu": float(br.get("r_pu", 0.0)), "x_pu": float(br.get("x_pu", 0.0)),
                             "b_pu": float(br.get("b_pu", 0.0)), "tap": float(br.get("tap", 1.0))})
        gens, gbus = [], set()
        for g in case["generators"]:
            if g.get("bus") not in seen:
                raise CaseError("发电机引用了不存在的母线: %r" % (g.get("bus"),))
            if g["bus"] in gbus:
                raise CaseError("每台发电机须位于不同母线（当前模型不支持同母线多机）: %r" % (g["bus"],))
            gbus.add(g["bus"])
            xdp = float(g.get("xd_prime_pu", 0.0))
            if xdp <= 0:
                raise CaseError("发电机 xd_prime_pu 必须为正")
            gens.append({"id": g.get("id", "G@%s" % g["bus"]), "bus": g["bus"],
                         "H_s": float(g["H_s"]), "D_pu": float(g.get("D_pu", 0.0)),
                         "xd_prime_pu": xdp,
                         "pm_pu": None if g.get("pm_pu") is None else float(g["pm_pu"])})
            if gens[-1]["H_s"] <= 0:
                raise CaseError("发电机 H_s 必须为正")
        if fault.get("bus") not in seen:
            raise CaseError("fault.bus 不在母线列表中")
        if fault["clear_mode"] == "trip_branch":
            tb = fault.get("trip_branch")
            if not (isinstance(tb, list) and len(tb) == 2):
                raise CaseError("clear_mode=trip_branch 时需提供 trip_branch: [from, to]")
            ok = any({br["from"], br["to"]} == {tb[0], tb[1]} for br in branches)
            if not ok:
                raise CaseError("trip_branch 不在 branches 中: %r" % (tb,))
        case["buses"], case["branches"], case["generators"] = buses, branches, gens
    return case


# ---------------------------------------------------------------------------
# 线性代数（复数）
# ---------------------------------------------------------------------------

def mat_inv(mat):
    n = len(mat)
    a = [row[:] + [1.0 + 0j if i == j else 0j for j in range(n)] for i, row in enumerate(mat)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-14:
            raise CaseError("网络导纳矩阵奇异，无法进行 Kron 降阶")
        if piv != col:
            a[col], a[piv] = a[piv], a[col]
        pv = a[col][col]
        a[col] = [v / pv for v in a[col]]
        for r in range(n):
            if r == col:
                continue
            fac = a[r][col]
            if fac != 0j:
                a[r] = [vr - fac * vc for vr, vc in zip(a[r], a[col])]
    return [row[n:] for row in a]


def mat_mul(a, b):
    return [[sum(a[i][k] * b[k][j] for k in range(len(b))) for j in range(len(b[0]))]
            for i in range(len(a))]


# ---------------------------------------------------------------------------
# 潮流（与 power-flow-analysis 相同的极坐标 NR 约定）
# ---------------------------------------------------------------------------

def build_ybus_buses(buses, branches, skip_branch=None):
    n = len(buses)
    idx = {b["id"]: i for i, b in enumerate(buses)}
    y = [[0j] * n for _ in range(n)]
    for br in branches:
        if skip_branch and {br["from"], br["to"]} == {skip_branch[0], skip_branch[1]}:
            continue
        f, t = idx[br["from"]], idx[br["to"]]
        ys = 1.0 / complex(br["r_pu"], br["x_pu"])
        tap = br["tap"]
        bc = 1j * br["b_pu"] / 2.0
        y[f][f] += ys / (tap * tap) + bc
        y[t][t] += ys + bc
        y[f][t] += -ys / tap
        y[t][f] += -ys / tap
    return y, idx


def _gauss(a, b):
    n = len(b)
    m = [a[i][:] + [b[i]] for i in range(n)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-14:
            raise CaseError("潮流雅可比矩阵奇异")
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


def solve_pf(buses, branches, base, tol=1e-10, max_iter=40):
    n = len(buses)
    y, idx = build_ybus_buses(buses, branches)
    g_mat = [[y[i][j].real for j in range(n)] for i in range(n)]
    b_mat = [[y[i][j].imag for j in range(n)] for i in range(n)]
    vm = [b["vm_pu"] for b in buses]
    va = [math.radians(b["va_deg"]) for b in buses]
    types = [b["type"] for b in buses]
    ns = [i for i in range(n) if types[i] != "slack"]
    pq = [i for i in range(n) if types[i] == "pq"]
    p_spec = [(b["gen_mw"] - b["pd_mw"]) / base for b in buses]
    q_spec = [(-b["qd_mvar"]) / base for b in buses]
    p_calc, q_calc = [0.0] * n, [0.0] * n
    for it in range(1, max_iter + 1):
        vc = [vm[i] * complex(math.cos(va[i]), math.sin(va[i])) for i in range(n)]
        for i in range(n):
            cur = sum(complex(g_mat[i][k], b_mat[i][k]) * vc[k] for k in range(n))
            s = vc[i] * cur.conjugate()
            p_calc[i], q_calc[i] = s.real, s.imag
        dp = [p_spec[i] - p_calc[i] for i in ns]
        dq = [q_spec[i] - q_calc[i] for i in pq]
        mis = max([abs(v) for v in dp + dq] or [0.0])
        if mis < tol:
            return True, it, mis, vm, va, p_calc, q_calc, idx
        n1, n2 = len(ns), len(pq)
        jac = [[0.0] * (n1 + n2) for _ in range(n1 + n2)]
        for r, i in enumerate(ns):
            for c, k in enumerate(ns):
                if i == k:
                    jac[r][c] = -q_calc[i] - b_mat[i][i] * vm[i] ** 2
                else:
                    th = va[i] - va[k]
                    jac[r][c] = vm[i] * vm[k] * (g_mat[i][k] * math.sin(th) - b_mat[i][k] * math.cos(th))
            for c, k in enumerate(pq):
                if i == k:
                    jac[r][n1 + c] = p_calc[i] / vm[i] + g_mat[i][i] * vm[i]
                else:
                    th = va[i] - va[k]
                    jac[r][n1 + c] = vm[i] * (g_mat[i][k] * math.cos(th) + b_mat[i][k] * math.sin(th))
        for r, i in enumerate(pq):
            for c, k in enumerate(ns):
                if i == k:
                    jac[n1 + r][c] = p_calc[i] - g_mat[i][i] * vm[i] ** 2
                else:
                    th = va[i] - va[k]
                    jac[n1 + r][c] = -vm[i] * vm[k] * (g_mat[i][k] * math.cos(th) + b_mat[i][k] * math.sin(th))
            for c, k in enumerate(pq):
                if i == k:
                    jac[n1 + r][n1 + c] = q_calc[i] / vm[i] - b_mat[i][i] * vm[i]
                else:
                    th = va[i] - va[k]
                    jac[n1 + r][n1 + c] = vm[i] * vm[k] * (g_mat[i][k] * math.sin(th) - b_mat[i][k] * math.cos(th))
        dx = _gauss(jac, dp + dq)
        for k, i in enumerate(ns):
            va[i] += dx[k]
        for k, i in enumerate(pq):
            vm[i] += dx[n1 + k]
    return False, max_iter, mis, vm, va, p_calc, q_calc, idx


# ---------------------------------------------------------------------------
# 经典多机模型
# ---------------------------------------------------------------------------

def _net_ybus_with_loads(buses, branches, base, v_pre, skip_branch=None):
    y, idx = build_ybus_buses(buses, branches, skip_branch=skip_branch)
    n = len(buses)
    for i, b in enumerate(buses):
        s = complex(b["pd_mw"], b["qd_mvar"]) / base
        if abs(s) > 0:
            y[i][i] += s.conjugate() / (abs(v_pre[i]) ** 2)
    return y, idx


def _augment_and_reduce(y_net, gen_bus_idx, xdp, y_fault=None, fault_bus=None):
    n = len(y_net)
    ng = len(gen_bus_idx)
    m = n + ng
    ya = [[y_net[i][j] if (i < n and j < n) else 0j for j in range(m)] for i in range(m)]
    for g in range(ng):
        k = gen_bus_idx[g]
        yg = 1.0 / (1j * xdp[g])
        ya[k][k] += yg
        ya[n + g][n + g] += yg
        ya[k][n + g] -= yg
        ya[n + g][k] -= yg
    if y_fault is not None and fault_bus is not None:
        ya[fault_bus][fault_bus] += y_fault
    gen_nodes = list(range(n, n + ng))
    net_nodes = list(range(n))
    y_gg = [[ya[gen_nodes[i]][gen_nodes[j]] for j in range(ng)] for i in range(ng)]
    y_gn = [[ya[gen_nodes[i]][net_nodes[j]] for j in range(n)] for i in range(ng)]
    y_ng = [[ya[net_nodes[i]][gen_nodes[j]] for j in range(ng)] for i in range(n)]
    y_nn = [[ya[net_nodes[i]][net_nodes[j]] for j in range(n)] for i in range(n)]
    temp = mat_mul(y_gn, mat_inv(y_nn))
    corr = mat_mul(temp, y_ng)
    return [[y_gg[i][j] - corr[i][j] for j in range(ng)] for i in range(ng)]


def _setup_classical(case):
    base, ws = case["base_mva"], 2.0 * math.pi * case["frequency_hz"]
    buses, branches, gens = case["buses"], case["branches"], case["generators"]
    ok, iters, mis, vm, va, p_calc, q_calc, idx = solve_pf(buses, branches, base)
    if not ok:
        raise CaseError("经典模型初始潮流不收敛（迭代 %d 次，最大不平衡 %.3e）" % (iters, mis))
    v_pre = [vm[i] * complex(math.cos(va[i]), math.sin(va[i])) for i in range(len(buses))]
    ng = len(gens)
    gbi = [idx[g["bus"]] for g in gens]
    xdp = [g["xd_prime_pu"] for g in gens]
    H = [g["H_s"] for g in gens]
    D = [g["D_pu"] for g in gens]
    emag, delta0, pm = [], [], []
    for gi, g in enumerate(gens):
        k = gbi[gi]
        b = buses[k]
        s_gen = complex(p_calc[k] + b["pd_mw"] / base, q_calc[k] + b["qd_mvar"] / base)
        cur = (s_gen / v_pre[k]).conjugate()
        e_int = v_pre[k] + 1j * xdp[gi] * cur
        emag.append(abs(e_int))
        delta0.append(cmath.phase(e_int))
        pm.append(s_gen.real if g["pm_pu"] is None else g["pm_pu"])
    y_pre, _ = _net_ybus_with_loads(buses, branches, base, v_pre)
    y_red_pre = _augment_and_reduce(y_pre, gbi, xdp)
    fault = case["fault"]
    fb = idx[fault["bus"]]
    zf = complex(fault["zf_pu"]) if not isinstance(fault["zf_pu"], (list, tuple)) else complex(*fault["zf_pu"])
    if abs(zf) < 1e-9:
        zf = complex(1e-6, 0.0)
    y_fault = 1.0 / zf
    y_red_fault = _augment_and_reduce(y_pre, gbi, xdp, y_fault=y_fault, fault_bus=fb)
    if fault["clear_mode"] == "trip_branch":
        skip = tuple(fault["trip_branch"])
        y_post, _ = _net_ybus_with_loads(buses, branches, base, v_pre, skip_branch=skip)
    else:
        y_post = y_pre
    y_red_post = _augment_and_reduce(y_post, gbi, xdp)
    return {"vm": vm, "va": va, "v_pre": v_pre, "p_calc": p_calc, "q_calc": q_calc,
            "pf_iters": iters, "gbi": gbi, "xdp": xdp, "H": H, "D": D,
            "emag": emag, "delta0": delta0, "pm": pm,
            "y_pre": y_red_pre, "y_fault": y_red_fault, "y_post": y_red_post, "ws": ws}


def _classical_pe(setup, delta):
    ng = len(delta)
    e = [setup["emag"][g] * complex(math.cos(delta[g]), math.sin(delta[g])) for g in range(ng)]
    y = setup["y_cur"]
    pe = []
    for g in range(ng):
        cur = sum(y[g][j] * e[j] for j in range(ng))
        pe.append((e[g] * cur.conjugate()).real)
    return pe


def simulate_classical(case, t_clear_override=None, stop_on_unstable=False, reconfigure=True):
    setup = _setup_classical(case)
    return _integrate_multimachine(setup, case, t_clear_override, stop_on_unstable, reconfigure)


def _rk4_step(deriv, state, h, *args):
    k1 = deriv(state, *args)
    s2 = [state[i] + 0.5 * h * k1[i] for i in range(len(state))]
    k2 = deriv(s2, *args)
    s3 = [state[i] + 0.5 * h * k2[i] for i in range(len(state))]
    k3 = deriv(s3, *args)
    s4 = [state[i] + h * k3[i] for i in range(len(state))]
    k4 = deriv(s4, *args)
    return [state[i] + h / 6.0 * (k1[i] + 2 * k2[i] + 2 * k3[i] + k4[i]) for i in range(len(state))]


def _integrate_multimachine(setup, case, t_clear_override=None, stop_on_unstable=False, reconfigure=True):
    ng = len(setup["H"])
    ws = setup["ws"]
    H, D, pm, emag = setup["H"], setup["D"], setup["pm"], setup["emag"]
    fault, sim, crit = case["fault"], case["simulation"], case["criteria"]
    t_fault = float(fault["t_fault_s"])
    t_clear = float(fault["t_clear_s"] if t_clear_override is None else t_clear_override)
    t_end = float(sim["t_end_s"])
    dt = float(sim["dt_s"])
    threshold_deg = float(crit["max_angle_diff_deg"])
    thresh_rad = math.radians(threshold_deg)
    delta = list(setup["delta0"])
    dw = [0.0] * ng

    def deriv(state, yred):
        d, w = state[:ng], state[ng:]
        e = [emag[g] * complex(math.cos(d[g]), math.sin(d[g])) for g in range(ng)]
        out = [0.0] * (2 * ng)
        for g in range(ng):
            cur = sum(yred[g][j] * e[j] for j in range(ng))
            pe = (e[g] * cur.conjugate()).real
            out[g] = w[g]
            out[ng + g] = (ws / (2.0 * H[g])) * (pm[g] - pe) - (D[g] / (2.0 * H[g])) * w[g]
        return out

    def pe_now(state, yred):
        return _classical_pe({"emag": emag, "y_cur": yred}, state[:ng])

    def max_diff(state):
        d = state[:ng]
        return max((abs(d[i] - d[j]) for i in range(ng) for j in range(i + 1, ng)), default=0.0)

    # 分段: pre -> fault -> post
    segs = []
    if t_fault > 0:
        segs.append((0.0, min(t_fault, t_end), setup["y_pre"], "pre"))
    if t_clear > t_fault:
        segs.append((t_fault, min(t_clear, t_end), setup["y_fault"], "fault"))
    if t_end > t_clear:
        segs.append((max(t_clear, 0.0), t_end, setup["y_post"], "post"))

    state = delta + dw
    delta_max = list(setup["delta0"])
    max_diff_rad = max_diff(state)
    t_max = 0.0
    coi_f_min = coi_f_max = (ws + sum(H[g] * state[ng + g] for g in range(ng)) / sum(H)) / (2 * math.pi)
    unstable_early = False
    traj = []
    stride = max(1, int(sim.get("traj_stride", 10)))
    counter = 0
    if reconfigure:
        traj.append((0.0, [math.degrees(v) for v in state[:ng]], 0.0))
    for (t0, t1, yred, name) in segs:
        t = t0
        cur_y = yred
        while t < t1 - 1e-12:
            h = min(dt, t1 - t)
            state = _rk4_step(deriv, state, h, cur_y)
            t += h
            for g in range(ng):
                if state[g] > delta_max[g]:
                    delta_max[g] = state[g]
            md = max_diff(state)
            if md > max_diff_rad:
                max_diff_rad, t_max = md, t
            if stop_on_unstable and md > thresh_rad * 1.05:
                unstable_early = True
                break
            f_coi = (ws + sum(H[g] * state[ng + g] for g in range(ng)) / sum(H)) / (2 * math.pi)
            coi_f_min, coi_f_max = min(coi_f_min, f_coi), max(coi_f_max, f_coi)
            if reconfigure and counter % stride == 0:
                traj.append((round(t, 6), [math.degrees(v) for v in state[:ng]],
                             round((f_coi - ws / (2 * math.pi)), 4)))
            counter += 1
        if unstable_early:
            break

    stable = max_diff_rad < thresh_rad and not unstable_early
    pe0 = pe_now(list(setup["delta0"]) + [0.0] * ng, setup["y_pre"])
    pe_final = pe_now(state, cur_y if segs else setup["y_pre"])
    gens = []
    for g in range(ng):
        gens.append({"id": case["generators"][g]["id"], "bus": case["generators"][g]["bus"],
                     "H_s": H[g], "xd_prime_pu": setup["xdp"][g],
                     "pm_pu": round(pm[g], 6), "pe0_pu": round(pe0[g], 6),
                     "e_prime_pu": round(emag[g], 6),
                     "delta0_deg": round(math.degrees(setup["delta0"][g]), 4),
                     "delta_final_deg": round(math.degrees(state[g]), 4),
                     "delta_max_deg": round(math.degrees(delta_max[g]), 4),
                     "speed_dev_final_hz": round(state[ng + g] / (2 * math.pi), 5)})
    return {"model": "classical", "converged": True, "pf_iterations": setup["pf_iters"],
            "t_fault_s": t_fault, "t_clear_s": t_clear, "t_end_s": t_end, "dt_s": dt,
            "stable": bool(stable), "max_angle_diff_deg": round(math.degrees(max_diff_rad), 3),
            "t_max_angle_s": round(t_max, 4), "threshold_deg": threshold_deg,
            "coi_freq_min_hz": round(coi_f_min, 4), "coi_freq_max_hz": round(coi_f_max, 4),
            "generators": gens, "pe_final_pu": [round(v, 5) for v in pe_final],
            "trajectory": traj, "unstable_early_exit": unstable_early}


# ---------------------------------------------------------------------------
# SMIB
# ---------------------------------------------------------------------------

def simulate_smib(case, t_clear_override=None, stop_on_unstable=False, reconfigure=True):
    sm = case["smib"]
    E, V = sm["E_pu"], sm["V_inf_pu"]
    x_pre, x_f, x_post = sm["X_pre_pu"], sm["X_fault_pu"], sm["X_post_pu"]
    pm, H, D = sm["Pm_pu"], sm["H_s"], sm["D_pu"]
    ws = 2.0 * math.pi * case["frequency_hz"]
    fault, sim, crit = case["fault"], case["simulation"], case["criteria"]
    t_fault = float(fault["t_fault_s"])
    t_clear = float(fault["t_clear_s"] if t_clear_override is None else t_clear_override)
    t_end = float(sim["t_end_s"])
    dt = float(sim["dt_s"])
    threshold_deg = float(crit["max_angle_diff_deg"])
    ratio = pm * x_pre / (E * V)
    if abs(ratio) >= 1.0:
        raise CaseError("SMIB 初始功率角无解：Pm*X_pre/(E*V)=%.4f >= 1" % ratio)
    delta0 = math.asin(ratio)

    def pe_fn(delta, x):
        if x > 1e6:
            return 0.0
        return E * V / x * math.sin(delta)

    def deriv(state, x):
        d, w = state
        return [w, (ws / (2.0 * H)) * (pm - pe_fn(d, x)) - (D / (2.0 * H)) * w]

    segs = []
    if t_fault > 0:
        segs.append((0.0, min(t_fault, t_end), x_pre, "pre"))
    if t_clear > t_fault:
        segs.append((t_fault, min(t_clear, t_end), x_f, "fault"))
    if t_end > t_clear:
        segs.append((max(t_clear, 0.0), t_end, x_post, "post"))

    state = [delta0, 0.0]
    max_delta, t_max = delta0, 0.0
    unstable_early = False
    traj = []
    stride = max(1, int(sim.get("traj_stride", 10)))
    counter = 0
    samples_fault, samples_post = [], []
    traj.append((0.0, math.degrees(state[0]), 0.0, pe_fn(state[0], segs[0][2]) if segs else pe_fn(state[0], x_pre)))
    for (t0, t1, x, name) in segs:
        t = t0
        while t < t1 - 1e-12:
            h = min(dt, t1 - t)
            state = _rk4_step(deriv, state, h, x)
            t += h
            d = state[0]
            if d > max_delta:
                max_delta, t_max = d, t
            if name == "fault":
                samples_fault.append((d, pe_fn(d, x)))
            elif name == "post":
                samples_post.append((d, pe_fn(d, x)))
            if stop_on_unstable and d > math.radians(threshold_deg) * 1.05:
                unstable_early = True
                break
            if reconfigure and counter % stride == 0:
                traj.append((round(t, 6), round(math.degrees(d), 3), round(state[1], 5),
                             round(pe_fn(d, x), 5)))
            counter += 1
        if unstable_early:
            break

    stable = max_delta < math.radians(threshold_deg) and not unstable_early
    equal_area = None
    if samples_fault and samples_post and stable and D == 0.0 and t_clear < t_end:
        # 加速面积 ∫(Pm - Pe_fault)dδ（δ0→δc）与减速面积 ∫(Pe_post-Pm)dδ（δc→δmax）
        pts_acc = [(delta0, pe_fn(delta0, x_f))] + samples_fault
        acc = sum(0.5 * ((pm - pts_acc[i + 1][1]) + (pm - pts_acc[i][1])) * (pts_acc[i + 1][0] - pts_acc[i][0])
                  for i in range(len(pts_acc) - 1))
        pts_dec = [(samples_fault[-1][0], pe_fn(samples_fault[-1][0], x_post))] + samples_post
        # 仅积分到最大功角处（dδ=0 之前的上升段）
        dec, d_prev = 0.0, pts_dec[0][0]
        for (d, pe) in pts_dec[1:]:
            if d < d_prev:
                break
            dec += 0.5 * ((pe_fn(d_prev, x_post) - pm) + (pe - pm)) * (d - d_prev)
            d_prev = d
        if acc > 1e-12:
            equal_area = {"accelerating_area_pu_rad": round(acc, 6),
                          "decelerating_area_pu_rad": round(dec, 6),
                          "relative_residual": round(abs(acc - dec) / abs(acc), 4)}
    return {"model": "smib", "converged": True,
            "t_fault_s": t_fault, "t_clear_s": t_clear, "t_end_s": t_end, "dt_s": dt,
            "stable": bool(stable), "delta0_deg": round(math.degrees(delta0), 4),
            "delta_clear_deg": round(math.degrees(samples_fault[-1][0]), 4) if samples_fault else round(math.degrees(delta0), 4),
            "max_angle_deg": round(math.degrees(max_delta), 3), "t_max_angle_s": round(t_max, 4),
            "threshold_deg": threshold_deg, "equal_area": equal_area,
            "trajectory": traj, "unstable_early_exit": unstable_early}


# ---------------------------------------------------------------------------
# 临界切除时间 + 校验
# ---------------------------------------------------------------------------

def _run(case, t_clear=None, stop_on_unstable=False, reconfigure=True):
    if case["model"] == "smib":
        return simulate_smib(case, t_clear, stop_on_unstable, reconfigure)
    return simulate_classical(case, t_clear, stop_on_unstable, reconfigure)


def find_cct(case, tol_s=2e-4, max_bisect=16):
    t_fault = float(case["fault"]["t_fault_s"])
    t_end = float(case["simulation"]["t_end_s"])
    lo, hi = t_fault, t_end
    if not _run(case, lo, stop_on_unstable=True, reconfigure=False)["stable"]:
        return {"cct_s": None, "bracket_s": [lo, lo], "note": "即使瞬时切除也不稳定（post-fault 网络无稳定平衡点）"}
    if _run(case, hi, stop_on_unstable=True, reconfigure=False)["stable"]:
        return {"cct_s": hi, "bracket_s": [lo, hi], "note": "仿真时长内始终稳定，CCT >= t_end（可增大 t_end 再算）"}
    for _ in range(max_bisect):
        mid = 0.5 * (lo + hi)
        if _run(case, mid, stop_on_unstable=True, reconfigure=False)["stable"]:
            lo = mid
        else:
            hi = mid
        if hi - lo < tol_s:
            break
    return {"cct_s": round(lo, 4), "bracket_s": [round(lo, 4), round(hi, 4)],
            "note": "bisection on t_clear"}


def build_checks(case, result, cct=None):
    checks = []
    if case["model"] == "classical":
        pe0 = [g["pe0_pu"] for g in result["generators"]]
        pm = [g["pm_pu"] for g in result["generators"]]
        err = max(abs(a - b) for a, b in zip(pe0, pm))
        checks.append({"name": "prefault_equilibrium",
                       "passed": err < 1e-5, "value": round(err, 9),
                       "criterion": "max|Pe0 - Pm| < 1e-5 pu"})
    else:
        if result.get("equal_area"):
            res = abs(result["equal_area"]["relative_residual"])
            checks.append({"name": "equal_area_energy_balance", "passed": res < 0.05,
                           "value": res, "criterion": "|A_acc - A_dec| / A_acc < 0.05（D=0 稳定算例）"})
        else:
            checks.append({"name": "equal_area_energy_balance", "passed": True, "value": None,
                           "criterion": "不适用（非稳定或 D!=0 或非完整摆开）"})
    if cct is not None and cct.get("cct_s") is not None:
        cct_s = cct["cct_s"]
        t_fault = float(case["fault"]["t_fault_s"])
        t_end = float(case["simulation"]["t_end_s"])
        if t_fault + 0.01 < cct_s < t_end - 0.01:
            s_lo = _run(case, cct_s - 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
            s_hi = _run(case, cct_s + 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
            checks.append({"name": "cct_bisection_bracket", "passed": bool(s_lo and not s_hi),
                           "value": {"stable_below": s_lo, "stable_above": s_hi},
                           "criterion": "t_cct-0.01s 稳定且 t_cct+0.01s 失稳"})
    checks.append({"name": "simulation_completed", "passed": (result["t_end_s"] - result["t_clear_s"]) >= 0,
                   "value": result["t_end_s"], "criterion": "t_end >= t_clear"})
    return checks


def run_case(case, want_cct=False, want_traj=False):
    result = _run(case, None, stop_on_unstable=False, reconfigure=True)
    cct = find_cct(case) if want_cct else None
    checks = build_checks(case, result, cct)
    if not want_traj:
        result = dict(result)
        result.pop("trajectory", None)
    out = {"case": case["meta"].get("name", ""), "model": case["model"],
           "result": result, "critical_clearing_time": cct,
           "checks": checks, "passed": all(c["passed"] for c in checks)}
    return out


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _smib_case(t_clear=0.2):
    return {
        "meta": {"name": "SMIB selftest", "base_mva": 100.0, "frequency_hz": 50.0, "model": "smib"},
        "smib": {"E_pu": 1.2, "V_inf_pu": 1.0, "X_pre_pu": 0.6, "X_fault_pu": 1000000.0,
                 "X_post_pu": 0.9, "Pm_pu": 0.9, "H_s": 5.0, "D_pu": 0.0},
        "fault": {"t_fault_s": 1.0, "t_clear_s": 1.0 + t_clear, "zf_pu": 0.0},
        "simulation": {"t_end_s": 6.0, "dt_s": 0.002, "traj_stride": 25},
        "criteria": {"max_angle_diff_deg": 180.0},
    }


def run_selftest():
    out = []
    # 1) SMIB 等面积能量校验（D=0，稳定且摆开）
    case = normalize_case(_smib_case(0.18))
    r = _run(case)
    eq = r.get("equal_area") or {}
    res = eq.get("relative_residual")
    out.append({"name": "smib_equal_area_energy", "passed": bool(r["stable"] and res is not None and res < 0.05),
                "detail": "stable=%s, max_angle=%.2f deg, residual=%s" % (r["stable"], r["max_angle_deg"], res)})
    # 2) 故障时间越长越不稳定：1.05s 切除稳定，1.45s 切除失稳
    r_short = _run(case, 1.05)
    r_long = _run(case, 1.45)
    out.append({"name": "smib_monotonic_clearing_time", "passed": bool(r_short["stable"] and not r_long["stable"]),
                "detail": "tcl=0.05 stable=%s (max %.1f deg); tcl=0.45 stable=%s (max %.1f deg)" % (
                    r_short["stable"], r_short["max_angle_deg"], r_long["stable"], r_long["max_angle_deg"])})
    # 3) CCT 夹逼
    cct = find_cct(case)
    ok_cct = cct["cct_s"] is not None
    if ok_cct:
        s_lo = _run(case, cct["cct_s"] - 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
        s_hi = _run(case, cct["cct_s"] + 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
        ok_cct = bool(s_lo and not s_hi)
        out.append({"name": "smib_cct_bracket", "passed": ok_cct,
                    "detail": "CCT=%.3f s, stable below=%s, stable above=%s" % (cct["cct_s"], s_lo, s_hi)})
    else:
        out.append({"name": "smib_cct_bracket", "passed": False, "detail": "CCT not found"})

    # 4) 多机 9 母线模板：预平衡校验 + CCT 夹逼
    tpl = Path(__file__).resolve().parent.parent / "templates" / "case_9bus_classical.json"
    if tpl.exists():
        c9 = normalize_case(json.loads(tpl.read_text(encoding="utf-8")))
        r9 = _run(c9)
        pe0 = [g["pe0_pu"] for g in r9["generators"]]
        pm = [g["pm_pu"] for g in r9["generators"]]
        err = max(abs(a - b) for a, b in zip(pe0, pm))
        cct9 = find_cct(c9)
        okb = cct9["cct_s"] is not None
        if okb and cct9["bracket_s"][0] + 0.02 < cct9["bracket_s"][1]:
            pass
        if okb:
            s_lo = _run(c9, cct9["cct_s"] - 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
            s_hi = _run(c9, cct9["cct_s"] + 0.01, stop_on_unstable=True, reconfigure=False)["stable"]
            okb = bool(s_lo and not s_hi)
            detail = "9-bus CCT=%.3f s, below=%s, above=%s, max_diff=%.1f deg" % (
                cct9["cct_s"], s_lo, s_hi, r9["max_angle_diff_deg"])
        else:
            detail = "9-bus CCT not found"
        out.append({"name": "classical_9bus_equilibrium", "passed": err < 1e-5,
                    "detail": "max|Pe0-Pm|=%.2e pu, stable=%s, max_angle_diff=%.2f deg" % (err, r9["stable"], r9["max_angle_diff_deg"])})
        out.append({"name": "classical_9bus_cct_bracket", "passed": okb, "detail": detail})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="暂态稳定分析（经典模型 + RK4）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果输出 JSON 路径")
    ap.add_argument("--cct", action="store_true", help="用二分法求临界切除时间")
    ap.add_argument("--traj-csv", help="把摇摆曲线写成 CSV")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        res = run_selftest()
    else:
        if not args.case:
            ap.error("需要 --case 或 --selftest")
        try:
            raw = json.loads(Path(args.case).read_text(encoding="utf-8"))
            case = normalize_case(raw)
            out = run_case(case, want_cct=args.cct, want_traj=bool(args.traj_csv))
        except (OSError, ValueError) as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
        if args.traj_csv:
            traj = out["result"].get("trajectory", [])
            lines = []
            if case["model"] == "smib":
                lines.append("time_s,delta_deg,speed_dev_rad_s,pe_pu")
                lines += ["%s,%s,%s,%s" % row for row in traj]
            else:
                ids = [g["id"] for g in case["generators"]]
                lines.append("time_s," + ",".join("delta_%s_deg" % i for i in ids) + ",coi_freq_dev_hz")
                lines += ["%s,%s,%s" % (row[0], ",".join(str(v) for v in row[1]), row[2]) for row in traj]
            Path(args.traj_csv).write_text("\n".join(lines) + "\n", encoding="utf-8")
            out["result"] = dict(out["result"])
            out["result"].pop("trajectory", None)
        res = out
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out and not args.selftest:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written: %s | passed=%s | stable=%s" % (
            args.out, res.get("passed"), res.get("result", {}).get("stable")))
    else:
        print(text)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
