#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulink 无头建模：算例 JSON -> .m 建模脚本 -> 静态校验 ->（可选）matlab -batch 实跑。

定位：面向 MATLAB R2025b（当前默认）与 R2020b，不依赖 MATLAB MCP Server 的离线建模流程。
输入是一个“模型规格”JSON（块表 + 连线表 + 输出信号 + 验收判据），脚本负责：
  1. 端口元数校验（Step=0入1出、Sum 按 Inputs 串、TransferFcn=1入1出 …）、重名/重叠/参数安全检查；
  2. 生成可独立运行的 .m 脚本（new_system / add_block / add_line / save_system / sim / writetable）；
  3. 对生成的 .m 做静态 lint（禁止 try-catch 吞异常、禁止脚本内局部 function、禁止 mask fontsize 等）；
  4. 传入 --run-matlab 且本机有 MATLAB 时，用 `matlab -batch "run('x.m')" -logfile ...` 实跑，
     读取 outputs.csv，按验收判据（final_value / overshoot_pct / rise_time_s / settling_time_s）判定。
没有 MATLAB 时仍输出完整的 .m 与静态校验结果，executed=false，passed 取决于静态检查。

Python 3.8+，仅标准库。
命令行:
    python simulink_modeling.py --case templates/case_rc_step.json --out result.json
    python simulink_modeling.py --case templates/case_rc_step.json --out result.json --emit-m rc.m --run-matlab
    python simulink_modeling.py --selftest
