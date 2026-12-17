#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Simulink 掩膜图标 / 单画布电路图：MaskDisplay 生成与语法校验（R2020b/R2025b 兼容）。

输入一个绘图规格 JSON（ports + draw 操作序列），输出可读的 MaskDisplay 文本与可直接粘贴/运行的
MATLAB set_param 片段。针对 R2020b 实测、并在 R2025b 复测确认的限制做静态校验：
  - plot 只接受数值参数（颜色必须用单独命令 color('k')，不能写 plot(x,y,'k')）；
  - text(x,y,'str') 只接受 3 个参数（不支持 fontsize，否则整条文字不渲染）；
  - 不要使用 patch（图标会显示 ???）；
  - 空的 MaskDisplay 用 plot(NaN,NaN); 占位；
  - 端口标签用 port_label('input'/'output', idx, 'label') 写在 MaskDisplay 里。

Python 3.8+，仅标准库。
命令行:
    python mask_drawing.py --case templates/case_voltage_loop_icon.json --out result.json
    python mask_drawing.py --case templates/case_voltage_loop_icon.json --emit-m mask.m
    python mask_drawing.py --selftest
退出码: 0 通过 / 1 校验失败 / 2 输入错误
"""
import argparse
import json
import math
import re
import sys
from pathlib import Path

ALLOWED_COLORS = set("krgbcmyw")
# R2020b 实测（R2025b 沿用同一 lint 规则）：color('k') 这类单字母会报 "Invalid argument passed to the 'color' drawing command"，
# 必须用完整颜色名。
COLOR_NAMES = {"k": "black", "r": "red", "g": "green", "b": "blue",
               "c": "cyan", "m": "magenta", "y": "yellow", "w": "white"}
OP_KEYS = {
    "color": {"op", "value"},
    "plot": {"op", "points"},
    "text": {"op", "at", "string"},
}
KNOWN_HINT = "允许的 op: color / plot / text（端口标签由 ports 字段自动生成 port_label）"


class CaseError(ValueError):
    """输入算例不合法。"""


def _fmt_num(v, what="数值"):
    if isinstance(v, bool) or not isinstance(v, (int, float)):
        raise CaseError("%s 必须是数字: %r" % (what, v))
    if math.isnan(v) or math.isinf(v):
        raise CaseError("%s 不能为 NaN/Inf" % what)
    s = ("%.6f" % float(v)).rstrip("0").rstrip(".")
    if s in ("-0", ""):
        s = "0"
    return s


def _check_text(s, what):
    if not isinstance(s, str) or not s:
        raise CaseError("%s 必须是非空字符串" % what)
    if len(s) > 60:
        raise CaseError("%s 过长（>60 字符），掩膜图标内放不下" % what)
    for ch in ("\n", "\r", ";", "%"):
        if ch in s:
            raise CaseError("%s 含非法字符 %r: %r" % (what, ch, s))
    return s


def _matlab_quote(s):
    return "'" + str(s).replace("'", "''") + "'"


def normalize_spec(raw):
    if not isinstance(raw, dict):
        raise CaseError("算例顶层必须是 JSON 对象")
    meta = raw.get("meta") or {}
    block = str(meta.get("block", ""))
    if not re.match(r"^[A-Za-z][A-Za-z0-9_]*(/[A-Za-z][A-Za-z0-9_]*)*$", block):
        raise CaseError("meta.block 需为合法块路径（如 'my_model/VoltageLoop' 或块名 'VoltageLoop'）: %r" % (block,))
    icon = raw.get("icon") or {}
    frame = bool(icon.get("frame", False))
    opaque = bool(icon.get("opaque", False))
    apply_mask = bool(icon.get("apply_mask", False))
    ports = raw.get("ports") or {}
    inputs = ports.get("inputs") or []
    outputs = ports.get("outputs") or []
    for side, arr in (("inputs", inputs), ("outputs", outputs)):
        if not isinstance(arr, list):
            raise CaseError("ports.%s 必须是字符串数组" % side)
        if len(arr) > 8:
            raise CaseError("ports.%s 最多 8 个端口" % side)
        for lab in arr:
            _check_text(lab, "ports.%s 标签" % side)
    ops = []
    for i, op in enumerate(raw.get("draw") or []):
        if not isinstance(op, dict):
            raise CaseError("draw[%d] 必须是对象" % i)
        kind = op.get("op")
        if kind not in OP_KEYS:
            raise CaseError("draw[%d].op 不支持: %r（%s）" % (i, kind, KNOWN_HINT))
        extra = set(op.keys()) - OP_KEYS[kind]
        if extra:
            hint = ""
            low = {str(k).lower() for k in extra}
            if "fontsize" in low:
                hint = "；R2020b/R2025b 的 mask text 不接受 fontsize（整条文字不渲染），字号只能靠块级 FontSize"
            elif kind == "plot" and ({"color", "colour", "style", "linestyle"} & low):
                hint = "；MaskDisplay 的 plot 只接受数值参数，颜色请用单独的 {\"op\":\"color\",\"value\":\"k\"}"
            raise CaseError("draw[%d] (%s) 含不支持的键 %s%s" % (i, kind, sorted(extra), hint))
        if kind == "color":
            val = op.get("value")
            if not isinstance(val, str) or val not in ALLOWED_COLORS:
                raise CaseError("draw[%d].color.value 需为单字母颜色（k/r/g/b/c/m/y/w）: %r" % (i, val))
            ops.append({"op": "color", "value": val})
        elif kind == "plot":
            pts = op.get("points")
            if not (isinstance(pts, list) and len(pts) >= 2):
                raise CaseError("draw[%d].points 至少需要 2 个 [x,y] 点" % i)
            clean = []
            for p in pts:
                if not (isinstance(p, (list, tuple)) and len(p) == 2):
                    raise CaseError("draw[%d].points 每个点需为 [x,y]" % i)
                clean.append([_fmt_num(p[0], "points.x"), _fmt_num(p[1], "points.y")])
            ops.append({"op": "plot", "points": clean})
        else:  # text
            at = op.get("at")
            if not (isinstance(at, (list, tuple)) and len(at) == 2):
                raise CaseError("draw[%d].at 需为 [x,y]" % i)
            ops.append({"op": "text", "at": [_fmt_num(at[0], "at.x"), _fmt_num(at[1], "at.y")],
                        "string": _check_text(op.get("string"), "draw[%d].string" % i)})
    return {"meta": {"name": meta.get("name", ""), "block": block}, "frame": frame,
            "opaque": opaque, "apply_mask": apply_mask, "inputs": inputs, "outputs": outputs,
            "draw": ops}


def build_commands(spec):
    cmds = []
    for op in spec["draw"]:
        if op["op"] == "color":
            cmds.append("color('%s');" % COLOR_NAMES[op["value"]])
        elif op["op"] == "plot":
            xs = " ".join(p[0] for p in op["points"])
            ys = " ".join(p[1] for p in op["points"])
            cmds.append("plot([%s],[%s]);" % (xs, ys))
        else:
            x, y = op["at"]
            s = op["string"].replace("'", "''")
            cmds.append("text(%s,%s,'%s');" % (x, y, s))
    for i, lab in enumerate(spec["inputs"], 1):
        cmds.append("port_label('input',%d,'%s');" % (i, lab.replace("'", "''")))
    for i, lab in enumerate(spec["outputs"], 1):
        cmds.append("port_label('output',%d,'%s');" % (i, lab.replace("'", "''")))
    if not cmds:
        cmds.append("plot(NaN,NaN);")
    return cmds


def generate_matlab(spec, cmds):
    L = ["% Auto-generated by simulink-mask-drawing (mask_drawing.py)"]
    L.append("blk = %s;" % _matlab_quote(spec["meta"]["block"]))
    args = ", ".join(_matlab_quote(c) for c in cmds)
    L.append("md = sprintf('%%s\\n', %s);" % args)
    L.append("set_param(blk, 'MaskDisplay', md);")
    L.append("set_param(blk, 'MaskIconFrame', '%s');" % ("on" if spec["frame"] else "off"))
    L.append("set_param(blk, 'MaskIconOpaque', '%s');" % ("opaque" if spec["opaque"] else "transparent"))
    if spec["apply_mask"]:
        L.append("set_param(blk, 'Mask', 'on');")
    L.append("disp('MASK_DISPLAY_OK');")
    return "\n".join(L) + "\n"


PLOT_RE = re.compile(r"^plot\(([^()]*)\);$")
TEXT_RE = re.compile(r"^text\(([^,()]+),([^,()]+),'((?:[^']|'')*)'\);$")
COLOR_RE = re.compile(r"^color\('(black|red|green|blue|cyan|magenta|yellow|white)'\);$")
PORT_RE = re.compile(r"^port_label\('(input|output)',(\d+),'((?:[^']|'')*)'\);$")


def lint_mask_display(display):
    """对 MaskDisplay 文本做语法与 R2020b/R2025b 兼容性检查，返回问题列表。"""
    issues = []
    in_seen, out_seen = 0, 0
    for raw_line in display.splitlines():
        s = raw_line.strip()
        if not s:
            continue
        if not s.endswith(";"):
            issues.append("命令未以分号结束: %s" % s[:60])
            continue
        if s.startswith("color("):
            if not COLOR_RE.match(s):
                issues.append("color 命令须用完整颜色名 color('black');（R2020b/R2025b 不支持 color('k') 单字母）: %s" % s[:60])
        elif s.startswith("plot("):
            m = PLOT_RE.match(s)
            if not m:
                issues.append("plot 命令应形如 plot([x...],[y...]);: %s" % s[:60])
                continue
            arg = m.group(1)
            if "'" in arg or '"' in arg:
                issues.append("plot 只接受数值参数，颜色/线型不能作参数（用 color('k') 单独设置）: %s" % s[:60])
                continue
            if arg.strip() == "NaN,NaN":
                continue  # 占位命令
            if not re.match(r"^[\s0-9eE\+\-\.\[\],]+$", arg):
                issues.append("plot 参数含非数值内容: %s" % s[:60])
                continue
            arrays = re.findall(r"\[([^\]]*)\]", arg)
            if len(arrays) != 2:
                issues.append("plot 需要两个坐标数组 [x],[y]: %s" % s[:60])
                continue
            nx, ny = len(arrays[0].split()), len(arrays[1].split())
            if nx != ny or nx < 2:
                issues.append("plot 两坐标数组长度需相等且 >=2（当前 %d vs %d）: %s" % (nx, ny, s[:60]))
        elif s.startswith("text("):
            if "fontsize" in s.lower():
                issues.append("text 不支持 fontsize（R2020b/R2025b 整条文字不渲染）: %s" % s[:60])
            elif not TEXT_RE.match(s):
                issues.append("text 只接受 3 个参数 text(x,y,'str');: %s" % s[:60])
            else:
                txt = TEXT_RE.match(s).group(3)
                if any(ord(ch) > 127 for ch in txt):
                    issues.append("掩膜内非 ASCII 文字（中文等）在 R2020b 会渲染成 ???（R2025b 仍按 ASCII-only 校验），请改用英文或把标注移到块外: %s" % s[:60])
        elif s.startswith("port_label("):
            m = PORT_RE.match(s)
            if not m:
                issues.append("port_label 格式应为 port_label('input|output',idx,'label');: %s" % s[:60])
            else:
                side, idx = m.group(1), int(m.group(2))
                if side == "input":
                    in_seen += 1
                    if idx != in_seen:
                        issues.append("input 端口标签序号应从 1 连续递增（当前 %d）" % idx)
                else:
                    out_seen += 1
                    if idx != out_seen:
                        issues.append("output 端口标签序号应从 1 连续递增（当前 %d）" % idx)
        elif s.startswith("patch("):
            issues.append("不要用 patch（掩膜图标中会显示 ???），改用 plot 闭环多边形: %s" % s[:60])
        else:
            issues.append("未知的 MaskDisplay 命令: %s" % s[:60])
    return issues


def analyze(raw):
    spec = normalize_spec(raw)
    cmds = build_commands(spec)
    display = "\n".join(cmds) + "\n"
    matlab = generate_matlab(spec, cmds)
    issues = lint_mask_display(display)
    n_in_lbl, n_out_lbl = len(spec["inputs"]), len(spec["outputs"])
    got_in = sum(1 for c in cmds if c.startswith("port_label('input'"))
    got_out = sum(1 for c in cmds if c.startswith("port_label('output'"))
    n_plot = sum(1 for c in cmds if c.startswith("plot(") and "NaN" not in c)
    n_text = sum(1 for c in cmds if c.startswith("text("))
    empty_placeholder = (len(spec["draw"]) == 0 and n_in_lbl == 0 and n_out_lbl == 0)
    checks = [
        {"name": "display_syntax_lint", "passed": len(issues) == 0, "value": issues,
         "criterion": "MaskDisplay 命令均为合法格式（plot 纯数值、text 3 参数无 fontsize、无 patch）"},
        {"name": "port_labels_match", "passed": got_in == n_in_lbl and got_out == n_out_lbl and not empty_placeholder or
         (empty_placeholder and got_in == 0 and got_out == 0),
         "value": {"input": got_in, "output": got_out, "declared": [n_in_lbl, n_out_lbl]},
         "criterion": "port_label 数量与 ports 声明一致（序号从 1 连续）"},
        {"name": "display_non_empty", "passed": len(display.strip()) > 0, "value": len(display),
         "criterion": "MaskDisplay 非空（空图标用 plot(NaN,NaN); 占位）"},
    ]
    if empty_placeholder:
        checks.append({"name": "empty_icon_placeholder", "passed": display.strip() == "plot(NaN,NaN);",
                       "value": display.strip(), "criterion": "无绘制操作且无端口时使用 plot(NaN,NaN); 占位"})
    return {"case": spec["meta"]["name"], "block": spec["meta"]["block"],
            "mask_display": display, "matlab": matlab,
            "stats": {"plots": n_plot, "texts": n_text, "input_ports": n_in_lbl, "output_ports": n_out_lbl,
                      "display_chars": len(display)},
            "options": {"frame": spec["frame"], "opaque": spec["opaque"], "apply_mask": spec["apply_mask"]},
            "checks": checks, "passed": all(c["passed"] for c in checks)}


def _base_spec():
    return {
        "meta": {"name": "selftest resistor icon", "block": "ResistorIcon"},
        "icon": {"frame": False, "opaque": False},
        "ports": {"inputs": ["V+"], "outputs": ["Iout"]},
        "draw": [
            {"op": "color", "value": "k"},
            {"op": "plot", "points": [[0.08, 0.5], [0.30, 0.5], [0.36, 0.68], [0.44, 0.34],
                                      [0.52, 0.68], [0.60, 0.36], [0.66, 0.5], [0.92, 0.5]]},
            {"op": "text", "at": [0.5, 0.2], "string": "R"},
        ],
    }


def run_selftest():
    out = []
    # 1) 正常图标：生成 + 校验
    res = analyze(_base_spec())
    md = res["mask_display"]
    ok = (res["passed"] and "color('black');" in md and "plot([0.08 0.3 " in md and
          "text(0.5,0.2,'R');" in md and "port_label('input',1,'V+');" in md and
          "port_label('output',1,'Iout');" in md and
          "set_param(blk, 'MaskDisplay', md);" in res["matlab"] and
          "set_param(blk, 'MaskIconFrame', 'off');" in res["matlab"])
    out.append({"name": "icon_generation_and_checks", "passed": bool(ok),
                "detail": "stats=%s checks=%s" % (res["stats"], [(c["name"], c["passed"]) for c in res["checks"]])})

    # 2) text 带 fontsize 必须报错并给出 fontsize 提示
    bad = _base_spec()
    bad["draw"][2]["fontsize"] = 12
    try:
        analyze(bad)
        c2, msg2 = False, ""
    except CaseError as exc:
        c2, msg2 = True, str(exc)
    out.append({"name": "text_fontsize_rejection", "passed": bool(c2 and "fontsize" in msg2 and "R2020b" in msg2),
                "detail": msg2})

    # 3) plot 带颜色参数必须报错并提示用 color()
    bad2 = _base_spec()
    bad2["draw"][1]["color"] = "k"
    try:
        analyze(bad2)
        c3, msg3 = False, ""
    except CaseError as exc:
        c3, msg3 = True, str(exc)
    out.append({"name": "plot_color_rejection", "passed": bool(c3 and "只接受数值" in msg3 and "color" in msg3.lower()),
                "detail": msg3})

    # 4) lint 负例
    bad_disp = ("color('k');\nplot([0 1],[0 1],'k');\nplot([0 1 2],[0 1]);\n"
                "text(0.5,0.5,'4','fontsize',12);\ntext(0.5,0.5,'电压回路');\n"
                "patch([0 1],[0 1],[1 1 1]);\nfoo(1);\n")
    issues = lint_mask_display(bad_disp)
    out.append({"name": "lint_negative_cases", "passed": len(issues) >= 6,
                "detail": "%d issues: %s" % (len(issues), " | ".join(issues)[:360])})

    # 5) 空图标占位
    empty = {"meta": {"name": "empty", "block": "EmptyIcon"}, "ports": {"inputs": [], "outputs": []}, "draw": []}
    re_ = analyze(empty)
    ph = next(c for c in re_["checks"] if c["name"] == "empty_icon_placeholder")
    out.append({"name": "empty_icon_placeholder", "passed": bool(re_["passed"] and ph["passed"]),
                "detail": repr(re_["mask_display"])})

    # 6) 文本单引号转义
    q = _base_spec()
    q["draw"][2]["string"] = "it's 4"
    rq = analyze(q)
    out.append({"name": "quote_escaping", "passed": "text(0.5,0.2,'it''s 4');" in rq["mask_display"] and rq["passed"],
                "detail": [l for l in rq["mask_display"].splitlines() if l.startswith("text")][0]})

    # 7) apply_mask 选项
    am = _base_spec()
    am["icon"] = {"frame": True, "opaque": True, "apply_mask": True}
    ram = analyze(am)
    okam = ("set_param(blk, 'Mask', 'on');" in ram["matlab"] and
            "set_param(blk, 'MaskIconFrame', 'on');" in ram["matlab"] and
            "set_param(blk, 'MaskIconOpaque', 'opaque');" in ram["matlab"] and ram["passed"])
    out.append({"name": "mask_options_emitted", "passed": bool(okam),
                "detail": ram["matlab"].splitlines()[-4:]})
    return {"selftest": True, "passed": all(c["passed"] for c in out), "cases": out}


def main(argv=None):
    ap = argparse.ArgumentParser(description="Simulink MaskDisplay 图标绘制生成器与语法校验")
    ap.add_argument("--case", help="绘图规格 JSON 路径")
    ap.add_argument("--out", help="结果 JSON 路径")
    ap.add_argument("--emit-m", help="输出 MATLAB 片段路径")
    ap.add_argument("--selftest", action="store_true", help="运行内置自检")
    args = ap.parse_args(argv)
    if args.selftest:
        res = run_selftest()
    else:
        if not args.case:
            ap.error("需要 --case 或 --selftest")
        try:
            raw = json.loads(Path(args.case).read_text(encoding="utf-8"))
            res = analyze(raw)
        except (OSError, ValueError) as exc:
            print("输入错误: %s" % exc, file=sys.stderr)
            return 2
        if args.emit_m:
            Path(args.emit_m).write_text(res["matlab"], encoding="utf-8")
            res["matlab_file"] = str(Path(args.emit_m).resolve())
    text = json.dumps(res, ensure_ascii=False, indent=2)
    if args.out:
        Path(args.out).write_text(text, encoding="utf-8")
        print("written: %s | passed=%s" % (args.out, res.get("passed")))
    else:
        print(text)
    return 0 if res.get("passed") else 1


if __name__ == "__main__":
    sys.exit(main())
