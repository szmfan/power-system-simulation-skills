---
name: simulink-mask-drawing
version: 1.1.0
display_name: Simulink 掩膜图标与单画布绘制
display_name_en: Simulink Mask Display Drawing
description: "用 JSON 绘图规格（ports + color/plot/text 操作序列）生成 Simulink 掩膜 MaskDisplay 文本与 set_param MATLAB 片段：坐标归一化 0~1 画电阻折线、导线、节点、文字与端口标签，并对生成的 MaskDisplay 做语法与 R2020b/R2025b 兼容性静态校验（plot 只接受数值、颜色须用完整名、text 仅 3 参数无 fontsize、禁用 patch 与非 ASCII 文本、空图标用 plot(NaN,NaN) 占位）。当用户需要 Simulink 子系统图标、mask 图标绘制、MaskDisplay 命令、论文电路图单画布绘制或 masked subsystem 封装时使用。Generates and lints Simulink MaskDisplay drawing commands (plot/text/color/port_label) for custom subsystem icons and single-canvas circuit illustrations."
description_zh: "用 JSON 绘图规格（ports + color/plot/text 操作序列）生成 Simulink 掩膜 MaskDisplay 文本与 set_param MATLAB 片段：坐标归一化 0~1 画电阻折线、导线、节点、文字与端口标签，并对生成的 MaskDisplay 做语法与 R2020b/R2025b 兼容性静态校验（plot 只接受数值、颜色须用完整名、text 仅 3 参数无 fontsize、禁用 patch 与非 ASCII 文本、空图标用 plot(NaN,NaN) 占位）。"
description_en: "Generates and lints Simulink MaskDisplay drawing commands (color/plot/text/port_label) from a JSON drawing spec, producing a ready-to-run set_param MATLAB snippet for custom subsystem icons and single-canvas circuit illustrations (R2020b/R2025b-compatible rules)."
category: simulink-simulation
tags: [Simulink, MaskDisplay, 掩膜图标, 子系统封装, 电路图绘制, R2025b, R2020b, set_param, Simulink仿真]
author: szmfan
agent_created: true
---

# Simulink 掩膜图标与单画布绘制（simulink-mask-drawing）

## 用途

把"子系统图标/单画布电路图"写成结构化 JSON（归一化坐标 0~1 的折线、文字、颜色、端口标签），生成：

1. `mask_display`：可直接给 `set_param(blk,'MaskDisplay',...)` 的 MaskDisplay 多行文本；
2. `matlab`：完整片段（`sprintf('%s\n', ...)` 拼装 → `set_param MaskDisplay / MaskIconFrame / MaskIconOpaque`，可选 `Mask='on'` → `MASK_DISPLAY_OK`）；
3. 静态校验结果 `checks`：语法格式 + R2020b/R2025b 兼容性（实测规则，见下）。

适用于"无端口块 + mask 全绘制"的论文插图级电路图（一个 masked subsystem 的图标内画导线、锯齿电阻、表块、箭头、节点圆点、端口胶囊），也适用于普通子系统图标（端口标签 + 少量线条/文字）。

## 适用场景

**适合：**
- 给 masked subsystem 设计图标（如电阻、电感、变流器、控制环节的示意画法）；
- 单画布绘制电路图（电压/电流回路示意图）作为块图标，直接导出 PNG 用于论文插图；
- 需要批量生成/审阅 `MaskDisplay` 命令（避免手写 `plot`/`text` 踩旧版限制）。

**不适合：**
- 需要随参数动态变化的自定义图标（本技能是静态绘图规格；动态图标需写 `MaskDisplay` 的 `if/else` 或 `MaskDrawing` 回调）；
- 真实可运行的电气拓扑建模（Simscape 物理网络）或复杂矢量图（建议用外部绘图工具导出图片再用 `image()` 命令）；
- 追求任意字体/字号：mask `text` 没有字号参数（R2020b/R2025b 均如此），字号只能通过块级 `FontSize` 统一设置。

## 输入输出

### 输入（绘图规格 JSON）

