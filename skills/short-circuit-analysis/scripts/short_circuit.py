#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""短路电流计算（IEC 60909 等效电压源法简化实现 + 对称分量法）。

支持故障类型: 3ph（三相短路）、slg（单相接地）、ll（两相短路）、llg（两相接地）。
Python 3.8+，仅使用标准库。

命令行:
    python short_circuit.py --case templates/case_3bus_fault.json --out result.json
    python short_circuit.py --selftest

建模约定:
  - 正序网络: 支路 r_pu/x_pu/b_pu/tap + 电源内阻抗（短路容量折算）。
  - 负序网络: 支路同正序；电源 z2 由 x2_over_x1 缩放。
  - 零序网络: 仅计入 zero_seq=true 的支路（r0_pu/x0_pu/b0_pu）；电源 z0 由 x0_over_x1 缩放。
  - 等效电压源 E = c * Un/√3（c 取故障母线 voltage_factor_c），忽略负荷电流、
    感应电动机反馈、阻抗温度修正系数 K 与变压器分接头修正（需在报告中声明）。
"""
import argparse
import cmath
import json
import math
import sys
from pathlib import Path

SQRT3 = math.sqrt(3.0)
A_OP = cmath.exp(1j * 2.0 * math.pi / 3.0)
FAULT_TYPES = ("3ph", "slg", "ll", "llg")


class CaseError(ValueError):
    """输入算例不合法。"""


def _as_complex(value, default=None):
    if value is None:
        return default
    if isinstance(value, dict):
        return complex(float(value.get("r_pu", 0.0)), float(value.get("x_pu", 0.0)))
    if isinstance(value, (list, tuple)) and len(value) == 2:
        return complex(float(value[0]), float(value[1]))
    return complex(float(value), 0.0)


def normalize_case(case):
    if not isinstance(case, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("meta", "buses", "branches", "sources", "faults"):
        if key not in case:
            raise CaseError("缺少必需字段: %s" % key)
    base = float(case["meta"].get("base_mva", 100.0))
    if base <= 0:
        raise CaseError("meta.base_mva 必须为正数")
    buses, seen = [], set()
    for b in case["buses"]:
        if "id" not in b:
            raise CaseError("母线缺少 id")
        if b["id"] in seen:
            raise CaseError("母线 id 重复: %r" % (b["id"],))
        seen.add(b["id"])
        kv = float(b.get("base_kv", 0.0))
        if kv <= 0:
            raise CaseError("母线 %r 的 base_kv 必须为正数" % (b["id"],))
        buses.append({"id": b["id"], "name": b.get("name", "Bus %s" % b["id"]),
                      "base_kv": kv, "c": float(b.get("voltage_factor_c", 1.1))})
    branches = []
    for br in case["branches"]:
        for k in ("from", "to"):
            if k not in br:
                raise CaseError("支路缺少 %s" % k)
            if br[k] not in seen:
                raise CaseError("支路引用了不存在的母线: %r" % (br[k],))
        z1 = complex(float(br.get("r_pu", 0.0)), float(br.get("x_pu", 0.0)))
        if abs(z1) < 1e-12:
            raise CaseError("支路 %s-%s 正序阻抗为零" % (br["from"], br["to"]))
        zs = bool(br.get("zero_seq", ("r0_pu" in br or "x0_pu" in br)))
        z0 = None
        if zs:
            z0 = complex(float(br.get("r0_pu", 0.0)), float(br.get("x0_pu", 0.0)))
            if abs(z0) < 1e-12:
                raise CaseError("支路 %s-%s 零序阻抗为零" % (br["from"], br["to"]))
        branches.append({"from": br["from"], "to": br["to"], "z1": z1,
                         "b1": float(br.get("b_pu", 0.0)), "tap": float(br.get("tap", 1.0)),
                         "zero_seq": zs, "z0": z0, "b0": float(br.get("b0_pu", 0.0))})
    sources = []
    for s in case["sources"]:
        if s.get("bus") not in seen:
            raise CaseError("电源引用了不存在的母线: %r" % (s.get("bus"),))
        if "sc_mva" in s:
            sk = float(s["sc_mva"])
            if sk <= 0:
                raise CaseError("电源 sc_mva 必须为正数")
            z1_mag = base / sk
            rx = float(s.get("r_over_x", 0.1))
            x1 = z1_mag / math.sqrt(1.0 + rx * rx)
            z1 = complex(rx * x1, x1)
        elif "z1_pu" in s:
            z1 = _as_complex(s["z1_pu"])
        else:
            raise CaseError("电源 %r 需给出 sc_mva 或 z1_pu" % (s,))
        k2 = float(s.get("x2_over_x1", 1.0))
        k0 = float(s.get("x0_over_x1", 1.0))
        z2 = complex(z1.real, z1.imag * k2)
        z0 = complex(z1.real, z1.imag * k0)
        sources.append({"bus": s["bus"], "name": s.get("name", "source@%s" % s["bus"]),
                        "z1": z1, "z2": z2, "z0": z0})
    if not sources:
        raise CaseError("至少需要一个电源")
    faults = []
    for f in case["faults"]:
        if f.get("bus") not in seen:
            raise CaseError("故障引用了不存在的母线: %r" % (f.get("bus"),))
        ftype = str(f.get("type", "3ph")).lower()
        if ftype not in FAULT_TYPES:
            raise CaseError("不支持的故障类型: %r（支持 %s）" % (ftype, "/".join(FAULT_TYPES)))
        faults.append({"bus": f["bus"], "type": ftype,
                       "zf": _as_complex(f.get("zf_pu", 0.0), 0j),
                       "name": f.get("name", "%s@bus%s" % (ftype, f["bus"]))})
    return {"meta": case["meta"], "base_mva": base, "buses": buses,
            "branches": branches, "sources": sources, "faults": faults}


def build_ybus(case, seq):
    """seq = 1/2/0。返回节点导纳矩阵与母线索引。"""
    buses = case["buses"]
    nb = len(buses)
    idx = {b["id"]: i for i, b in enumerate(buses)}
    y = [[0j] * nb for _ in range(nb)]
    for br in case["branches"]:
        if seq == 0:
            if not br["zero_seq"]:
                continue
            z, bch = br["z0"], br["b0"]
        else:
            z, bch = br["z1"], br["b1"]
        f, t = idx[br["from"]], idx[br["to"]]
        ys = 1.0 / z
        tap = br["tap"]
        bc = 1j * bch / 2.0
        y[f][f] += ys / (tap * tap) + bc
        y[t][t] += ys + bc
        y[f][t] += -ys / tap
        y[t][f] += -ys / tap
    for s in case["sources"]:
        i = idx[s["bus"]]
        zs = s["z1"] if seq == 1 else (s["z2"] if seq == 2 else s["z0"])
        y[i][i] += 1.0 / zs
    return y, idx


def invert_matrix(mat):
    """复数矩阵求逆（Gauss-Jordan 列主元）。"""
    n = len(mat)
    a = [row[:] + [1.0 if i == j else 0.0 for j in range(n)] for i, row in enumerate(mat)]
    for col in range(n):
        piv = max(range(col, n), key=lambda r: abs(a[r][col]))
        if abs(a[piv][col]) < 1e-14:
            raise CaseError("网络导纳矩阵奇异（可能缺少接地零序通路），无法求逆")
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


def _seq_currents(i1, i2, i0):
    ia = i1 + i2 + i0
    ib = A_OP * A_OP * i1 + A_OP * i2 + i0
    ic = A_OP * i1 + A_OP * A_OP * i2 + i0
    return ia, ib, ic


def compute_faults(case):
    base = case["base_mva"]
    buses = case["buses"]
    idx = {b["id"]: i for i, b in enumerate(buses)}
    y1, _ = build_ybus(case, 1)
    y2, _ = build_ybus(case, 2)
    z1 = invert_matrix(y1)
    z2 = invert_matrix(y2)
    need_zero = any(f["type"] in ("slg", "llg") for f in case["faults"])
    z0 = None
    if need_zero:
        y0, _ = build_ybus(case, 0)
        z0 = invert_matrix(y0)

    results = []
    for f in case["faults"]:
        b = next(x for x in buses if x["id"] == f["bus"])
        k = idx[f["bus"]]
        ibase_ka = base / (SQRT3 * b["base_kv"])
        e = complex(b["c"], 0.0)
        zf = f["zf"]
        z1k, z2k = z1[k][k], z2[k][k]
        out = {"name": f["name"], "bus": f["bus"], "type": f["type"],
               "base_kv": b["base_kv"], "voltage_factor_c": b["c"],
               "z1_pu": [round(z1k.real, 6), round(z1k.imag, 6)],
               "z1_ohm": [round(z1k.real * b["base_kv"] ** 2 / base, 4),
                          round(z1k.imag * b["base_kv"] ** 2 / base, 4)],
               "zf_pu": [round(zf.real, 6), round(zf.imag, 6)]}
        if f["type"] == "3ph":
            i1 = e / (z1k + zf)
            ia, ib, ic = i1, A_OP * A_OP * i1, A_OP * i1
            ik_pu = abs(i1)
            out.update({"i1_pu": abs(i1), "ikss_pu": round(ik_pu, 6),
                        "ikss_ka": round(ik_pu * ibase_ka, 4),
                        "phase_currents_ka": _phase_report(ia, ib, ic, ibase_ka),
                        "peak": _peak(z1k, ik_pu * ibase_ka)})
        elif f["type"] == "slg":
            z0k = z0[k][k]
            i1 = e / (z1k + z2k + z0k + 3.0 * zf)
            i2 = i0 = i1
            ia, ib, ic = _seq_currents(i1, i2, i0)
            out.update({"i1_pu": abs(i1), "ikss_pu": round(abs(ia), 6),
                        "ikss_ka": round(abs(ia) * ibase_ka, 4),
                        "phase_currents_ka": _phase_report(ia, ib, ic, ibase_ka),
                        "z0_pu": [round(z0k.real, 6), round(z0k.imag, 6)],
                        "z2_pu": [round(z2k.real, 6), round(z2k.imag, 6)]})
        elif f["type"] == "ll":
            i1 = e / (z1k + z2k + zf)
            i2 = -i1
            i0 = 0j
            ia, ib, ic = _seq_currents(i1, i2, i0)
            ik = max(abs(ib), abs(ic))
            out.update({"i1_pu": abs(i1), "ikss_pu": round(ik, 6),
                        "ikss_ka": round(ik * ibase_ka, 4),
                        "phase_currents_ka": _phase_report(ia, ib, ic, ibase_ka)})
        else:  # llg
            z0f = z0[k][k] + 3.0 * zf
            z0_eff = z0f
            denom = z2k + z0_eff
            i1 = e / (z1k + (z2k * z0_eff) / denom)
            i2 = -i1 * z0_eff / denom
            i0 = -i1 * z2k / denom
            ia, ib, ic = _seq_currents(i1, i2, i0)
            ik = max(abs(ib), abs(ic))
            ie = abs(3.0 * i0) * ibase_ka
            out.update({"i1_pu": abs(i1), "ikss_pu": round(ik, 6),
                        "ikss_ka": round(ik * ibase_ka, 4),
                        "earth_current_ka": round(ie, 4),
                        "phase_currents_ka": _phase_report(ia, ib, ic, ibase_ka),
                        "z0_pu": [round(z0[k][k].real, 6), round(z0[k][k].imag, 6)],
                        "z2_pu": [round(z2k.real, 6), round(z2k.imag, 6)]})
        results.append(out)
    return results


def _phase_report(ia, ib, ic, ibase_ka):
    def one(z):
        return {"mag_ka": round(abs(z) * ibase_ka, 4),
                "angle_deg": round(math.degrees(cmath.phase(z)), 2)}
    return {"a": one(ia), "b": one(ib), "c": one(ic)}


def _peak(z_thevenin, ikss_ka):
    rx = z_thevenin.real / z_thevenin.imag if abs(z_thevenin.imag) > 1e-12 else 0.0
    rx = max(rx, 0.0)
    kappa = 1.02 + 0.98 * math.exp(-3.0 * rx)
    return {"rx": round(rx, 4), "kappa": round(kappa, 4),
            "ip_ka": round(kappa * math.sqrt(2.0) * ikss_ka, 4)}


def evaluate_checks(case, results):
    checks = []
    sym_ok, sym_detail = True, []
    for r in results:
        pc = r["phase_currents_ka"]
        ma, mb, mc = pc["a"]["mag_ka"], pc["b"]["mag_ka"], pc["c"]["mag_ka"]
        scale = max(ma, mb, mc, 1e-9)
        if r["type"] == "slg":
            ok = (mb / scale < 1e-3 and mc / scale < 1e-3)
        elif r["type"] == "ll":
            ok = (ma / scale < 1e-3 and abs(mb - mc) / scale < 1e-3)
        elif r["type"] == "llg":
            ok = ma / scale < 1e-3 if abs(r["zf_pu"][0]) + abs(r["zf_pu"][1]) == 0 else True
        else:
            ok = (mb / scale > 0.999 and mc / scale > 0.999)
        if not ok:
            sym_ok = False
            sym_detail.append(r["name"])
    checks.append({"name": "fault_boundary_symmetry", "passed": sym_ok,
                   "value": sym_detail, "criterion": "故障边界条件（SLG: Ib=Ic=0; LL: Ia=0,Ib=-Ic; LLG: Ia=0; 3ph: 三相对称）"})
    peak_ok, peak_bad = True, []
    for r in results:
        if r["type"] == "3ph":
            k = r["peak"]["kappa"]
            if not (1.0 <= k <= 2.0) or r["peak"]["ip_ka"] <= r["ikss_ka"]:
                peak_ok = False
                peak_bad.append(r["name"])
    checks.append({"name": "peak_factor_bounds", "passed": peak_ok, "value": peak_bad,
                   "criterion": "1.0 <= kappa <= 2.0 且 ip > ikss"})
    nonzero = all(r["ikss_ka"] > 0 for r in results)
    checks.append({"name": "positive_fault_current", "passed": nonzero,
                   "value": [r["ikss_ka"] for r in results], "criterion": "所有故障 ikss > 0"})
    return checks


def run_case(case):
    results = compute_faults(case)
    checks = evaluate_checks(case, results)
    return {"case": case["meta"].get("name", ""), "base_mva": case["base_mva"],
            "method": "IEC 60909 equivalent voltage source (simplified) + symmetrical components",
            "faults": results, "checks": checks,
            "passed": all(c["passed"] for c in checks)}


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _symmetric_case():
    """两母线对称网络：Z0=Z2=Z1，可用解析比例校验各故障类型。"""
    return normalize_case({
        "meta": {"name": "selftest symmetric 2-bus", "base_mva": 100.0},
        "buses": [{"id": 1, "base_kv": 110.0, "voltage_factor_c": 1.1},
                  {"id": 2, "base_kv": 110.0, "voltage_factor_c": 1.1}],
        "branches": [{"from": 1, "to": 2, "r_pu": 0.02, "x_pu": 0.10,
                      "r0_pu": 0.02, "x0_pu": 0.10, "zero_seq": True}],
        "sources": [{"bus": 1, "sc_mva": 5000.0, "r_over_x": 0.1,
                     "x0_over_x1": 1.0, "x2_over_x1": 1.0}],
        "faults": [{"bus": 2, "type": t} for t in FAULT_TYPES],
    })


def run_selftest():
    out = []
    case = _symmetric_case()
    res = run_case(case)
    by_type = {f["type"]: f for f in res["faults"]}
    # 解析值：|Z1| = |z_src + z_line|
    zs_mag = 100.0 / 5000.0
    xs = zs_mag / math.sqrt(1.0 + 0.1 ** 2)
    z_tot = complex(0.1 * xs + 0.02, xs + 0.10)
    ibase = 100.0 / (SQRT3 * 110.0)
    ik3_exact = 1.1 / abs(z_tot) * ibase
    ok3 = abs(by_type["3ph"]["ikss_ka"] - ik3_exact) < 1e-3
    out.append({"name": "3ph_analytic_2bus", "passed": ok3,
                "detail": "ikss=%.4f kA, exact=%.4f kA" % (by_type["3ph"]["ikss_ka"], ik3_exact)})
    # 对称网络下各序相等：SLG = 3ph；LL = sqrt(3)/2 * 3ph；LLG 相电流 = 3ph
    i3 = by_type["3ph"]["ikss_ka"]
    islg = by_type["slg"]["ikss_ka"]
    ill = by_type["ll"]["ikss_ka"]
    illg = by_type["llg"]["ikss_ka"]
    out.append({"name": "slg_equals_3ph_when_z0_eq_z1", "passed": abs(islg - i3) / i3 < 1e-3,
                "detail": "slg=%.4f, 3ph=%.4f" % (islg, i3)})
    out.append({"name": "ll_ratio_sqrt3_over_2", "passed": abs(ill - i3 * SQRT3 / 2.0) / i3 < 1e-3,
                "detail": "ll=%.4f, expected=%.4f" % (ill, i3 * SQRT3 / 2.0)})
    out.append({"name": "llg_phase_current_equals_3ph", "passed": abs(illg - i3) / i3 < 1e-3,
                "detail": "llg=%.4f, 3ph=%.4f" % (illg, i3)})
    # 峰值系数
    rx = z_tot.real / z_tot.imag
    kappa = 1.02 + 0.98 * math.exp(-3.0 * rx)
    ip_exact = kappa * math.sqrt(2.0) * i3
    ip = by_type["3ph"]["peak"]["ip_ka"]
    out.append({"name": "peak_current_formula", "passed": abs(ip - ip_exact) < 5e-3,
                "detail": "ip=%.4f kA, exact=%.4f kA" % (ip, ip_exact)})
    out.append({"name": "boundary_checks", "passed": res["passed"],
                "detail": "all case checks passed=%s" % res["passed"]})
    # 负序/零序非对称情形：单独检查 SLG 解析式 3E/(Z1+Z2+Z0)
    case_u = normalize_case({
        "meta": {"name": "selftest asym", "base_mva": 100.0},
        "buses": [{"id": 1, "base_kv": 10.5, "voltage_factor_c": 1.1},
                  {"id": 2, "base_kv": 10.5, "voltage_factor_c": 1.1}],
        "branches": [{"from": 1, "to": 2, "r_pu": 0.01, "x_pu": 0.05,
                      "r0_pu": 0.03, "x0_pu": 0.15, "zero_seq": True}],
        "sources": [{"bus": 1, "sc_mva": 500.0, "r_over_x": 0.0,
                     "x0_over_x1": 2.0, "x2_over_x1": 1.0}],
        "faults": [{"bus": 2, "type": "slg"}],
    })
    ru = run_case(case_u)
    z1 = complex(0.01, 100.0 / 500.0 + 0.05)
    z2 = complex(0.01, 100.0 / 500.0 + 0.05)
    z0 = complex(0.03, 2.0 * 100.0 / 500.0 + 0.15)
    ia_exact = 3.0 * 1.1 / abs(z1 + z2 + z0) * (100.0 / (SQRT3 * 10.5))
    ia = ru["faults"][0]["ikss_ka"]
    out.append({"name": "slg_asymmetric_analytic", "passed": abs(ia - ia_exact) < 2e-3,
                "detail": "Ik=%.4f kA, exact=%.4f kA" % (ia, ia_exact)})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="短路电流计算（IEC 60909 简化 + 对称分量）")
    ap.add_argument("--case", help="算例 JSON 路径")
    ap.add_argument("--out", help="结果输出 JSON 路径")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    ap.add_argument("--list-faults", action="store_true", help="只列出算例中的故障定义")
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
        if args.list_faults:
            print(json.dumps(case["faults"], ensure_ascii=False, indent=2))
            return 0
        try:
            res = run_case(case)
        except CaseError as exc:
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