退出码: 0 通过 / 1 校验或验收未通过 / 2 输入错误
"""
import argparse
import csv
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

# 可用块类型: (库路径, 参数名白名单之外的通用性说明见 references/verification.md)
FIXED_BLOCKS = {
    "Step": ("simulink/Sources/Step", 0, 1),
    "Constant": ("simulink/Sources/Constant", 0, 1),
    "Clock": ("simulink/Sources/Clock", 0, 1),
    "Ramp": ("simulink/Sources/Ramp", 0, 1),
    "SineWave": ("simulink/Sources/Sine Wave", 0, 1),
    "Ground": ("simulink/Sources/Ground", 0, 1),
    "Inport": ("simulink/Sources/In1", 0, 1),
    "Outport": ("simulink/Sinks/Out1", 1, 0),
    "Terminator": ("simulink/Sinks/Terminator", 1, 0),
    "Scope": ("simulink/Sinks/Scope", 1, 0),
    "Gain": ("simulink/Math Operations/Gain", 1, 1),
    "Integrator": ("simulink/Continuous/Integrator", 1, 1),
    "Derivative": ("simulink/Continuous/Derivative", 1, 1),
    "TransferFcn": ("simulink/Continuous/Transfer Fcn", 1, 1),
    "StateSpace": ("simulink/Continuous/State-Space", 1, 1),
    "Saturation": ("simulink/Discontinuities/Saturation", 1, 1),
    "PID": ("simulink/Continuous/PID Controller", 1, 1),
    "Sum": ("simulink/Math Operations/Sum", None, 1),
    "Product": ("simulink/Math Operations/Product", None, 1),
    "Mux": ("simulink/Signal Routing/Mux", None, 1),
    "Demux": ("simulink/Signal Routing/Demux", 1, None),
}
NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
PARAM_NAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
IDENT_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
SIM_PARAM_KEYS = {"StopTime", "StartTime", "Solver", "SolverType", "MaxStep", "RelTol", "AbsTol", "FixedStep"}
FORBIDDEN_PARAM_CHARS = (";", "\n", "\r", "%")
METRIC_NAMES = ("final_value", "peak_value", "overshoot_pct", "rise_time_s", "settling_time_s")


class CaseError(ValueError):
    """输入算例不合法。"""


# ---------------------------------------------------------------------------
# 校验与规格解析
# ---------------------------------------------------------------------------

def _fmt_num(v):
    if isinstance(v, bool):
        return "1" if v else "0"
    if isinstance(v, int):
        return str(v)
    if isinstance(v, float):
        if math.isnan(v) or math.isinf(v):
            raise CaseError("参数值不能为 NaN/Inf")
        if abs(v - round(v)) < 1e-12 and abs(v) < 1e15:
            return str(int(round(v)))
        return repr(round(v, 10))
    return None


def _check_param_value(key, value):
    num = _fmt_num(value)
    if num is not None:
        return num
    if not isinstance(value, str):
        raise CaseError("参数 %s 的值必须为数字或字符串" % key)
    if any(ch in value for ch in FORBIDDEN_PARAM_CHARS):
        raise CaseError("参数 %s 的值含非法字符（; 换行 %%）：%r" % (key, value))
    return value


def _block_arity(btype, params):
    if btype == "Sum":
        s = str(params.get("Inputs", "++"))
        if not s or any(ch not in "+-|" for ch in s):
            raise CaseError("Sum.Inputs 只能是 + - | 组成的字符串，当前: %r" % (s,))
        n = sum(1 for ch in s if ch in "+-")
        if n < 1:
            raise CaseError("Sum.Inputs 至少需要 1 个 +/-")
        return n, 1
    if btype == "Product":
        s = str(params.get("Inputs", "2")).strip()
        if s.isdigit():
            n = int(s)
        elif s and all(ch in "*/" for ch in s):
            n = len(s)
        else:
            raise CaseError("Product.Inputs 非法: %r（应为数字或 */ 串）" % (s,))
        if n < 1:
            raise CaseError("Product 输入个数必须 >= 1")
        return n, 1
    if btype == "Mux":
        s = str(params.get("Inputs", "3")).strip()
        if not s.isdigit() or int(s) < 2:
            raise CaseError("Mux.Inputs 必须为 >=2 的整数: %r" % (s,))
        return int(s), 1
    if btype == "Demux":
        s = str(params.get("Outputs", "2")).strip()
        if not s.isdigit() or int(s) < 2:
            raise CaseError("Demux.Outputs 必须为 >=2 的整数: %r" % (s,))
        return 1, int(s)
    lib, ni, no = FIXED_BLOCKS[btype]
    return ni, no


def _parse_endpoint(text, side):
    if not isinstance(text, str) or "/" not in text:
        raise CaseError("%s 端点格式应为 'BlockName/port'，当前: %r" % (side, text))
    name, _, port_s = text.rpartition("/")
    if not port_s.isdigit():
        raise CaseError("%s 端点端口号必须为正整数: %r" % (side, text))
    return name, int(port_s)


def _overlaps(a, b):
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def normalize_spec(raw):
    if not isinstance(raw, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    for key in ("meta", "blocks", "lines"):
        if key not in raw:
            raise CaseError("缺少必需字段: %s" % key)
    meta = raw["meta"]
    model_name = str(meta.get("model_name", ""))
    if not NAME_RE.match(model_name) or len(model_name) < 3:
        raise CaseError("meta.model_name 需为 >=3 字符的 MATLAB 标识符: %r" % (model_name,))
    blocks, seen = [], set()
    for b in raw["blocks"]:
        if not isinstance(b, dict):
            raise CaseError("blocks 元素必须是对象")
        btype, name = b.get("type"), b.get("name")
        if btype not in FIXED_BLOCKS:
            raise CaseError("不支持的块类型: %r（支持: %s）" % (btype, ", ".join(sorted(FIXED_BLOCKS))))
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise CaseError("块名必须是合法标识符: %r" % (name,))
        if name in seen:
            raise CaseError("块名重复: %s" % name)
        seen.add(name)
        pos = b.get("position")
        if not (isinstance(pos, (list, tuple)) and len(pos) == 4 and
                all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in pos)):
            raise CaseError("块 %s 的 position 需为 [left top right bottom] 四个数字" % name)
        if not (pos[2] > pos[0] and pos[3] > pos[1]):
            raise CaseError("块 %s 的 position 需满足 right>left 且 bottom>top" % name)
        params = b.get("params", {})
        if not isinstance(params, dict):
            raise CaseError("块 %s 的 params 必须是对象" % name)
        clean = {}
        for k, v in params.items():
            if not PARAM_NAME_RE.match(str(k)):
                raise CaseError("块 %s 参数名非法: %r" % (name, k))
            if k == "Position":
                raise CaseError("块 %s：Position 请用 position 字段，不要在 params 里重复给出" % name)
            clean[k] = _check_param_value(k, v)
        if btype == "TransferFcn" and not ("Numerator" in clean and "Denominator" in clean):
            raise CaseError("TransferFcn 块 %s 需要 Numerator 与 Denominator 参数" % name)
        ni, no = _block_arity(btype, clean)
        blocks.append({"type": btype, "name": name, "position": [float(v) for v in pos],
                       "params": clean, "n_in": ni, "n_out": no})
    by_name = {b["name"]: b for b in blocks}
    lines = []
    for ln in raw["lines"]:
        if not (isinstance(ln, (list, tuple)) and len(ln) == 2):
            raise CaseError("lines 每项应为 [\"SrcBlk/port\", \"DstBlk/port\"]: %r" % (ln,))
        sn, sp = _parse_endpoint(ln[0], "源")
        dn, dp = _parse_endpoint(ln[1], "目标")
        if sn not in by_name:
            raise CaseError("连线引用了不存在的块: %s" % sn)
        if dn not in by_name:
            raise CaseError("连线引用了不存在的块: %s" % dn)
        if not (1 <= sp <= by_name[sn]["n_out"]):
            raise CaseError("源端点 %s 端口号超出范围（块 %s 只有 %d 个输出）" % (ln[0], sn, by_name[sn]["n_out"]))
        if not (1 <= dp <= by_name[dn]["n_in"]):
            raise CaseError("目标端点 %s 端口号超出范围（块 %s 只有 %d 个输入）" % (ln[1], dn, by_name[dn]["n_in"]))
        lines.append([sn, sp, dn, dp, ln[0], ln[1]])
    used_in = {}
    for (_sn, _sp, dn, dp, _s, _d) in lines:
        if (dn, dp) in used_in:
            raise CaseError("目标端口 %s/%d 被多条连线占用" % (dn, dp))
        used_in[(dn, dp)] = True
    # 输出
    outputs = []
    for o in raw.get("outputs", []):
        oname = o.get("name")
        if not isinstance(oname, str) or not IDENT_RE.match(oname):
            raise CaseError("outputs[].name 必须是合法标识符: %r" % (oname,))
        if oname in ("time",) or oname in [x["name"] for x in outputs]:
            raise CaseError("outputs 名称重复或与 time 冲突: %s" % oname)
        blk = o.get("block")
        port = int(o.get("port", 1))
        if blk not in by_name:
            raise CaseError("输出引用了不存在的块: %r" % (blk,))
        if not (1 <= port <= by_name[blk]["n_out"]):
            raise CaseError("输出 %s 的端口 %d 超出块 %s 的输出端口范围" % (oname, port, blk))
        tw_name = "ToWs_" + oname
        if tw_name in by_name:
            raise CaseError("自动生成的 To Workspace 块名 %s 与用户块重名" % tw_name)
        outputs.append({"name": oname, "block": blk, "port": port, "to_ws_block": tw_name})
    # 仿真设置
    sim = {}
    for k, v in raw.get("sim", {}).items():
        if k not in SIM_PARAM_KEYS:
            raise CaseError("sim 中的参数 %r 不受支持（允许: %s）" % (k, ", ".join(sorted(SIM_PARAM_KEYS))))
        sim[k] = _check_param_value(k, v)
    if "StopTime" not in sim:
        sim["StopTime"] = "10"
    acceptance = []
    for acc in raw.get("acceptance", []):
        metric = acc.get("metric")
        if metric not in METRIC_NAMES:
            raise CaseError("acceptance.metric 不支持: %r（允许: %s）" % (metric, ", ".join(METRIC_NAMES)))
        if acc.get("signal") not in [o["name"] for o in outputs]:
            raise CaseError("acceptance.signal 未在 outputs 中定义: %r" % (acc.get("signal"),))
        op = acc.get("op")
        if op not in ("approx", "lte", "gte"):
            raise CaseError("acceptance.op 必须是 approx/lte/gte: %r" % (op,))
        item = {"metric": metric, "signal": acc["signal"], "op": op}
        if op == "approx":
            if "value" not in acc or "tol" not in acc:
                raise CaseError("approx 判据需要 value 与 tol")
            item["value"] = float(acc["value"])
            item["tol"] = float(acc["tol"])
        else:
            if "value" not in acc:
                raise CaseError("%s 判据需要 value" % op)
            item["value"] = float(acc["value"])
        acceptance.append(item)
    if not outputs:
        raise CaseError("至少需要在 outputs 中声明一个输出信号（用于生成 To Workspace 与 CSV）")
    return {"meta": meta, "model_name": model_name, "blocks": blocks, "lines": lines,
            "outputs": outputs, "sim": sim, "acceptance": acceptance}


# ---------------------------------------------------------------------------
# .m 生成
# ---------------------------------------------------------------------------

def _matlab_str(s):
    return "'" + str(s).replace("'", "''") + "'"


def _fmt_pos(pos):
    return "[%s]" % " ".join(_fmt_num(v) for v in pos)


def generate_script(spec, outdir):
    mdl = spec["model_name"]
    out_posix = Path(outdir).resolve().as_posix()
    L = []
    L.append("%% Auto-generated by simulink-headless-modeling (simulink_modeling.py)")
    L.append("%% Model: %s" % mdl)
    L.append("mdl = %s;" % _matlab_str(mdl))
    L.append("outdir = %s;" % _matlab_str(out_posix))
    L.append("if ~exist(outdir, 'dir'), mkdir(outdir); end")
    L.append("if bdIsLoaded(mdl), close_system(mdl, 0); end")
    L.append("new_system(mdl);")
    for k in sorted(spec["sim"]):
        L.append("set_param(mdl, %s, %s);" % (_matlab_str(k), _matlab_str(spec["sim"][k])))
    max_right = 0.0
    for b in spec["blocks"]:
        lib = FIXED_BLOCKS[b["type"]][0]
        args = ["add_block(%s, %s, 'Position', %s" % (_matlab_str(lib), _matlab_str(mdl + "/" + b["name"]), _fmt_pos(b["position"]))]
        for k in sorted(b["params"]):
            args.append(", %s, %s" % (_matlab_str(k), _matlab_str(b["params"][k])))
        L.append("".join(args) + ");")
        max_right = max(max_right, b["position"][2])
    # 输出: 自动追加 To Workspace 块
    tw_x = max_right + 50
    for i, o in enumerate(spec["outputs"]):
        pos = [tw_x, 40.0 + 70.0 * i, tw_x + 60.0, 40.0 + 70.0 * i + 30.0]
        L.append("add_block('simulink/Sinks/To Workspace', %s, 'Position', %s, 'VariableName', %s);" % (
            _matlab_str(mdl + "/" + o["to_ws_block"]), _fmt_pos(pos), _matlab_str(o["name"])))
    for ln in spec["lines"]:
        L.append("add_line(mdl, %s, %s, 'autorouting', 'on');" % (_matlab_str(ln[4]), _matlab_str(ln[5])))
    for o in spec["outputs"]:
        L.append("add_line(mdl, %s, %s, 'autorouting', 'on');" % (
            _matlab_str("%s/%d" % (o["block"], o["port"])), _matlab_str(o["to_ws_block"] + "/1")))
    L.append("save_system(mdl, fullfile(outdir, [mdl '.slx']));")
    L.append("simOut = sim(mdl, 'ReturnWorkspaceOutputs', 'on');")
    names = [o["name"] for o in spec["outputs"]]
    for nm in names:
        L.append("v = simOut.get(%s);" % _matlab_str(nm))
        L.append("if isa(v, 'timeseries')")
        L.append("  t_%s = v.Time(:); y_%s = reshape(double(v.Data), [], 1);" % (nm, nm))
        L.append("elseif isstruct(v)")
        L.append("  t_%s = v.time(:); y_%s = reshape(double(v.signals.values), [], 1);" % (nm, nm))
        L.append("else")
        L.append("  error('To Workspace output %s has unsupported format');" % nm)
        L.append("end")
    col_exprs = ["t_" + names[0], "time"]
    for nm in names:
        col_exprs.append("y_" + nm)
        col_exprs.append(nm)
    L.append("tbl = table(%s);" % ", ".join(col_exprs[0::2]))
    L.append("tbl.Properties.VariableNames = {%s};" % ", ".join(_matlab_str(c) for c in col_exprs[1::2]))
    L.append("writetable(tbl, fullfile(outdir, 'outputs.csv'));")
    L.append("disp('SIMULINK_MODEL_OK');")
    L.append("set_param(mdl, 'Dirty', 'off');")
    L.append("close_system(mdl, 0);")
    return "\n".join(L) + "\n"


# ---------------------------------------------------------------------------
# 静态 lint（针对生成的 .m 及同类人工脚本）
# ---------------------------------------------------------------------------

def lint_model_script(text):
    violations = []
    if re.search(r"^\s*try\b", text, flags=re.M) or re.search(r"^\s*catch\b", text, flags=re.M):
        violations.append("禁止 try/catch 包裹 set_param/add_block（会吞掉块参数错误）")
    if re.search(r"^\s*function\b", text, flags=re.M):
        violations.append("脚本内不要定义局部 function（run() 下易与匿名函数重名冲突）")
    if "fontsize" in text.lower():
        violations.append("MaskDisplay 的 text 不支持 fontsize（R2020b/R2025b 整条不渲染）")
    if re.search(r"patch\s*\(", text):
        violations.append("掩膜绘图不要用 patch（图标中显示 ???），改用 plot 闭环")
    if re.search(r"plot\s*\([^)]*'[krgbcmyw]'", text):
        violations.append("MaskDisplay 的 plot 只接受数值参数，颜色请单独用 color('k')")
    if "ReturnWorkspaceOutputs" not in text and "sim(" in text:
        violations.append("sim 调用建议显式 ReturnWorkspaceOutputs='on' 以便取回 To Workspace 数据")
    if "set_param(mdl, 'Dirty', 'off')" not in text:
        violations.append("末尾缺少 set_param(mdl,'Dirty','off') + close_system(mdl,0)，-batch 退出会报模型未关闭")
    if "close_system(mdl, 0)" not in text:
        violations.append("末尾缺少 close_system(mdl,0)")
    return violations


def analyze_spec(raw, outdir):
    """完整静态分析：返回结果字典（不执行 MATLAB）。"""
    spec = normalize_spec(raw)
    # 布局重叠检查（仅用户块；自动生成的 To Workspace 不参与）
    overlaps = []
    bl = spec["blocks"]
    for i in range(len(bl)):
        for j in range(i + 1, len(bl)):
            if _overlaps(bl[i]["position"], bl[j]["position"]):
                overlaps.append("%s <-> %s" % (bl[i]["name"], bl[j]["name"]))
    script = generate_script(spec, outdir)
    lint = lint_model_script(script)
    checks = [
        {"name": "unique_block_names", "passed": True, "value": len(bl), "criterion": "块名唯一且为合法标识符"},
        {"name": "port_arity_and_lines", "passed": True, "value": len(spec["lines"]),
         "criterion": "每条连线的源/目标端口均存在且未重复占用同一输入端口"},
        {"name": "layout_no_overlap", "passed": len(overlaps) == 0, "value": overlaps,
         "criterion": "用户块 Position 矩形互不重叠"},
        {"name": "script_lint", "passed": len(lint) == 0, "value": lint,
         "criterion": "生成脚本通过无头建模 lint（R2020b/R2025b：无 try/catch、无局部函数、有 Dirty/close 收尾）"},
    ]
    return {"spec": spec, "script": script, "checks": checks,
            "passed": all(c["passed"] for c in checks)}


# ---------------------------------------------------------------------------
# MATLAB 执行（可选）
# ---------------------------------------------------------------------------

def find_matlab(explicit=None):
    cands = []
    if explicit:
        cands.append(explicit)
    if os.environ.get("MATLAB_EXE"):
        cands.append(os.environ["MATLAB_EXE"])
    w = shutil.which("matlab")
    if w:
        cands.append(w)
    # 默认优先最新版本（本机默认 R2025b）；Program Files 下按版本号倒序，再退回旧版安装目录
    mroot = r"C:/Program Files/MATLAB"
    if os.path.isdir(mroot):
        for d in sorted(os.listdir(mroot), reverse=True):
            cands.append(os.path.join(mroot, d, "bin", "matlab.exe"))
    cands.append(r"D:/Matlab 2020b/bin/matlab.exe")
    for c in cands:
        if c and os.path.isfile(c):
            return c
    return None


def build_matlab_command(exe, script_path, logfile):
    return [str(exe), "-batch", "run('%s')" % Path(script_path).resolve().as_posix(),
            "-logfile", str(logfile)]


def parse_matlab_log(text):
    ok_marker = "SIMULINK_MODEL_OK" in text
    errors = []
    for line in text.splitlines():
        s = line.strip()
        if not s:
            continue
        if s.startswith("错误") or "Error using" in s or s.startswith("Error:") or "错误使用" in s:
            errors.append(s)
    return {"ok_marker": ok_marker, "error_lines": errors, "n_lines": len(text.splitlines())}


def run_matlab(exe, script_path, workdir, timeout=420):
    workdir = Path(workdir)
    logfile = workdir / "matlab.log"
    cmd = build_matlab_command(exe, script_path, logfile)
    try:
        proc = subprocess.run(cmd, cwd=str(workdir), capture_output=True, text=True,
                              encoding="utf-8", errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        return {"ok": False, "returncode": None, "error": "timeout after %ss" % timeout,
                "log_tail": "", "cmd": cmd}
    log_text = ""
    if logfile.exists():
        log_text = logfile.read_text(encoding="utf-8", errors="replace")
    if not log_text.strip():
        log_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
    parsed = parse_matlab_log(log_text)
    ok = proc.returncode == 0 and parsed["ok_marker"]
    return {"ok": bool(ok), "returncode": proc.returncode, "marker": parsed["ok_marker"],
            "error_lines": parsed["error_lines"], "log_tail": log_text[-1200:], "cmd": cmd}


# ---------------------------------------------------------------------------
# 指标与验收
# ---------------------------------------------------------------------------

def extract_metrics(rows, signal):
    t = [float(r["time"]) for r in rows]
    y = [float(r[signal]) for r in rows]
    if len(t) < 3:
        raise CaseError("outputs.csv 采样点不足")
    y0 = y[0]
    tail = max(1, len(y) // 20)
    final = sum(y[-tail:]) / tail
    peak = max(y)
    change = final - y0
    overshoot = 0.0
    rise = None
    settling = None
    if abs(change) > 1e-12:
        sgn = 1.0 if change > 0 else -1.0
        yn = [(v - y0) / change for v in y]
        overshoot = max(0.0, (max(yn) - 1.0) * 100.0)

        def cross_time(level):
            for i in range(1, len(yn)):
                a, b = yn[i - 1] - level, yn[i] - level
                if a < 0 <= b or (a == 0 and b != 0):
                    if abs(b - a) < 1e-15:
                        return t[i]
                    return t[i - 1] + (t[i] - t[i - 1]) * (-a) / (b - a)
            return None
        t_lo = cross_time(0.10)
        t_hi = cross_time(0.90)
        if t_lo is not None and t_hi is not None:
            rise = t_hi - t_lo
        band = 0.02
        last_out = -1
        for i, v in enumerate(yn):
            if abs(v - 1.0) > band:
                last_out = i
        if last_out < len(yn) - 1:
            settling = t[last_out + 1] - t[0]
        else:
            settling = None
    return {"final_value": round(final, 6), "peak_value": round(peak, 6),
            "overshoot_pct": round(overshoot, 4),
            "rise_time_s": None if rise is None else round(rise, 5),
            "settling_time_s": None if settling is None else round(settling, 5),
            "initial_value": round(y0, 6)}


def evaluate_acceptance(acceptance, metrics_by_signal):
    checks = []
    for acc in acceptance:
        m = metrics_by_signal.get(acc["signal"], {})
        val = m.get(acc["metric"])
        ok = False
        detail = None
        if val is not None:
            if acc["op"] == "approx":
                ok = abs(val - acc["value"]) <= acc["tol"]
                detail = "|%.6g - %.6g| <= %.4g" % (val, acc["value"], acc["tol"])
            elif acc["op"] == "lte":
                ok = val <= acc["value"]
                detail = "%.6g <= %.6g" % (val, acc["value"])
            else:
                ok = val >= acc["value"]
                detail = "%.6g >= %.6g" % (val, acc["value"])
        checks.append({"name": "accept_%s_%s" % (acc["signal"], acc["metric"]), "passed": bool(ok),
                       "value": val, "criterion": "%s %s %s (%s)" % (
                           acc["metric"], acc["op"], acc.get("value"), detail or "metric is None")})
    return checks


def read_outputs_csv(path, signal_names):
    with open(path, "r", encoding="utf-8-sig", newline="") as f:
        reader = csv.DictReader(f)
        cols = reader.fieldnames or []
        if "time" not in cols:
            raise CaseError("outputs.csv 缺少 time 列")
        for nm in signal_names:
            if nm not in cols:
                raise CaseError("outputs.csv 缺少信号列: %s" % nm)
        rows = list(reader)
    if not rows:
        raise CaseError("outputs.csv 为空")
    return rows


# ---------------------------------------------------------------------------
# 主流程
# ---------------------------------------------------------------------------

def run_case(raw, emit_m=None, run_sim=False, matlab_exe=None, timeout=420):
    tmp_ctx = None
    if emit_m:
        outdir = Path(emit_m).resolve().parent
        outdir.mkdir(parents=True, exist_ok=True)
    else:
        tmp_ctx = tempfile.TemporaryDirectory(prefix="simulink_model_")
        outdir = Path(tmp_ctx.name)
    res = analyze_spec(raw, outdir)
    spec = res["spec"]
    script_path = Path(emit_m).resolve() if emit_m else (outdir / (spec["model_name"] + "_build.m"))
    script_path.write_text(res["script"], encoding="utf-8")
    checks = list(res["checks"])
    result = {"case": spec["meta"].get("name", ""), "model_name": spec["model_name"],
              "script_file": str(script_path), "generated_script": res["script"],
              "block_count": len(spec["blocks"]), "line_count": len(spec["lines"]),
              "outputs": [o["name"] for o in spec["outputs"]],
              "executed": False, "checks": checks, "passed": False}
    if run_sim:
        exe = find_matlab(matlab_exe)
        if exe is None:
            checks.append({"name": "matlab_available", "passed": False, "value": None,
                           "criterion": "未找到 MATLAB（--matlab-exe / MATLAB_EXE / PATH / 默认安装目录）"})
        else:
            rr = run_matlab(exe, script_path, outdir, timeout)
            result["executed"] = True
            result["matlab"] = {"exe": exe, "returncode": rr["returncode"], "marker": rr.get("marker"),
                                "error_lines": rr.get("error_lines", []),
                                "log_tail": rr.get("log_tail", "")}
            checks.append({"name": "matlab_run", "passed": bool(rr["ok"]),
                           "value": rr["returncode"],
                           "criterion": "matlab -batch 退出码 0 且日志含 SIMULINK_MODEL_OK"})
            csv_path = outdir / "outputs.csv"
            checks.append({"name": "outputs_csv_written", "passed": csv_path.exists(),
                           "value": str(csv_path), "criterion": "仿真结束后生成 outputs.csv"})
            if rr["ok"] and csv_path.exists():
                try:
                    rows = read_outputs_csv(csv_path, [o["name"] for o in spec["outputs"]])
                    metrics = {o["name"]: extract_metrics(rows, o["name"]) for o in spec["outputs"]}
                    result["metrics"] = metrics
                    acc_checks = evaluate_acceptance(spec["acceptance"], metrics)
                    checks.extend(acc_checks)
                except CaseError as exc:
                    checks.append({"name": "metrics_parse", "passed": False, "value": str(exc),
                                   "criterion": "outputs.csv 可解析且指标可计算"})
    result["checks"] = checks
    result["passed"] = all(c["passed"] for c in checks)
    if tmp_ctx is not None:
        result["_tmpdir"] = tmp_ctx  # 由调用方清理；CLI 场景运行完自动清理
    return result


def _plain_result(res):
    res = dict(res)
    res.pop("_tmpdir", None)
    return res


# ---------------------------------------------------------------------------
# 自检
# ---------------------------------------------------------------------------

def _sample_spec():
    return {
        "meta": {"name": "selftest closed-loop first-order", "model_name": "selftest_loop"},
        "sim": {"StopTime": "5", "Solver": "ode45"},
        "blocks": [
            {"type": "Step", "name": "Step", "position": [30, 90, 90, 118], "params": {"Time": "0", "After": "1"}},
            {"type": "Sum", "name": "Sum", "position": [130, 85, 165, 125], "params": {"Inputs": "+-"}},
            {"type": "Gain", "name": "Kp", "position": [200, 88, 250, 122], "params": {"Gain": "2"}},
            {"type": "TransferFcn", "name": "Plant", "position": [290, 80, 370, 130],
             "params": {"Numerator": "[1]", "Denominator": "[2 1]"}},
            {"type": "Scope", "name": "Scope", "position": [440, 70, 480, 100], "params": {}},
        ],
        "lines": [["Step/1", "Sum/1"], ["Sum/1", "Kp/1"], ["Kp/1", "Plant/1"],
                  ["Plant/1", "Sum/2"], ["Plant/1", "Scope/1"]],
        "outputs": [{"name": "y", "block": "Plant", "port": 1}],
    }


def run_selftest():
    out = []

    # 1) 正常规格：生成脚本 + 静态检查
    res = analyze_spec(_sample_spec(), tempfile.gettempdir())
    sc = res["script"]
    ok_gen = (res["passed"] and "add_block('simulink/Continuous/Transfer Fcn'" in sc and
              "add_line(mdl, 'Plant/1', 'Sum/2', 'autorouting', 'on');" in sc and
              "add_block('simulink/Sinks/To Workspace'" in sc and
              "simOut = sim(mdl, 'ReturnWorkspaceOutputs', 'on');" in sc and
              "set_param(mdl, 'Dirty', 'off');" in sc)
    out.append({"name": "spec_to_script_generation", "passed": bool(ok_gen),
                "detail": "blocks=%d lines=%d checks=%s" % (
                    len(res["spec"]["blocks"]), len(res["spec"]["lines"]),
                    [(c["name"], c["passed"]) for c in res["checks"]])})

    # 2) 端口越界必须报错
    bad = _sample_spec()
    bad["lines"].append(["Plant/2", "Scope/1"])
    try:
        analyze_spec(bad, tempfile.gettempdir())
        caught = False
        msg = ""
    except CaseError as exc:
        caught, msg = True, str(exc)
    out.append({"name": "port_arity_rejection", "passed": bool(caught and "端口号超出范围" in msg),
                "detail": msg or "no error raised"})

    # 3) 参数注入（分号）必须报错
    bad2 = _sample_spec()
    bad2["blocks"][3]["params"]["Denominator"] = "[2 1]; system('calc')"
    try:
        analyze_spec(bad2, tempfile.gettempdir())
        caught2, msg2 = False, ""
    except CaseError as exc:
        caught2, msg2 = True, str(exc)
    out.append({"name": "param_injection_rejection", "passed": bool(caught2 and "非法字符" in msg2),
                "detail": msg2 or "no error raised"})

    # 4) 布局重叠应判失败（checks 而非异常）
    ov = _sample_spec()
    ov["blocks"][4]["position"] = [300, 90, 340, 120]  # 与 Plant 重叠
    r_ov = analyze_spec(ov, tempfile.gettempdir())
    lay = next(c for c in r_ov["checks"] if c["name"] == "layout_no_overlap")
    out.append({"name": "overlap_detection", "passed": bool((not r_ov["passed"]) and (not lay["passed"])),
                "detail": "overlaps=%s" % lay["value"]})

    # 5) lint 负例
    bad_script = ("function y=f(x)\ntry, set_param('a','b','c'); catch, end\nend\n"
                  "md = \"text(0.5,0.5,'4','fontsize',12); plot([0 1],[0 1],'k');\"\n")
    viol = lint_model_script(bad_script)
    out.append({"name": "lint_negative_cases", "passed": len(viol) >= 4,
                "detail": "violations=%d: %s" % (len(viol), "; ".join(viol)[:300])})

    # 6) MATLAB 命令构造与日志解析
    cmd = build_matlab_command(r"C:/Program Files/MATLAB/R2025b/bin/matlab.exe", r"C:/tmp/a/b.m", r"C:/tmp/a/log.txt")
    ok_cmd = (cmd[1] == "-batch" and cmd[2] == "run('C:/tmp/a/b.m')" and "-logfile" in cmd)
    parsed = parse_matlab_log("Warning: x\n错误使用 add_line\nSIMULINK_MODEL_OK\n")
    out.append({"name": "matlab_command_and_log_parse",
                "passed": bool(ok_cmd and parsed["ok_marker"] and len(parsed["error_lines"]) == 1),
                "detail": "cmd=%s | marker=%s errors=%s" % (cmd, parsed["ok_marker"], parsed["error_lines"])})

    # 7) 验收判据逻辑
    metrics = {"y": {"final_value": 0.997, "overshoot_pct": 0.0, "rise_time_s": 1.10, "settling_time_s": 1.95}}
    acc = [{"metric": "final_value", "signal": "y", "op": "approx", "value": 1.0, "tol": 0.01},
           {"metric": "overshoot_pct", "signal": "y", "op": "lte", "value": 0.5},
           {"metric": "settling_time_s", "signal": "y", "op": "lte", "value": 1.5}]
    ac = evaluate_acceptance(acc, metrics)
    out.append({"name": "acceptance_evaluation", "passed": ac[0]["passed"] and ac[1]["passed"] and not ac[2]["passed"],
                "detail": [(c["name"], c["passed"]) for c in ac]})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Simulink 无头建模（算例 JSON -> .m -> 静态校验 -> 可选 MATLAB 实跑）")
    ap.add_argument("--case", help="模型规格 JSON 路径")
    ap.add_argument("--out", help="结果 JSON 路径")
    ap.add_argument("--emit-m", help="把生成的 .m 写到该路径（模型/CSV 也输出到同目录）")
    ap.add_argument("--run-matlab", action="store_true", help="调用 MATLAB -batch 实际建模并仿真")
    ap.add_argument("--matlab-exe", help="显式指定 matlab 可执行文件")
    ap.add_argument("--timeout", type=int, default=420, help="MATLAB 运行超时（秒）")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        res = run_selftest()
    else:
        if not args.case:
            ap.error("需要 --case 或 --selftest")
        try:
            raw = json.loads(Path(args.case).read_text(encoding="utf-8"))
        except (OSError, ValueError) as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
        try:
            res = run_case(raw, emit_m=args.emit_m, run_sim=args.run_matlab,
                           matlab_exe=args.matlab_exe, timeout=args.timeout)
        except CaseError as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
        res = _plain_result(res)
        res.pop("_tmpdir", None)
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written: %s | passed=%s" % (args.out, res.get("passed")))
    else:
        print(text)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