| 字段 | 类型 | 必填 | 说明 |
|---|---|---|---|
| `meta.name` | string | 否 | 规格名 |
| `meta.block` | string | 是 | 被设置的块路径（`model/Block` 或 `Block`，段为标识符）；实际使用改成真实块路径 |
| `icon.frame` | bool | 否（false） | `MaskIconFrame`：`on`/`off`（不画默认外框） |
| `icon.opaque` | bool | 否（false） | `MaskIconOpaque`：`true→opaque`，`false→transparent` |
| `icon.apply_mask` | bool | 否（false） | 是否在片段中输出 `set_param(blk,'Mask','on')` |
| `ports.inputs[]` / `ports.outputs[]` | string[] | 否 | 端口标签（≤8 个/侧，非空 ≤60 字符，不含 `\n ; %`）；自动生成 `port_label('input'|'output', i, 'label')`，序号从 1 连续 |
| `draw[].op` | string | 是 | `color` / `plot` / `text`（见下） |
| `draw[].value`（color） | string | color 时 | 单字母颜色：`k/r/g/b/c/m/y/w`，生成时映射为完整名（`black/red/green/blue/cyan/magenta/yellow/white`） |
| `draw[].points`（plot） | `[[x,y],…]` | plot 时 | ≥2 个点，数字，归一化坐标 0~1（折线） |
| `draw[].at` / `draw[].string`（text） | `[x,y]` / string | text 时 | 文字左下基线位置与 ASCII 文本（≤60 字符，`'` 自动转义） |

**不接受的多余键**：`text` 带 `fontsize`、`plot` 带 `color/style/linewidth` 等 → 直接报输入错误并给出原因提示（lint 文案保留「R2020b 的 text 不接受 fontsize」以对应历史规则）。

### 输出（结果 JSON）

| 字段 | 说明 |
|---|---|
| `mask_display` | 生成的 MaskDisplay 文本（每行一条命令，`;` 结尾） |
| `matlab` | 完整 MATLAB 片段（可直接运行或粘贴到建模脚本） |
| `stats` | `plots, texts, input_ports, output_ports, display_chars` |
| `options` | `frame, opaque, apply_mask` |
| `checks[]` | `display_syntax_lint`、`port_labels_match`、`display_non_empty`（空图标另加 `empty_icon_placeholder`） |
| `passed` | 全部 `checks` 通过 |

## 参数配置

| 配置项 | 位置 | 默认值 | 说明 |
|---|---|---|---|
| `--case` / `--out` | CLI | — | 规格 JSON / 结果 JSON |
| `--emit-m <path>` | CLI | — | 把 MATLAB 片段单独写盘（结果 JSON 记录 `matlab_file`） |
| `--selftest` | CLI | — | 内置自检（7 项） |
| `icon.frame` | 算例 | false | 是否保留 Simulink 默认图标外框（论文插图一般关掉） |
| `icon.opaque` | 算例 | false | 图标是否不透明（遮挡底下的线） |
| `icon.apply_mask` | 算例 | false | 块尚未打开掩膜时置 true，片段会追加 `set_param(blk,'Mask','on')` |

## 工作流程

1. 校验规格（块路径、端口标签、绘制操作与键白名单、数值合法性）；非法输入退出码 2。
2. 逐操作生成命令：`color('完整颜色名');`、`plot([x…],[y…]);`、`text(x,y,'str');`，再按端口生成 `port_label(...)`；无操作无端口时用 `plot(NaN,NaN);` 占位。
3. 拼接 `mask_display`（换行分隔）与 `matlab` 片段（每个命令作为 `sprintf('%s\n', ...)` 的一个参数，单引号加倍转义）。
4. 对 `mask_display` 运行 lint（R2020b/R2025b 规则）与端口计数，输出 `checks`。
5. 退出码 0 通过 / 1 校验失败 / 2 输入错误。

```bash
python scripts/mask_drawing.py --case templates/case_voltage_loop_icon.json --out result.json --emit-m mask.m
```

## 验证方式

