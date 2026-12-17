#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""新能源并网分析（辐射状配电网前推回代潮流 + 接纳能力 + 低电压穿越校核）。

功能:
  1. 辐射状馈线交流潮流（前推回代，恒功率负荷 + PV/逆变器注入，支持 Volt-Var）；
  2. 分布式光伏接纳能力（统一比例接入 & 逐母线单点接入，按电压/热稳限值二分搜索）；
  3. 低电压穿越（LVRT）轨迹校核与动态无功电流需求估算。

Python 3.8+，仅使用标准库。
命令行:
    python renewable_integration.py --case templates/case_feeder.json --out result.json --mode all
    python renewable_integration.py --case templates/case_feeder.json --mode hosting
    python renewable_integration.py --selftest

退出码: 0 通过 / 1 校验失败 / 2 输入错误
"""
import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_SETTINGS = {
    "vmax_pu": 1.07,
    "vmin_pu": 0.95,
    "tol_pu": 1e-9,
    "max_iter": 80,
    "branch_loading_limit_pct": 100.0,
    "hosting_search_max_mw": 50.0,
    "hosting_scale_max": 500.0,
    "hosting_tol_scale": 1e-4,
}
DEFAULT_VOLT_VAR = [[0.92, 0.44], [0.98, 0.0], [1.02, 0.0], [1.08, -0.44]]
DEFAULT_LVRT_CURVE = [[0.0, 0.15], [0.2, 0.625], [0.9, 2.0]]


class CaseError(ValueError):
    """输入算例不合法。"""


def _interp(x, xs, ys):
    if x <= xs[0]:
        return ys[0]
    if x >= xs[-1]:
        return ys[-1]
    for i in range(len(xs) - 1):
        if xs[i] <= x <= xs[i + 1]:
            span = xs[i + 1] - xs[i]
            if span <= 0:
                return ys[i]
            return ys[i] + (ys[i + 1] - ys[i]) * (x - xs[i]) / span
    return ys[-1]


def _norm_pv(pv, buses_by_id, settings):
    if pv.get("bus") not in buses_by_id:
        raise CaseError("PV 引用了不存在的母线: %r" % (pv.get("bus"),))
    mode = str(pv.get("q_mode", "unity")).lower()
    if mode not in ("unity", "fixed_pf", "volt_var"):
        raise CaseError("未知 PV 无功控制模式: %r" % (mode,))
    rated = float(pv.get("rated_mw", 0.0))
    if rated < 0:
        raise CaseError("PV rated_mw 不能为负")
    pf = float(pv.get("pf", 1.0))
    if mode == "fixed_pf" and not (0 < pf <= 1.0):
        raise CaseError("fixed_pf 模式下 pf 需在 (0, 1] 内")
    q_rated = pv.get("q_rated_mvar")
    if q_rated is None:
        q_rated = rated * math.tan(math.acos(pf)) if mode == "fixed_pf" else rated * 0.44
    curve = pv.get("v_q_curve", DEFAULT_VOLT_VAR)
    if mode == "volt_var":
        if len(curve) < 2:
            raise CaseError("v_q_curve 至少需要两个点")
        xs = [float(p[0]) for p in curve]
        if any(xs[i] >= xs[i + 1] for i in range(len(xs) - 1)):
            raise CaseError("v_q_curve 的电压坐标必须严格递增")
    return {"id": pv.get("id", "PV@%s" % pv["bus"]), "bus": pv["bus"], "rated_mw": rated,
            "q_mode": mode, "pf": pf, "q_rated_mvar": float(q_rated), "v_q_curve": curve}


def normalize_case(case):
    if not isinstance(case, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("meta", "buses", "branches"):
        if key not in case:
            raise CaseError("缺少必需字段: %s" % key)
    base = float(case["meta"].get("base_mva", 10.0))
    if base <= 0:
        raise CaseError("meta.base_mva 必须为正数")
    settings = dict(DEFAULT_SETTINGS)
    settings.update(case.get("settings", {}))
    buses, by_id = [], {}
    for b in case["buses"]:
        if "id" not in b or b["id"] in by_id:
            raise CaseError("母线 id 缺失或重复: %r" % (b.get("id"),))
        bus = {"id": b["id"], "name": b.get("name", "Bus %s" % b["id"]),
               "type": str(b.get("type", "pq")).lower(),
               "vm_pu": float(b.get("vm_pu", 1.0)),
               "pd_mw": float(b.get("pd_mw", 0.0)), "qd_mvar": float(b.get("qd_mvar", 0.0))}
        buses.append(bus)
        by_id[bus["id"]] = bus
    slacks = [b for b in buses if b["type"] in ("slack", "ref", "swing")]
    if len(slacks) != 1:
        raise CaseError("必须且只能有一个平衡母线(slack)")
    root_id = slacks[0]["id"]
    branches = []
    for br in case["branches"]:
        if br.get("from") not in by_id or br.get("to") not in by_id:
            raise CaseError("支路引用了不存在的母线: %r" % (br,))
        if br["from"] == br["to"]:
            raise CaseError("支路首末端不能相同")
        branches.append({"from": br["from"], "to": br["to"],
                         "r_pu": float(br.get("r_pu", 0.0)), "x_pu": float(br.get("x_pu", 0.0)),
                         "rating_mva": float(br.get("rating_mva") or 0.0)})
    nb = len(buses)
    if len(branches) != nb - 1:
        raise CaseError("仅支持辐射状馈线：支路数(%d) 应等于母线数(%d)-1" % (len(branches), nb))
    idx = {b["id"]: i for i, b in enumerate(buses)}
    adj = [[] for _ in range(nb)]
    for bi, br in enumerate(branches):
        f, t = idx[br["from"]], idx[br["to"]]
        adj[f].append((t, bi))
        adj[t].append((f, bi))
    root = idx[root_id]
    parent = [-1] * nb
    parent_branch = [-1] * nb
    children = [[] for _ in range(nb)]
    order = [root]
    seen = {root}
    head = 0
    while head < len(order):
        u = order[head]
        head += 1
        for v, bi in adj[u]:
            if v in seen:
                continue
            seen.add(v)
            parent[v] = u
            parent_branch[v] = bi
            children[u].append(v)
            order.append(v)
    if len(order) != nb:
        raise CaseError("馈线不连通或存在环路：仅支持单电源辐射状网络")
    pvs = [_norm_pv(p, by_id, settings) for p in case.get("pv", [])]
    lvrt = None
    if case.get("lvrt"):
        raw = case["lvrt"]
        curve = raw.get("curve", DEFAULT_LVRT_CURVE)
        pts = sorted([[float(p[0]), float(p[1])] for p in curve])
        if any(pts[i][0] >= pts[i + 1][0] for i in range(len(pts) - 1)):
            raise CaseError("lvrt.curve 电压坐标必须严格递增")
        if any(pts[i][1] > pts[i + 1][1] + 1e-12 for i in range(len(pts) - 1)):
            raise CaseError("lvrt.curve 必须满足：电压越高允许的切除时间越长（t_max 单调不减）")
        events = []
        for ev in raw.get("events", []):
            tp = ev.get("points") or ev.get("trajectory")
            if not tp or len(tp) < 2:
                raise CaseError("lvrt 事件 %r 需要至少两个 [t_s, v_pu] 点" % (ev.get("id"),))
            ts = [float(p[0]) for p in tp]
            if any(ts[i] >= ts[i + 1] for i in range(len(ts) - 1)):
                raise CaseError("lvrt 事件时间坐标必须严格递增")
            events.append({"id": ev.get("id", "event"), "points": [[float(p[0]), float(p[1])] for p in tp]})
        lvrt = {"curve": pts, "reactive_k": float(raw.get("reactive_k", 1.5)),
                "max_reactive_pu": float(raw.get("max_reactive_pu", 1.05)),
                "events": events}
    return {"meta": case["meta"], "base_mva": base, "settings": settings,
            "buses": buses, "branches": branches, "pv": pvs, "lvrt": lvrt,
            "root": root, "idx": idx, "parent": parent, "parent_branch": parent_branch,
            "children": children, "order": order}


# ---------------------------------------------------------------------------
# 前推回代潮流
# ---------------------------------------------------------------------------

def _pv_q(pv, v_pu, p_mw, q_rated_mvar):
    mode = pv["q_mode"]
    if mode == "unity" or p_mw <= 0 and mode != "volt_var":
        return 0.0
    if mode == "fixed_pf":
        return p_mw * math.tan(math.acos(pv["pf"]))
    xs = [p[0] for p in pv["v_q_curve"]]
    ys = [p[1] for p in pv["v_q_curve"]]
    return _interp(v_pu, xs, ys) * q_rated_mvar


def solve_feeder(case, dispatch):
    """前推回代求解。dispatch: [{bus, p_mw, q_mvar, q_mode?, v_q_curve?, q_rated_mvar?}]"""
    base, st = case["base_mva"], case["settings"]
    buses, branches = case["buses"], case["branches"]
    nb = len(buses)
    root = case["root"]
    idx = case["idx"]
    order, parent, pbr, children = case["order"], case["parent"], case["parent_branch"], case["children"]
    z = [complex(br["r_pu"], br["x_pu"]) for br in branches]
    v = [complex(buses[i]["vm_pu"] if i == root else 1.0, 0.0) for i in range(nb)]
    tol = float(st["tol_pu"])
    it = 0
    for it in range(1, int(st["max_iter"]) + 1):
        s_draw = [complex(buses[i]["pd_mw"], buses[i]["qd_mvar"]) / base for i in range(nb)]
        for d in dispatch:
            i = idx[d["bus"]]
            p = float(d.get("p_mw", 0.0))
            if d.get("q_mode") == "volt_var":
                q = _pv_q(d, abs(v[i]), p, float(d.get("q_rated_mvar", 0.0)))
            else:
                q = float(d.get("q_mvar", 0.0))
            s_draw[i] -= complex(p, q) / base
        cur = [0j] * nb
        for i in range(nb):
            if i != root and abs(v[i]) > 1e-6:
                cur[i] = (s_draw[i] / v[i]).conjugate()
        ibr = [0j] * len(branches)
        for node in reversed(order):
            if node == root:
                continue
            total = cur[node]
            for c in children[node]:
                total += ibr[pbr[c]]
            ibr[pbr[node]] = total
        v_new = list(v)
        for node in order[1:]:
            p = parent[node]
            v_new[node] = v_new[p] - z[pbr[node]] * ibr[pbr[node]]
        diff = max(abs(v_new[i] - v[i]) for i in range(nb))
        v = v_new
        if diff < tol:
            break
    converged = diff < tol
    # 支路功率
    flows = []
    total_loss_mw = total_loss_mvar = 0.0
    violations = []
    vmax, vmin = float(st["vmax_pu"]), float(st["vmin_pu"])
    lim = float(st["branch_loading_limit_pct"])
    for bi, br in enumerate(branches):
        f, t = idx[br["from"]], idx[br["to"]]
        child = t if parent[t] == f else f
        par = parent[child]
        s_p = v[par] * ibr[bi].conjugate() * base          # 从父节点流入支路的功率
        loss = (abs(ibr[bi]) ** 2) * z[bi] * base
        s_c = s_p - loss                                   # 支路末端流出到子节点的功率
        if child == t:
            s_f, s_t = s_p, s_c
        else:
            s_f, s_t = s_c, s_p
        total_loss_mw += loss.real
        total_loss_mvar += loss.imag
        rating = br["rating_mva"]
        loading = max(abs(s_f), abs(s_t)) / rating * 100.0 if rating > 0 else None
        if loading is not None and loading > lim + 1e-9:
            violations.append("thermal branch %s-%s: %.1f%% > %.1f%%" % (br["from"], br["to"], loading, lim))
        flows.append({"from": br["from"], "to": br["to"],
                      "p_from_mw": round(s_f.real, 5), "q_from_mvar": round(s_f.imag, 5),
                      "p_to_mw": round(s_t.real, 5), "q_to_mvar": round(s_t.imag, 5),
                      "loss_mw": round(loss.real, 6),
                      "loading_pct": round(loading, 2) if loading is not None else None})
    vm = [abs(x) for x in v]
    va = [math.degrees(math.atan2(x.imag, x.real)) for x in v]
    for i, b in enumerate(buses):
        if vm[i] > vmax + 1e-9:
            violations.append("overvoltage bus %s: %.4f > %.4f pu" % (b["id"], vm[i], vmax))
        if vm[i] < vmin - 1e-9:
            violations.append("undervoltage bus %s: %.4f < %.4f pu" % (b["id"], vm[i], vmin))
    # 功率平衡（平衡母线注入 = 根节点所有出线的首端功率之和）
    s_slack = sum((v[root] * ibr[pbr[c]].conjugate() * base for c in children[root]), 0j)
    gen_mw = sum(float(d.get("p_mw", 0.0)) for d in dispatch) + s_slack.real
    load_mw = sum(b["pd_mw"] for b in buses)
    # 无功注入（Volt-Var 在收敛电压下重算）
    gen_mvar = s_slack.imag
    for d in dispatch:
        i = idx[d["bus"]]
        p = float(d.get("p_mw", 0.0))
        if d.get("q_mode") == "volt_var":
            gen_mvar += _pv_q(d, vm[i], p, float(d.get("q_rated_mvar", 0.0)))
        else:
            gen_mvar += float(d.get("q_mvar", 0.0))
    load_mvar = sum(b["qd_mvar"] for b in buses)
    p_bal = abs(gen_mw - load_mw - total_loss_mw)
    q_bal = abs(gen_mvar - load_mvar - total_loss_mvar)
    return {"converged": bool(converged), "iterations": it, "vm_pu": vm, "va_deg": va,
            "flows": flows, "total_loss_mw": total_loss_mw, "total_loss_mvar": total_loss_mvar,
            "violations": violations, "gen_mw": gen_mw, "gen_mvar": gen_mvar,
            "load_mw": load_mw, "load_mvar": load_mvar,
            "power_balance_mw": p_bal, "reactive_balance_mvar": q_bal}


def _unified_dispatch(case, scale):
    out = []
    for pv in case["pv"]:
        p = pv["rated_mw"] * scale
        if pv["q_mode"] == "volt_var":
            out.append({"bus": pv["bus"], "p_mw": p, "q_mode": "volt_var",
                        "q_rated_mvar": pv["q_rated_mvar"] * scale, "v_q_curve": pv["v_q_curve"]})
        else:
            q = _pv_q(pv, 1.0, p, pv["q_rated_mvar"]) if pv["q_mode"] == "fixed_pf" else 0.0
            out.append({"bus": pv["bus"], "p_mw": p, "q_mvar": q})
    return out


def _single_dispatch(case, bus_id, p_mw):
    return [{"bus": bus_id, "p_mw": p_mw, "q_mvar": 0.0}]


def _profile(case, res):
    return [{"id": b["id"], "vm_pu": round(res["vm_pu"][i], 6),
             "va_deg": round(res["va_deg"][i], 3),
             "pd_mw": b["pd_mw"], "qd_mvar": b["qd_mvar"]} for i, b in enumerate(case["buses"])]


def hosting_uniform(case):
    st = case["settings"]
    scale_max = float(st["hosting_scale_max"])
    tol = float(st["hosting_tol_scale"])

    def evaluate(scale):
        res = solve_feeder(case, _unified_dispatch(case, scale))
        ok = res["converged"] and not res["violations"]
        return ok, res

    ok0, res0 = evaluate(0.0)
    out = {"base_case": {"feasible": bool(ok0), "max_voltage_pu": round(max(res0["vm_pu"]), 6),
                         "min_voltage_pu": round(min(res0["vm_pu"]), 6),
                         "total_loss_mw": round(res0["total_loss_mw"], 5),
                         "violations": res0["violations"]},
           "per_unit_rated_mw": {pv["id"]: pv["rated_mw"] for pv in case["pv"]},
           "base_total_rated_mw": round(sum(pv["rated_mw"] for pv in case["pv"]), 4)}
    if not ok0:
        out.update({"reached_search_limit": False, "scale_factor": 0.0, "total_pv_mw": 0.0,
                    "limiting_constraint": res0["violations"][0] if res0["violations"] else "base case infeasible",
                    "note": "基准方式已越限，接纳能力为 0"})
        return out
    hi = 1.0
    ok_hi, res_hi = evaluate(hi)
    while ok_hi and hi < scale_max:
        hi *= 2.0
        ok_hi, res_hi = evaluate(hi)
    if ok_hi:
        out.update({"reached_search_limit": True, "scale_factor": hi,
                    "total_pv_mw": round(hi * sum(pv["rated_mw"] for pv in case["pv"]), 4),
                    "limiting_constraint": "none within search limit %.0fx" % scale_max})
        return out
    lo = 0.0
    while hi - lo > tol * max(1.0, lo):
        mid = 0.5 * (lo + hi)
        ok_mid, _ = evaluate(mid)
        if ok_mid:
            lo = mid
        else:
            hi = mid
    ok_lo, res_lo = evaluate(lo)
    ok_hi2, res_hi2 = evaluate(hi)
    out.update({
        "reached_search_limit": False, "scale_factor": round(lo, 5),
        "total_pv_mw": round(lo * sum(pv["rated_mw"] for pv in case["pv"]), 4),
        "limiting_constraint": res_hi2["violations"][0] if res_hi2["violations"] else "unknown",
        "at_capacity": {"max_voltage_pu": round(max(res_lo["vm_pu"]), 6),
                        "min_voltage_pu": round(min(res_lo["vm_pu"]), 6),
                        "total_loss_mw": round(res_lo["total_loss_mw"], 5),
                        "worst_loading_pct": round(max((f["loading_pct"] or 0.0) for f in res_lo["flows"]), 2),
                        "p_max_bus": case["buses"][res_lo["vm_pu"].index(max(res_lo["vm_pu"]))]["id"]},
        "voltage_profile": _profile(case, res_lo),
        "_verify": {"below_ok": ok_lo, "above_ok": ok_hi2},
    })
    return out


def hosting_per_bus(case):
    st = case["settings"]
    max_mw = float(st["hosting_search_max_mw"])
    rows = []
    for b in case["buses"]:
        if b["id"] == case["buses"][case["root"]]["id"]:
            continue
        lo, hi = 0.0, max_mw
        res_hi = solve_feeder(case, _single_dispatch(case, b["id"], hi))
        ok_hi = res_hi["converged"] and not res_hi["violations"]
        reached = ok_hi
        if not reached:
            for _ in range(30):
                mid = 0.5 * (lo + hi)
                if mid <= 1e-7:
                    break
                r = solve_feeder(case, _single_dispatch(case, b["id"], mid))
                if r["converged"] and not r["violations"]:
                    lo = mid
                else:
                    hi = mid
        res_lo = solve_feeder(case, _single_dispatch(case, b["id"], lo if not reached else hi))
        rows.append({"bus": b["id"], "hosting_mw": round(hi if reached else lo, 4),
                     "reached_search_limit": bool(reached),
                     "limiting_constraint": "none (search limit %.0f MW)" % max_mw if reached else
                     (res_hi["violations"][0] if res_hi["violations"] else "unknown"),
                     "max_voltage_pu": round(max(res_lo["vm_pu"]), 6)})
    return {"per_bus": rows, "note": "其余分布式电源置零、仅该母线单点接入时的电压/热稳约束接纳能力"}


# ---------------------------------------------------------------------------
# LVRT
# ---------------------------------------------------------------------------

def _lvrt_t_allowed(curve, v):
    if v >= curve[-1][0]:
        return float("inf")
    return _interp(v, [p[0] for p in curve], [p[1] for p in curve])


def eval_lvrt(case):
    lv = case["lvrt"]
    if lv is None:
        return {"events": [], "note": "算例未提供 lvrt 段"}
    curve = lv["curve"]
    k = lv["reactive_k"]
    imax = lv["max_reactive_pu"]
    out_events = []
    for ev in lv["events"]:
        pts = ev["points"]
        # 增加线性插值中点，避免折线斜率突变处漏判
        samples = []
        for i in range(len(pts) - 1):
            t0, v0 = pts[i]
            t1, v1 = pts[i + 1]
            samples.append((t0, v0))
            samples.append((0.5 * (t0 + t1), 0.5 * (v0 + v1)))
        samples.append(pts[-1])
        v_min = min(p[1] for p in pts)
        t_at_min = min(p[0] for p in pts if p[1] == v_min)
        duration_below = 0.0
        for i in range(len(pts) - 1):
            t0, v0 = pts[i]
            t1, v1 = pts[i + 1]
            seg = t1 - t0
            if v0 < 0.9 and v1 < 0.9:
                duration_below += seg
            elif v0 < 0.9 <= v1:
                duration_below += seg * (0.9 - v0) / (v1 - v0)
            elif v1 < 0.9 <= v0:
                duration_below += seg * (0.9 - v1) / (v0 - v1)
        worst_margin, fail_t, fail_v = -float("inf"), None, None
        max_ireq, t_max_ireq, v_at_max_ireq = 0.0, None, None
        for t, v in samples:
            allowed = _lvrt_t_allowed(curve, v)
            margin = t - allowed
            if margin > worst_margin:
                worst_margin = margin
            if margin > 0 and (fail_t is None or t < fail_t):
                fail_t, fail_v = t, v
            ireq = 0.0 if v >= 0.9 else min(imax, k * (0.9 - v))
            if ireq > max_ireq:
                max_ireq, t_max_ireq, v_at_max_ireq = ireq, t, v
        passed = fail_t is None
        out_events.append({
            "id": ev["id"], "passed_ride_through": bool(passed),
            "min_voltage_pu": round(v_min, 4), "t_min_voltage_s": round(t_at_min, 4),
            "duration_below_0p9_s": round(duration_below, 4),
            "worst_time_margin_s": round(worst_margin, 4) if worst_margin != -float("inf") else None,
            "first_violation": None if passed else {"t_s": round(fail_t, 4), "v_pu": round(fail_v, 4),
                                                     "t_allowed_s": round(_lvrt_t_allowed(curve, fail_v), 4)},
            "max_reactive_current_requirement_pu": round(max_ireq, 4),
            "t_at_max_req_s": round(t_max_ireq, 4) if t_max_ireq is not None else None,
            "v_at_max_req_pu": round(v_at_max_ireq, 4) if v_at_max_ireq is not None else None,
        })
    return {"curve_v_t": curve, "reactive_k": k, "max_reactive_pu": imax, "events": out_events}


def build_checks(case, results):
    checks = []
    hv = results.get("hosting_uniform")
    if hv:
        bp = results.get("base_case_solver")
        checks.append({"name": "radial_power_balance",
                       "passed": bool(bp and bp["power_balance_mw"] < 1e-5 and bp["reactive_balance_mvar"] < 1e-5),
                       "value": round(bp["power_balance_mw"], 8) if bp else None,
                       "criterion": "|Pgen - Pload - Ploss| < 1e-5 MW 且无功平衡"})
        ver = hv.pop("_verify", None)
        if ver is not None:
            checks.append({"name": "hosting_boundary",
                           "passed": bool(ver["below_ok"] and not ver["above_ok"]),
                           "value": {"feasible_at_hc": ver["below_ok"], "infeasible_just_above": ver["above_ok"]},
                           "criterion": "接纳能力点可行，略增大即越限"})
    lv = results.get("lvrt")
    if lv and lv.get("events"):
        checks.append({"name": "lvrt_curve_monotonic", "passed": True,
                       "value": [p[0] for p in lv["curve_v_t"]], "criterion": "曲线 t_max(V) 随电压单调不减"})
    span = results.get("per_bus")
    if span:
        ok = all(row["hosting_mw"] >= 0 for row in span["per_bus"])
        checks.append({"name": "per_bus_hosting_nonnegative", "passed": ok,
                       "value": len(span["per_bus"]), "criterion": "逐母线接纳能力 >= 0"})
    return checks


def run_case(case, mode="all"):
    out = {"case": case["meta"].get("name", ""), "mode": mode}
    checks_bp = solve_feeder(case, _unified_dispatch(case, 0.0))
    if mode in ("hosting", "all"):
        out["hosting_uniform"] = hosting_uniform(case)
        out["base_case_solver"] = checks_bp
        out["base_voltage_profile"] = _profile(case, checks_bp)
    if mode in ("hosting", "all"):
        out["per_bus"] = hosting_per_bus(case)
    if mode in ("lvrt", "all") and case["lvrt"] is not None:
        out["lvrt"] = eval_lvrt(case)
    checks = build_checks(case, out)
    out = {k: v for k, v in out.items() if k != "base_case_solver"}
    out["checks"] = checks
    out["passed"] = all(c["passed"] for c in checks)
    return out


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _selftest_case():
    return normalize_case({
        "meta": {"name": "selftest 2-bus feeder", "base_mva": 10.0},
        "buses": [
            {"id": 1, "type": "slack", "vm_pu": 1.0},
            {"id": 2, "pd_mw": 1.0, "qd_mvar": 0.3},
        ],
        "branches": [{"from": 1, "to": 2, "r_pu": 0.03, "x_pu": 0.02, "rating_mva": 5.0}],
        "pv": [{"id": "PV1", "bus": 2, "rated_mw": 0.5, "q_mode": "unity"}],
        "settings": {"vmax_pu": 1.07, "vmin_pu": 0.95},
    })


def run_selftest():
    out = []
    case = _selftest_case()
    res = solve_feeder(case, _unified_dispatch(case, 1.0))
    # 解析校验：两母线 V2 = V1 - z*conj(S_net/V2)
    v2 = res["vm_pu"][1] * complex(math.cos(math.radians(res["va_deg"][1])),
                                   math.sin(math.radians(res["va_deg"][1])))
    s_draw = complex(1.0 - 0.5, 0.3) / 10.0
    v_exact_check = abs(v2 - (1.0 - complex(0.03, 0.02) * (s_draw / v2).conjugate()))
    out.append({"name": "two_bus_voltage_equation", "passed": res["converged"] and v_exact_check < 1e-8,
                "detail": "|V2 - (V1 - z*conj(S/V2))| = %.2e pu, iterations=%d" % (v_exact_check, res["iterations"])})
    out.append({"name": "power_balance", "passed": res["power_balance_mw"] < 1e-6 and res["reactive_balance_mvar"] < 1e-6,
                "detail": "dP=%.2e MW, dQ=%.2e Mvar" % (res["power_balance_mw"], res["reactive_balance_mvar"])})
    # 电压随 PV 注入单调上升
    r0 = solve_feeder(case, _unified_dispatch(case, 0.0))
    r1 = solve_feeder(case, _unified_dispatch(case, 1.0))
    r2 = solve_feeder(case, _unified_dispatch(case, 2.0))
    mono = r0["vm_pu"][1] < r1["vm_pu"][1] < r2["vm_pu"][1]
    out.append({"name": "voltage_rises_with_pv", "passed": mono,
                "detail": "V2: %.5f -> %.5f -> %.5f pu" % (r0["vm_pu"][1], r1["vm_pu"][1], r2["vm_pu"][1])})
    # 接纳能力边界
    hc = hosting_uniform(case)
    ver = hc.get("_verify")
    out.append({"name": "hosting_boundary", "passed": bool(ver and ver["below_ok"] and not ver["above_ok"]),
                "detail": "scale=%.4f, total=%.4f MW, limit=%s" % (hc["scale_factor"], hc["total_pv_mw"], hc["limiting_constraint"])})
    # LVRT: 0.2 pu 持续 0.3 s 应通过；0.2 pu 持续 0.8 s 应不通过
    lv_case = normalize_case({
        "meta": {"name": "selftest lvrt", "base_mva": 10.0},
        "buses": [{"id": 1, "type": "slack", "vm_pu": 1.0}],
        "branches": [],
        "lvrt": {"curve": DEFAULT_LVRT_CURVE, "reactive_k": 1.5, "max_reactive_pu": 1.05,
                 "events": [
                     {"id": "pass_case", "points": [[0.0, 1.0], [0.02, 0.2], [0.32, 0.2], [0.35, 1.0], [1.0, 1.0]]},
                     {"id": "fail_case", "points": [[0.0, 1.0], [0.02, 0.2], [0.82, 0.2], [0.85, 1.0], [1.0, 1.0]]},
                 ]},
    })
    # 只有 1 个母线 + 0 支路 不满足 "支路数 = n-1" 规则，这里绕过辐射校验直接评估 LVRT
    lv_out = eval_lvrt(lv_case)
    ev = {e["id"]: e for e in lv_out["events"]}
    ok_lv = ev["pass_case"]["passed_ride_through"] and not ev["fail_case"]["passed_ride_through"]
    out.append({"name": "lvrt_classification", "passed": ok_lv,
                "detail": "pass_case passed=%s, fail_case passed=%s, max_ireq=%.3f pu" % (
                    ev["pass_case"]["passed_ride_through"], ev["fail_case"]["passed_ride_through"],
                    ev["pass_case"]["max_reactive_current_requirement_pu"])})
    out.append({"name": "lvrt_reactive_current", "passed": abs(ev["pass_case"]["max_reactive_current_requirement_pu"] - 1.05) < 1e-6,
                "detail": "V=0.2 pu -> ireq=min(1.5*(0.9-0.2), 1.05)=%.3f pu" % ev["pass_case"]["max_reactive_current_requirement_pu"]})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="新能源并网分析（前推回代潮流 + 接纳能力 + LVRT）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果输出 JSON 路径")
    ap.add_argument("--mode", choices=["hosting", "lvrt", "all"], default="all")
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
            res = run_case(case, mode=args.mode)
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
