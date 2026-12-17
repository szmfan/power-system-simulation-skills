#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""仓库级校验：skill 规范一致性 + 依赖检查 + 模板算例烟雾测试。

检查项:
  1. 目录结构: skills/<name>/{SKILL.md, references/verification.md, scripts/*.py, templates/*.json}
  2. SKILL.md frontmatter: 必需字段齐全、name 与目录同名、version 为 x.y.z、tags 非空
  3. SKILL.md 正文: 必需章节（用途/适用场景/输入输出/参数配置/验证方式/依赖）齐全
  4. SKILL.md 中引用的 references/ templates/ 文件必须存在
  5. 脚本依赖: 仅标准库；语法兼容 Python 3.8；提供 --case 与 --selftest
  6. 运行每个 skill 的 --selftest，要求退出码 0 且 JSON passed=true
  7. 用每个 templates/*.json 跑了对应脚本，要求退出码 0 且 JSON passed=true

用法:
    python scripts/validate_repo.py            # 全量校验
    python scripts/validate_repo.py --no-run   # 仅静态检查
"""
import argparse
import ast
import json
import re
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SKILLS_DIR = ROOT / "skills"

REQUIRED_FM = ["name", "version", "display_name", "display_name_en", "description",
               "description_zh", "description_en", "category", "tags", "author", "agent_created"]
REQUIRED_SECTIONS = [
    ("用途", r"^##\s+(?:\d+[\.、]\s*)?用途"),
    ("适用场景", r"^##\s+(?:\d+[\.、]\s*)?适用场景"),
    ("输入输出", r"^##\s+(?:\d+[\.、]\s*)?输入输出"),
    ("参数配置", r"^##\s+(?:\d+[\.、]\s*)?参数配置"),
    ("验证方式", r"^##\s+(?:\d+[\.、]\s*)?验证方式"),
    ("依赖", r"^##\s+(?:\d+[\.、]\s*)?(依赖|运行)"),
]
TEMPLATE_TO_SCRIPT = {
    "power-flow-analysis": "power_flow.py",
    "short-circuit-analysis": "short_circuit.py",
    "transient-stability-analysis": "transient_stability.py",
    "renewable-grid-integration": "renewable_integration.py",
    "load-modeling": "load_modeling.py",
    "simulink-headless-modeling": "simulink_modeling.py",
    "simulink-mask-drawing": "mask_drawing.py",
    "simulink-model-verification": "model_verification.py",
}


def parse_frontmatter(text):
    if not text.startswith("---"):
        return None, text
    end = text.find("\n---", 3)
    if end < 0:
        return None, text
    block = text[3:end].strip("\n")
    body = text[end + 4:]
    data, cur_list = {}, None
    for line in block.splitlines():
        if not line.strip() or line.strip().startswith("#"):
            continue
        if line.startswith(("  -", "- ")) and cur_list:
            data[cur_list].append(line.split("-", 1)[1].strip().strip('"').strip("'"))
            continue
        m = re.match(r"^([A-Za-z_][A-Za-z0-9_]*):\s*(.*)$", line)
        if not m:
            continue
        key, val = m.group(1), m.group(2).strip()
        cur_list = None
        if val == "":
            data[key] = []
            cur_list = key
        elif val.startswith("[") and val.endswith("]"):
            data[key] = [x.strip().strip('"').strip("'") for x in val[1:-1].split(",") if x.strip()]
        else:
            data[key] = val.strip('"').strip("'")
    return data, body


def static_check_script(path):
    errs = []
    src = path.read_text(encoding="utf-8")
    try:
        tree = ast.parse(src, filename=str(path), feature_version=(3, 8))
    except SyntaxError as exc:
        return ["%s: 不兼容 Python 3.8 语法: %s" % (path.name, exc)]
    stdlib = set(getattr(sys, "stdlib_module_names", set()))
    allowed_local = {p.stem for p in path.parent.glob("*.py")}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if top not in stdlib and top not in allowed_local:
                    errs.append("%s: 非标准库依赖 %s" % (path.name, top))
        elif isinstance(node, ast.ImportFrom):
            if node.level == 0 and node.module:
                top = node.module.split(".")[0]
                if top not in stdlib and top not in allowed_local:
                    errs.append("%s: 非标准库依赖 %s" % (path.name, top))
    for flag in ("--selftest", "--case"):
        if flag not in src:
            errs.append("%s: 缺少命令行参数 %s" % (path.name, flag))
    return errs


def run_json(cmd, cwd):
    proc = subprocess.run([sys.executable] + cmd, cwd=str(cwd), capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=600)
    out = proc.stdout.strip()
    data = None
    try:
        data = json.loads(out)
    except (ValueError, TypeError):
        pass
    return proc.returncode, data, out, proc.stderr.strip()


def validate_skill(skill_dir, run_tests=True):
    errors, warnings, notes = [], [], []
    name = skill_dir.name
    skill_md = skill_dir / "SKILL.md"
    if not skill_md.exists():
        return {"name": name, "ok": False, "errors": ["缺少 SKILL.md"], "warnings": [], "notes": []}
    text = skill_md.read_text(encoding="utf-8")
    fm, body = parse_frontmatter(text)
    if fm is None:
        errors.append("SKILL.md 缺少 YAML frontmatter")
    else:
        for key in REQUIRED_FM:
            if key not in fm or fm[key] in ("", [], None):
                errors.append("frontmatter 缺少字段: %s" % key)
        if fm.get("name") != name:
            errors.append("frontmatter name (%r) 与目录名不一致" % fm.get("name"))
        if not re.match(r"^\d+\.\d+\.\d+$", str(fm.get("version", ""))):
            errors.append("version 需为 x.y.z: %r" % fm.get("version"))
        if str(fm.get("agent_created", "")).lower() != "true":
            errors.append("agent_created 应为 true")
        if not isinstance(fm.get("tags"), list) or len(fm.get("tags", [])) < 3:
            errors.append("tags 至少需要 3 个")
    checks = []
    for label, pattern in REQUIRED_SECTIONS:
        ok = re.search(pattern, body, flags=re.M) is not None
        checks.append((label, ok))
        if not ok:
            errors.append("SKILL.md 缺少章节: %s" % label)
    for ref in sorted(set(re.findall(r"(?:references|templates|scripts)/[A-Za-z0-9_\-./]+\.(?:md|json|py)", body))):
        if not (skill_dir / ref).exists():
            errors.append("SKILL.md 引用了不存在的文件: %s" % ref)
    ref_md = skill_dir / "references" / "verification.md"
    if not ref_md.exists():
        errors.append("缺少 references/verification.md")
    scripts = sorted((skill_dir / "scripts").glob("*.py"))
    if not scripts:
        errors.append("scripts/ 下没有脚本")
    for sp in scripts:
        errors.extend(static_check_script(sp))
    templates = sorted((skill_dir / "templates").glob("*.json"))
    if not templates:
        errors.append("templates/ 下没有算例模板")
    for tp in templates:
        try:
            json.loads(tp.read_text(encoding="utf-8"))
        except ValueError as exc:
            errors.append("模板不是合法 JSON: %s (%s)" % (tp.name, exc))

    if run_tests:
        for sp in scripts:
            rc, data, out, err = run_json([str(sp), "--selftest"], cwd=skill_dir)
            ok = rc == 0 and isinstance(data, dict) and data.get("passed") is True
            notes.append("selftest %s: %s" % (sp.name, "PASS" if ok else "FAIL"))
            if not ok:
                errors.append("selftest 失败: %s\nstdout: %s\nstderr: %s" % (sp.name, out[:1500], err[:800]))
        script_name = TEMPLATE_TO_SCRIPT.get(name)
        script = skill_dir / "scripts" / script_name if script_name else (scripts[0] if scripts else None)
        if script is not None and script.exists():
            for tp in templates:
                with tempfile.TemporaryDirectory() as td:
                    out_file = Path(td) / "out.json"
                    rc, data, out, err = run_json([str(script), "--case", str(tp), "--out", str(out_file)], cwd=skill_dir)
                    if out_file.exists():
                        try:
                            data = json.loads(out_file.read_text(encoding="utf-8"))
                        except ValueError:
                            data = None
                    ok = rc == 0 and isinstance(data, dict) and data.get("passed") is True
                    notes.append("template %s: %s" % (tp.name, "PASS" if ok else "FAIL"))
                    if not ok:
                        errors.append("模板跑测失败: %s (rc=%d)\nstdout: %s\nstderr: %s" % (
                            tp.name, rc, out[:1200], err[:800]))
    return {"name": name, "ok": all(e == "" for e in errors) and not errors,
            "errors": errors, "warnings": warnings, "notes": notes}


def main(argv=None):
    ap = argparse.ArgumentParser(description="仓库级 skill 规范校验")
    ap.add_argument("--no-run", action="store_true", help="跳过运行测试")
    ap.add_argument("--json", action="store_true", help="以 JSON 输出结果")
    args = ap.parse_args(argv)
    if not SKILLS_DIR.exists():
        print("找不到 skills/ 目录", file=sys.stderr)
        return 2
    skill_dirs = sorted(p for p in SKILLS_DIR.iterdir() if p.is_dir() and not p.name.startswith("."))
    results = [validate_skill(d, run_tests=not args.no_run) for d in skill_dirs]
    if args.json:
        print(json.dumps({"root": str(ROOT), "skills": results,
                          "passed": all(r["ok"] for r in results)}, ensure_ascii=False, indent=2))
    else:
        print("=" * 72)
        print("Skill repository validation @ %s" % ROOT)
        print("=" * 72)
        for r in results:
            print("[%s] %s" % ("PASS" if r["ok"] else "FAIL", r["name"]))
            for n in r["notes"]:
                print("    - %s" % n)
            for e in r["errors"]:
                print("    ! %s" % e)
        print("-" * 72)
        print("TOTAL: %d skills, %d passed, %d failed" % (
            len(results), sum(1 for r in results if r["ok"]), sum(1 for r in results if not r["ok"])))
    return 0 if all(r["ok"] for r in results) else 1


if __name__ == "__main__":
    sys.exit(main())