1. **内置自检**（`python scripts/mask_drawing.py --selftest`，7 项全过）：

   | 自检项 | 判据 |
   |---|---|
   | `icon_generation_and_checks` | 电阻图标生成含 `color('black');`、`plot([0.08 0.3 …`、`text(0.5,0.2,'R');`、`port_label('input',1,'V+');`、`port_label('output',1,'Iout');`、`set_param(blk, 'MaskDisplay', md);`、`MaskIconFrame 'off'`，checks 全过 |
   | `text_fontsize_rejection` | `text` 带 `fontsize` → 报错并提示 "R2020b 的 text 不接受 fontsize" |
   | `plot_color_rejection` | `plot` 带 `color` → 报错并提示改用单独的 color 操作 |
   | `lint_negative_cases` | 7 行负例（单字母颜色、plot 带 `'k'`、坐标长度不等、fontsize、中文文字、patch、未知命令）→ 报 ≥6 条 |
   | `empty_icon_placeholder` | 空图标 → `plot(NaN,NaN);` |
   | `quote_escaping` | `it's 4` → `text(0.5,0.2,'it''s 4');` |
   | `mask_options_emitted` | frame/opaque/apply_mask 三选项分别输出 `MaskIconFrame 'on'`、`MaskIconOpaque 'opaque'`、`Mask 'on'` |

2. **模板（`templates/case_voltage_loop_icon.json`）**：3 条 plot（电阻锯齿 8 点、下导线、引线）、1 条 text（`R`）、2 入 1 出端口标签；`display_chars=273`，3 项 checks 全过。
3. **实机验证（默认 MATLAB R2025b，`C:\Program Files\MATLAB\R2025b\bin\matlab.exe`；同时与 R2020b `D:\Matlab 2020b\bin\matlab.exe` 复测，生成片段真实应用到子系统并导出 PNG）**：R2025b 日志为 `MATLAB 25.2.0.2998904 (R2025b)` 与 `MASK_DISPLAY_OK`，无警告；PNG 中可见电阻锯齿折线、上下导线、`R` 标注及 `U+`/`Iout` 端口标签。实测发现并已固化进 lint/生成器的约束：
   - `color('k')` 单字母在 R2020b 报 "Invalid argument passed to the 'color' drawing command"，须用完整颜色名；
   - mask 内中文/非 ASCII 文本渲染为 `???`；
   - `text` 追加 `fontsize` 会整条不渲染；
   - `text` 为左对齐、过长会向右裁剪（保持短标签、x ≤ 0.8）；
   - `port_label` 序号超出子系统实际端口数会告警。
4. 公式/坐标/命令语法与实测记录详见 `references/verification.md`。

## 依赖

- Python 3.8+；仅标准库（`argparse, json, math, re, sys, pathlib`）。不调用 MATLAB；生成的片段可交给任何 R2016b+ 的 MATLAB/Simulink（规则按 R2025b 与 R2020b 实测校准）。

## 常见陷阱

- **颜色写单字母**：JSON 里可以写 `"k"`（生成器会转成 `'black'`），但不要手写 `color('k')` 直接贴进 MATLAB——会告警并让图标空白。
- **掩膜里写中文**：R2020b 渲染为 `???`（R2025b 同样按 ASCII-only 校验），请用英文/符号；中文说明放到块外或论文图注。
- **`text` 想调字号**：不支持；字号只能通过 `set_param(blk,'FontSize',N)` 统一控制块名与标签字号（会影响图标内全部文字）。
- **`plot` 传颜色/线宽**：MaskDisplay 的 `plot` 只认数值参数；颜色用 `color('black')` 单独命令，且颜色状态会延续到后续 `plot/text`。
- **端口标签与实际端口数不一致**：`port_label` 序号超过块的输入/输出端口数会告警并可能不显示；请确保 `ports` 与子系统端口数一致。
- **`patch` 会显示 `???`**：闭合多边形请用 `plot` 首尾同点（如五边形绕一圈回到起点）。
- **单画布坐标范围**：图标可见区域约 `x∈[0,1]`、`y∈[0,1]`（原点在左下角）；端口标签会自动贴边，画线时给左右两端留 0.06~0.08 的边距避免压住标签。

## 目录结构

```
simulink-mask-drawing/
├── SKILL.md
├── references/verification.md      MaskDisplay 命令语法、R2025b/R2020b 实测记录与判据
├── scripts/mask_drawing.py         绘图规格 → MaskDisplay/MATLAB 片段 + lint + 自检
└── templates/case_voltage_loop_icon.json   电压测量回路电阻图标模板（R2025b/R2020b 实跑通过）
```
