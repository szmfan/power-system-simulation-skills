# 仓库规范（CONVENTIONS）

本仓库所有技能遵循同一套命名、格式、算例与验证约定。`scripts/validate_repo.py` 是本规范的执行入口。

## 1. 命名

| 对象 | 规则 | 示例 |
|---|---|---|
| 技能目录 | 小写 `kebab-case`，动词/名词短语，与 `SKILL.md` 的 `name` 完全一致 | `power-flow-analysis`、`short-circuit-analysis` |
| 主脚本 | `skills/<name>/scripts/<snake_case>.py`，与 `TEMPLATE_TO_SCRIPT` 映射一致 | `power_flow.py`、`short_circuit.py` |
| 模板算例 | `skills/<name>/templates/case_<场景>.json` | `case_9bus.json`、`case_3bus_fault.json` |
| 参考文档 | 固定 `references/verification.md` | — |
| 结果字段 | 小写下划线；物理量带单位后缀 `_mw/_mvar/_pu/_ka/_s/_deg/_pct` | `ikss_ka`、`max_angle_diff_deg` |

## 2. SKILL.md 格式

### 2.1 frontmatter（必需字段，缺一即校验失败）

```yaml
---
name: power-flow-analysis            # 与目录同名
version: 1.0.0                       # x.y.z
display_name: 电力系统潮流计算        # 中文短名
display_name_en: Power Flow Analysis # 英文短名
description: "..."                   # 中英混合触发描述（英文/中文触发词都给，便于检索）
description_zh: "..."                # 中文描述
description_en: "..."                # 英文描述
category: power-simulation           # power-simulation（电力计算类）或 simulink-simulation（Simulink 仿真类）
tags: [潮流计算, Newton-Raphson, ...]  # 至少 3 个
author: szmfan
agent_created: true
---
```

### 2.2 正文必备章节（二级标题，按序）

| 章节 | 内容要求 |
|---|---|
| `## 用途` | 2~4 句话说明解决什么问题、输出什么、求解方法一句话 |
| `## 适用场景` | 分 "适合 / 不适合" 两栏，不适合项写出应改用的技能或工具 |
| `## 输入输出` | 输入算例 JSON 字段表（字段/类型/单位/必填/说明）+ 输出结果字段表 |
| `## 参数配置` | CLI 参数与算例内配置项的默认值、单位、作用 |
| `## 工作流程` | 编号步骤 + 至少一条可复制运行的命令 |
| `## 验证方式` | ① `--selftest` 自检项表格（判据 + 当前结果）② 结果 `checks` 判据 ③ 模板参考数值 ④ 指向 `references/verification.md` |
| `## 依赖` | 明确 "Python 3.8+；仅标准库" 及模块列表 |
| `## 常见陷阱` | 3~6 条实际使用中最易错的点 |
| `## 目录结构` | 该技能的文件树 |

正文中引用的 `references/...`、`templates/...`、`scripts/...` 路径必须真实存在。

## 3. 参考文档 `references/verification.md`

每个技能必须有一份，写明：

1. 模型核心方程（可直接对照代码）；
2. 解析基准或独立校验算例的推导与期望数值；
3. 模板算例的参考结果（表格）；
4. 每个 `checks` 项的判据与容差；
5. 已验证的边界情形。

## 4. 算例 JSON 公共约定

- UTF-8、无注释（说明放 `meta.notes`）；顶层 `meta` 必有 `name`（可选 `base_mva`、`frequency_hz`、`model`、`notes`）。
- 基准容量默认 100 MVA（配电馈线类默认 10 MVA，在各自 SKILL.md 注明）；阻抗为标幺值 `*_pu`（潮流/稳定类，系统基准）。
- 母线公共字段：`id`（唯一，int/string）、`type`（`slack/pv/pq`）、`vm_pu`、`va_deg`、`pd_mw`、`qd_mvar`、`gen_mw`、`gen_mvar`。
- 支路公共字段：`from`、`to`、`r_pu`、`x_pu`、`b_pu`（**总**充电电纳）、`tap`（from 侧变比，默认 1.0）、`rating_mva`（可选）。
- 一个算例中恰有一个 `slack`；非平衡母线默认 `pq`。
- 潮流类算例（`power-flow-analysis`）的 `buses/branches` 字段与 `transient-stability-analysis` 的 `classical` 模型兼容，可直接复用网络数据。
- Simulink 类技能使用各自的专用规格（模型规格 / 绘图规格 / 校验算例），字段在各自 SKILL.md 的"输入输出"中定义；`templates/` 下可附带配套数据文件（如 `.csv`），但每个技能必须至少有 1 个 `templates/*.json` 模板入口，模板内相对路径按模板 JSON 所在目录解析。
- 非法输入统一抛 `CaseError` 并以退出码 2 结束，不输出半成品结果。

## 5. 脚本与命令行约定

- 单文件脚本，位于 `skills/<name>/scripts/`，**只允许标准库 import**（校验器用 AST 检查，白名单为 Python 标准库模块名）。
- Simulink 类技能允许用 `subprocess` 调用本机 `matlab -batch` 作为**可选**后端（如 `--run-matlab`），但不得把它作为离线校验的前提：没有 MATLAB 时脚本仍须给出准确的静态校验结果（`executed=false`，不谎称已实机验证）。
- 语法须兼容 **Python 3.8**（校验器用 `ast.parse(feature_version=(3, 8))` 检查）；不使用 `match`、`X | Y` 类型联合语法等 3.10+ 特性。
- 必须支持：
  - `--case <path>`：读取算例；
  - `--out <path>`：写出结果 JSON（缺省打印到 stdout）；
  - `--selftest`：内置自检，输出 `{"selftest": true, "passed": bool, "cases": [...]}`，退出码 0/1。
- 可选参数：`--mode`（子问题选择）、`--cct`/`--traj-csv` 等技能特有开关，须在 SKILL.md 参数表列出。
- 退出码：`0` 通过 / `1` 校验判据未通过或计算未收敛 / `2` 输入数据错误。
- 结果 JSON 统一字段：
  - `passed`（bool）：所有 `checks` 通过；
  - `checks`：`[{name, passed, value, criterion}]`；
  - 顶层 `case`（算例名）；技能特有结果字段按各自 SKILL.md 输出表。
- 不得打印敏感信息；除 `--out` 外不写文件（`--traj-csv` 是显式可选输出）。

## 6. 验证要求（新增/修改技能必须全部满足）

1. `python scripts/<name>.py --selftest` 退出码 0 且 `passed=true`；
2. 自检至少包含：**一个解析解/独立一致性基准** + **一个边界或分类行为测试**；
3. 每个 `templates/*.json` 能被对应脚本跑通（退出码 0、`passed=true`），且其关键结果写进 `SKILL.md` 验证表与 `references/verification.md`；
4. `python scripts/validate_repo.py` 全量 `PASS`（静态规范 + 依赖 + 自检 + 模板）。

## 7. 版本与变更记录

- 新增技能或修改判据/模板基准 → `CHANGELOG.md` 新增一条（Added / Changed / Fixed）。
- `version` 遵循语义化版本：破坏算例字段兼容性升主版本，新增功能升次版本，修正文档/判据升修订号。
