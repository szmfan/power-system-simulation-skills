#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""电力系统潮流计算（Newton-Raphson 极坐标法）。

Python 3.8+，仅使用标准库。
命令行:
    python power_flow.py --case templates/case_9bus.json --out result.json
    python power_flow.py --selftest

退出码: 0 通过 / 1 未收敛或验证判据未通过 / 2 输入数据错误
"""
import argparse
import json
import math
import sys
from pathlib import Path

TYPE_ALIASES = {
    "slack": "slack", "ref": "slack", "reference": "slack", "swing": "slack", "3": "slack",
    "pv": "pv", "2": "pv",
    "pq": "pq", "1": "pq",
}

DEFAULT_SETTINGS = {
    "tol": 1e-8,
    "max_iter": 30,
    "vmin_pu": 0.95,
    "vmax_pu": 1.05,
    "enforce_q_limits": True,
}


class CaseError(ValueError):
    """输入算例不合法。"""


def _norm_type(value):
    key = str(value).strip().lower()
    if key not in TYPE_ALIASES:
        raise CaseError("未知母线类型: %r（允许 slack/pv/pq）" % (value,))
    return TYPE_ALIASES[key]


def normalize_case(case):
    """校验并补齐默认值，返回内部表示。"""
    if not isinstance(case, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("meta", "buses", "branches"):
        if key not in case:
            raise CaseError("缺少必需字段: %s" % key)
    base = float(case["meta"].get("base_mva", 100.0))
    if base <= 0:
        raise CaseError("meta.base_mva 必须为正数")
    settings = dict(DEFAULT_SETTINGS)
    settings.update(case.get("settings", {}))

    buses, seen = [], set()
    for b in case["buses"]:
        if "id" not in b:
            raise CaseError("母线缺少 id")
        if b["id"] in seen:
            raise CaseError("母线 id 重复: %r" % (b["id"],))
        seen.add(b["id"])
        buses.append({
            "id": b["id"],
            "name": b.get("name", "Bus %s" % b["id"]),
            "type": _norm_type(b.get("type", "pq")),
            "vm_pu": float(b.get("vm_pu", 1.0)),
            "va_deg": float(b.get("va_deg", 0.0)),
            "base_kv": float(b.get("base_kv", 0.0)),
            "pd_mw": float(b.get("pd_mw", 0.0)),
            "qd_mvar": float(b.get("qd_mvar", 0.0)),
            "gen_mw": float(b.get("gen_mw", 0.0)),
            "gen_mvar": float(b.get("gen_mvar", 0.0)),
            "qmax_mvar": float(b.get("qmax_mvar", float("inf"))),
            "qmin_mvar": float(b.get("qmin_mvar", float("-inf"))),
            "vmin_pu": float(b.get("vmin_pu", settings["vmin_pu"])),
            "vmax_pu": float(b.get("vmax_pu", settings["vmax_pu"])),
            "q_limit_hit": False,
        })
    n_slack = sum(1 for b in buses if b["type"] == "slack")
    if n_slack != 1:
        raise CaseError("必须且只能有一个平衡母线(slack)，当前 %d 个" % n_slack)

    branches = []
    for br in case["branches"]:
        for key in ("from", "to"):
            if key not in br:
                raise CaseError("支路缺少 %s: %r" % (key, br))
            if br[key] not in seen:
                raise CaseError("支路引用了不存在的母线: %r" % (br[key],))
        r, x = float(br.get("r_pu", 0.0)), float(br.get("x_pu", 0.0))
        if abs(complex(r, x)) < 1e-12:
            raise CaseError("支路 %s-%s 阻抗为零" % (br["from"], br["to"]))
        tap = float(br.get("tap", 1.0))
        if tap <= 0:
            raise CaseError("支路 %s-%s 变比 tap 必须为正" % (br["from"], br["to"]))
        branches.append({
            "from": br["from"], "to": br["to"], "r_pu": r, "x_pu": x,
            "b_pu": float(br.get("b_pu", 0.0)), "tap": tap,
            "rating_mva": float(br.get("rating_mva") or 0.0),
        })
    if not buses:
        raise CaseError("buses 不能为空")
    return {"meta": case["meta"], "base_mva": base, "settings": settings,
            "buses": buses, "branches": branches}


def build_ybus(case):
    """形成节点导纳矩阵。支路 b_pu 为线路总充电电纳，tap 为 from 侧变比。"""
    buses = case["buses"]
    nb = len(buses)
    idx = {b["id"]: i for i, b in enumerate(buses)}
    y = [[0j] * nb for _ in range(nb)]
    for br in case["branches"]:
        f, t = idx[br["from"]], idx[br["to"]]
        ys = 1.0 / complex(br["r_pu"], br["x_pu"])
        tap = br["tap"]
        bc = 1j * br["b_pu"] / 2.0
        y[f][f] += ys / (tap * tap) + bc
        y[t][t] += ys + bc
        y[f][t] += -ys / tap
        y[t][f] += -ys / tap
    return y, idx


def _gauss_solve(a, b):
    """列主元高斯消去，求解 Ax=b（不修改输入）。"""
    n = len(b)
    m = [row[:] + [b[i]] for i, row in enumerate(a)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(m[r][col]))
        if abs(m[piv][col]) < 1e-14:
            raise ArithmeticError("雅可比矩阵奇异")
        if piv != col:
            m[col], m[piv] = m[piv], m[col]
        pv = m[col][col]
        for r in range(col + 1, n):
            factor = m[r][col] / pv
            if factor == 0.0:
                continue
            row_r, row_c = m[r], m[col]
            for c in range(col, n + 1):
                row_r[c] -= factor * row_c[c]
    x = [0.0] * n
    for r in range(n - 1, -1, -1):
        s = m[r][n] - sum(m[r][c] * x[c] for c in range(r + 1, n))
        x[r] = s / m[r][r]
    return x


def _newton_inner(g_mat, b_mat, vm, va, p_spec, q_spec, types, tol, max_iter):
    """极坐标 NR 内层迭代；types 为 'slack'/'pv'/'pq' 列表。"""
    n = len(vm)
    ns = [i for i in range(n) if types[i] != "slack"]
    pq = [i for i in range(n) if types[i] == "pq"]
    for it in range(1, max_iter + 1):
        vc = [vm[i] * complex(math.cos(va[i]), math.sin(va[i])) for i in range(n)]
        p_calc = [0.0] * n
        q_calc = [0.0] * n
        for i in range(n):
            ii = 0j
            for k in range(n):
                ii += complex(g_mat[i][k], b_mat[i][k]) * vc[k]
            s = vc[i] * ii.conjugate()
            p_calc[i], q_calc[i] = s.real, s.imag
        dp = [p_spec[i] - p_calc[i] for i in ns]
        dq = [q_spec[i] - q_calc[i] for i in pq]
        mis = max([abs(v) for v in dp + dq] or [0.0])
        if mis < tol:
            return True, it, mis, p_calc, q_calc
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
                    jac[n1 + r][n1 + c] = vm[i] * (g_mat[i][k] * math.sin(th) - b_mat[i][k] * math.cos(th))
        dx = _gauss_solve(jac, dp + dq)
        for k, i in enumerate(ns):
            va[i] += dx[k]
        step = 1.0
        # 电压幅值大幅下降时减半步长，避免发散
        new_vm = vm[:]
        for k, i in enumerate(pq):
            new_vm[i] += dx[n1 + k]
        if pq and min(new_vm[i] for i in pq) < 0.2 * min(vm[i] for i in pq):
            step = 0.5
        for k, i in enumerate(pq):
            vm[i] += step * dx[n1 + k]
        if min(vm[i] for i in pq or [0]) <= 0.05:
            return False, it, mis, p_calc, q_calc
    return False, max_iter, mis, p_calc, q_calc


def solve_power_flow(case, tol=None, max_iter=None, enforce_q_limits=None):
    """求解潮流，返回结果字典（不打印）。case 需先 normalize_case。"""
    st = case["settings"]
    tol = st["tol"] if tol is None else tol
    max_iter = int(st["max_iter"] if max_iter is None else max_iter)
    enforce = st["enforce_q_limits"] if enforce_q_limits is None else enforce_q_limits
    base = case["base_mva"]
    buses = [dict(b) for b in case["buses"]]
    n = len(buses)
    y, idx = build_ybus(case)
    g_mat = [[y[i][j].real for j in range(n)] for i in range(n)]
    b_mat = [[y[i][j].imag for j in range(n)] for i in range(n)]

    vm = [b["vm_pu"] for b in buses]
    va = [math.radians(b["va_deg"]) for b in buses]
    types = [b["type"] for b in buses]
    slack = next(i for i in range(n) if types[i] == "slack")
    vset = [b["vm_pu"] for b in buses]

    total_iter = 0
    converged = False
    max_mis = float("inf")
    outer_limit = n + 2 if enforce else 1
    for _outer in range(outer_limit):
        p_spec, q_spec = [0.0] * n, [0.0] * n
        for i, b in enumerate(buses):
            p_spec[i] = (b["gen_mw"] - b["pd_mw"]) / base
            q_spec[i] = (b["gen_mvar"] - b["qd_mvar"]) / base
        ok, iters, max_mis, p_calc, q_calc = _newton_inner(
            g_mat, b_mat, vm, va, p_spec, q_spec, types, tol, max_iter)
        total_iter += iters
        converged = ok
        if not ok or not enforce:
            break
        # 检查 PV 母线无功越限，越限后转为 PQ（单向切换）
        switched = False
        for i, b in enumerate(buses):
            if types[i] != "pv":
                continue
            qg = q_calc[i] * base + b["qd_mvar"]
            limit = None
            if qg > b["qmax_mvar"] + 1e-6:
                limit = b["qmax_mvar"]
            elif qg < b["qmin_mvar"] - 1e-6:
                limit = b["qmin_mvar"]
            if limit is not None:
                types[i] = "pq"
                b["q_limit_hit"] = True
                # 固定无功出力为限值，下一轮按 PQ 母线求解
                b["gen_mvar"] = limit
                switched = True
        if not switched:
            break
        # 转 PQ 后重新求解
        continue

    result = {
        "case": case["meta"].get("name", ""),
        "base_mva": base,
        "converged": converged,
        "iterations": total_iter,
        "max_mismatch_pu": max_mis,
        "buses": [],
        "branches": [],
        "summary": {},
        "checks": [],
        "passed": False,
    }
    if not converged:
        result["checks"].append({"name": "convergence", "passed": False,
                                 "value": max_mis, "criterion": "max_mismatch < %g" % tol})
        result["summary"] = {"converged": False}
        return result

    # 母线结果
    p_inj = [0.0] * n
    q_inj = [0.0] * n
    for i, b in enumerate(buses):
        s = complex(p_calc[i], q_calc[i]) * base
        p_inj[i], q_inj[i] = s.real, s.imag
        result["buses"].append({
            "id": b["id"], "name": b["name"], "type": types[i],
            "vm_pu": round(vm[i], 6), "va_deg": round(math.degrees(va[i]), 4),
            "p_inj_mw": round(p_inj[i], 4), "q_inj_mvar": round(q_inj[i], 4),
            "gen_mw": round(p_inj[i] + b["pd_mw"], 4),
            "gen_mvar": round(q_inj[i] + b["qd_mvar"], 4),
            "vmin_pu": b["vmin_pu"], "vmax_pu": b["vmax_pu"],
            "q_limit_hit": b["q_limit_hit"],
        })

    # 支路潮流
    total_loss_mw = total_loss_mvar = 0.0
    worst_loading = 0.0
    vc = [vm[i] * complex(math.cos(va[i]), math.sin(va[i])) for i in range(n)]
    for br in case["branches"]:
        f, t = idx[br["from"]], idx[br["to"]]
        ys = 1.0 / complex(br["r_pu"], br["x_pu"])
        tap = br["tap"]
        bc = 1j * br["b_pu"] / 2.0
        i_f = (ys / (tap * tap) + bc) * vc[f] - (ys / tap) * vc[t]
        i_t = (ys + bc) * vc[t] - (ys / tap) * vc[f]
        s_f = vc[f] * i_f.conjugate() * base
        s_t = vc[t] * i_t.conjugate() * base
        loss = s_f + s_t
        total_loss_mw += loss.real
        total_loss_mvar += loss.imag
        rating = br["rating_mva"]
        loading = (max(abs(s_f), abs(s_t)) / rating * 100.0) if rating > 0 else None
        if loading is not None:
            worst_loading = max(worst_loading, loading)
        result["branches"].append({
            "from": br["from"], "to": br["to"],
            "p_from_mw": round(s_f.real, 4), "q_from_mvar": round(s_f.imag, 4),
            "p_to_mw": round(s_t.real, 4), "q_to_mvar": round(s_t.imag, 4),
            "loss_mw": round(loss.real, 4), "loss_mvar": round(loss.imag, 4),
            "loading_pct": round(loading, 2) if loading is not None else None,
        })

    total_gen_mw = sum(p_inj[i] + buses[i]["pd_mw"] for i in range(n))
    total_gen_mvar = sum(q_inj[i] + buses[i]["qd_mvar"] for i in range(n))
    total_load_mw = sum(b["pd_mw"] for b in buses)
    total_load_mvar = sum(b["qd_mvar"] for b in buses)
    vmin = min(vm)
    vmax = max(vm)
    violations = []
    for b, r in zip(buses, result["buses"]):
        if r["vm_pu"] < b["vmin_pu"] - 1e-9:
            violations.append("bus %s vm=%.4f < vmin=%.2f" % (b["id"], r["vm_pu"], b["vmin_pu"]))
        if r["vm_pu"] > b["vmax_pu"] + 1e-9:
            violations.append("bus %s vm=%.4f > vmax=%.2f" % (b["id"], r["vm_pu"], b["vmax_pu"]))
    for r in result["branches"]:
        if r["loading_pct"] is not None and r["loading_pct"] > 100.0 + 1e-6:
            violations.append("branch %s-%s loading=%.1f%% > 100%%" % (r["from"], r["to"], r["loading_pct"]))

    result["summary"] = {
        "converged": True,
        "total_gen_mw": round(total_gen_mw, 4),
        "total_gen_mvar": round(total_gen_mvar, 4),
        "total_load_mw": round(total_load_mw, 4),
        "total_load_mvar": round(total_load_mvar, 4),
        "total_loss_mw": round(total_loss_mw, 4),
        "total_loss_mvar": round(total_loss_mvar, 4),
        "max_vm_pu": round(vmax, 6),
        "min_vm_pu": round(vmin, 6),
        "worst_loading_pct": round(worst_loading, 2),
        "violations": violations,
    }
    p_balance = abs(total_gen_mw - total_load_mw - total_loss_mw)
    q_balance = abs(total_gen_mvar - total_load_mvar - total_loss_mvar)
    checks = [
        {"name": "convergence", "passed": bool(converged), "value": max_mis,
         "criterion": "max_mismatch < %g" % tol},
        {"name": "active_power_balance", "passed": p_balance <= 1e-5 * max(1.0, total_load_mw),
         "value": round(p_balance, 6), "criterion": "|Pgen - Pload - Ploss| <= 1e-5*max(1,Pload) MW"},
        {"name": "reactive_power_balance", "passed": q_balance <= 1e-5 * max(1.0, total_load_mvar),
         "value": round(q_balance, 6), "criterion": "|Qgen - Qload - Qloss| <= 1e-5*max(1,Qload) Mvar"},
        {"name": "voltage_limits", "passed": len(violations) == 0, "value": violations,
         "criterion": "全部母线 vmin<=vm<=vmax"},
        {"name": "branch_loading", "passed": all(r["loading_pct"] is None or r["loading_pct"] <= 100.0 + 1e-6
                                                 for r in result["branches"]),
         "value": round(worst_loading, 2), "criterion": "支路负载率 <= 100%（未给 rating_mva 的支路不检查）"},
    ]
    result["checks"] = checks
    result["passed"] = all(c["passed"] for c in checks)
    return result


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _two_bus_case():
    """两母线解析算例：V1=1∠0，x=0.5，负荷 S=0.5+j0.2，解析解 V2=0.83415∠-17.46°。"""
    return {
        "meta": {"name": "two-bus analytic", "base_mva": 100.0},
        "buses": [
            {"id": 1, "name": "Slack", "type": "slack", "vm_pu": 1.0, "va_deg": 0.0},
            {"id": 2, "name": "Load", "type": "pq", "pd_mw": 50.0, "qd_mvar": 20.0},
        ],
        "branches": [{"from": 1, "to": 2, "r_pu": 0.0, "x_pu": 0.5, "b_pu": 0.0}],
        "settings": {"vmin_pu": 0.5, "vmax_pu": 1.5},
    }


def run_selftest():
    cases = []
    # 1) 两母线解析解
    c2 = normalize_case(_two_bus_case())
    r2 = solve_power_flow(c2)
    v2 = r2["buses"][1]["vm_pu"]
    a2 = r2["buses"][1]["va_deg"]
    # 解析解：v^2 = [0.8 + sqrt(0.64 - 0.29)]/2
    v_exact = math.sqrt((0.8 + math.sqrt(0.64 - 0.29)) / 2.0)
    a_exact = -math.degrees(math.asin(0.25 / v_exact))
    cases.append({
        "name": "two_bus_analytic",
        "passed": r2["converged"] and abs(v2 - v_exact) < 1e-5 and abs(a2 - a_exact) < 1e-3,
        "detail": "vm=%.6f (exact %.6f), va=%.4f deg (exact %.4f)" % (v2, v_exact, a2, a_exact),
    })
    # 2) 9 母线模板与基准结果
    tpl = Path(__file__).resolve().parent.parent / "templates" / "case_9bus.json"
    if tpl.exists():
        case9 = normalize_case(json.loads(tpl.read_text(encoding="utf-8")))
        r9 = solve_power_flow(case9)
        ref = {1: 1.040000, 2: 1.025000, 3: 1.025000, 4: 1.025788, 5: 1.012654,
               6: 1.032353, 7: 1.015883, 8: 1.025769, 9: 0.995631}
        ref_ang = {1: 0.0, 2: 9.2800, 3: 4.6648, 4: -2.2168, 5: -3.6874,
                   6: 1.9667, 7: 0.7275, 8: 3.7197, 9: -3.9888}
        err = max(abs(b["vm_pu"] - ref[b["id"]]) for b in r9["buses"])
        err_a = max(abs(b["va_deg"] - ref_ang[b["id"]]) for b in r9["buses"])
        cases.append({
            "name": "case9_matches_matpower_reference",
            "passed": r9["converged"] and r9["passed"] and err < 2e-4 and err_a < 2e-2,
            "detail": "iter=%d, max|dVm|=%.2e pu, max|dAng|=%.3f deg, loss=%.4f MW" % (
                r9["iterations"], err, err_a, r9["summary"].get("total_loss_mw", float("nan"))),
        })
        # 3) 无功限值切换：把 2 号机 qmax 收紧为 5 Mvar，应触发 PV->PQ
        raw = json.loads(tpl.read_text(encoding="utf-8"))
        for b in raw["buses"]:
            if b["id"] == 2:
                b["qmax_mvar"] = 5.0
        rq = solve_power_flow(normalize_case(raw))
        hit = [b for b in rq["buses"] if b["q_limit_hit"]]
        cases.append({
            "name": "pv_to_pq_q_limit",
            "passed": rq["converged"] and len(hit) == 1 and rq["passed"],
            "detail": "q_limit_hit=%s, iter=%d" % ([b["id"] for b in hit], rq["iterations"]),
        })
    ok = all(c["passed"] for c in cases)
    return {"selftest": True, "passed": ok, "cases": cases}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Newton-Raphson 潮流计算（标准库实现）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果输出 JSON 路径（缺省打印到 stdout）")
    ap.add_argument("--tol", type=float, default=None, help="收敛精度（pu）")
    ap.add_argument("--max-iter", type=int, default=None, help="最大迭代次数")
    ap.add_argument("--no-q-limits", action="store_true", help="关闭 PV 母线无功限值切换")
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
        except (OSError, ValueError) as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
        res = solve_power_flow(case, tol=args.tol, max_iter=args.max_iter,
                               enforce_q_limits=(False if args.no_q_limits else None))
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written: %s | passed=%s" % (args.out, res.get("passed")))
    else:
        print(text)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
