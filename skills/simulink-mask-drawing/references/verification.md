# simulink-mask-drawing 验证说明

## 1. MaskDisplay 命令生成规则

| JSON 操作 | 生成的 MaskDisplay 命令 | 说明 |
|---|---|---|
| `{"op":"color","value":"k"}` | `color('black');` | JSON 用单字母简写（k/r/g/b/c/m/y/w），**生成完整颜色名**（见 §4 实测） |
| `{"op":"plot","points":[[x,y],…]}` | `plot([x1 x2 …],[y1 y2 …]);` | 折线；点数 ≥2；坐标归一化到图标框 0~1 |
| `{"op":"text","at":[x,y],"string":"R"}` | `text(x,y,'R');` | 仅 3 个参数；`'` 转义为 `''`；**只允许 ASCII**（非 ASCII 在 R2020b 渲染为 `???`，R2025b 同样按 ASCII-only 校验） |
| `ports.inputs[i]` | `port_label('input',i,'label');` | 序号从 1 连续；数量须与子系统实际输入端口数一致 |
| `ports.outputs[i]` | `port_label('output',i,'label');` | 同上 |
| 无任何操作与端口 | `plot(NaN,NaN);` | 占位，避免空 MaskDisplay 告警 |

生成的 MATLAB 片段：

```matlab
blk = '<meta.block>';
md = sprintf('%s\n', 'color(''black'');', 'plot([...],[...]);', 'text(...);', 'port_label(...);');
set_param(blk, 'MaskDisplay', md);
set_param(blk, 'MaskIconFrame', 'off'|'on');
set_param(blk, 'MaskIconOpaque', 'opaque'|'transparent');
set_param(blk, 'Mask', 'on');        % 仅 icon.apply_mask=true 时输出
disp('MASK_DISPLAY_OK');
```

## 2. 静态校验判据

| check / 解析规则 | 判据 |
|---|---|
| 解析期（退出码 2） | `meta.block` 为合法块路径（`model/Block` 或 `Block`）；端口 ≤8 个、标签非空 ≤60 字符且不含 `\n ; %`；`draw[].op ∈ {color, plot, text}`；`text` 出现 `fontsize` 等额外键报错并提示 R2020b 限制；`plot` 出现 `color/style` 等键报错并提示用单独 `color` 操作；`plot.points` ≥2 个 `[x,y]` 数字 |
| `display_syntax_lint` | 逐行匹配：`color('black')` 式完整颜色名；`plot([x…],[y…]);` 纯数值且两数组等长 ≥2；`text(x,y,'str');` 恰 3 参数、无 `fontsize`、串为 ASCII；`port_label('input'|'output',i,'label');` 序号从 1 连续；无 `patch(`；无未知命令 |
| `port_labels_match` | 生成 `port_label` 数量 = `ports` 声明数量（空图标例外：均为 0） |
| `display_non_empty` | MaskDisplay 非空 |
| `empty_icon_placeholder`（仅空图标） | MaskDisplay 恰为 `plot(NaN,NaN);` |

## 3. 自检（`python scripts/mask_drawing.py --selftest`）

| 自检项 | 判据 | 结果 |
|---|---|---|
| `icon_generation_and_checks` | 电阻图标（1 入 1 出 + zigzag + text `R`）生成含 `color('black');`、`plot([0.08 0.3 …`、`text(0.5,0.2,'R');`、两个 `port_label`、`set_param(...MaskDisplay...)`、`MaskIconFrame 'off'` | 通过 |
| `text_fontsize_rejection` | `text` 操作带 `fontsize` 键 → 报错且提示 "R2020b 的 text 不接受 fontsize" | 通过 |
| `plot_color_rejection` | `plot` 操作带 `color` 键 → 报错且提示改用 `color` 操作 | 通过 |
| `lint_negative_cases` | 负例 7 行（单字母颜色、plot 带 `'k'`、坐标长度不等、fontsize、中文文字、patch、未知命令）→ 报 ≥6 条 | 6 条 |
| `empty_icon_placeholder` | 无绘制无端口 → `plot(NaN,NaN);` | 通过 |
| `quote_escaping` | 文本 `it's 4` → `text(0.5,0.2,'it''s 4');` | 通过 |
| `mask_options_emitted` | `frame=true, opaque=true, apply_mask=true` → 输出对应三条 `set_param` | 通过 |

## 4. 实机实测记录（R2020b 首次，R2025b 默认复测）

> **版本口径（2026-12-17 更新）**：本机默认 MATLAB 已改为 **R2025b**（`C:\Program Files\MATLAB\R2025b\bin\matlab.exe`，`MATLAB 25.2.0.2998904 (R2025b)`）。用同一份生成片段与模板在 R2025b 下复测：日志仅 `MATLAB 25.2.0.2998904 (R2025b)` 与 `MASK_DISPLAY_OK`，无警告；导出的 `icon.png` 可见锯齿电阻折线、上下导线、`R` 标注与 `U+`/`Iout` 端口标签（与 R2020b 结果一致），未出现新的不兼容现象。下表约束来自 R2020b 实测，R2025b 下 lint 仍按同一套保守规则校验，以保持两版本通用。

在 `D:\Matlab 2020b\bin\matlab.exe -batch`（R2020b）下：新建模型 → `add_block('simulink/Ports & Subsystems/Subsystem', [mdl '/VoltageLoop'])` → 运行本技能生成的 set_param 片段 → `save_system` → `print -dpng` 导出图标 PNG。日志出现 `MASK_DISPLAY_OK`，并观察到以下真实约束（均已固化进生成器/lint）：

| # | 实测现象 | 结论 / 处理 |
|---|---|---|
| 1 | `color('k');` → 警告 `Invalid argument passed to the 'color' drawing command ... The color must be specified as the name of a supported color`，后续图标几乎空白 | `color` 必须写完整颜色名（`'black'` 等）；生成器把单字母映射为完整名，lint 拒绝单字母 |
| 2 | `text(0.5,0.14,'电压回路');` → PNG 中显示 `???` | R2020b 掩膜内非 ASCII 文本无法渲染；生成器在 lint 阶段拒绝并提示用英文/外部标注 |
| 3 | `text` 追加第 4 个参数 `'fontsize',12`（已知 R2020b 限制）→ 整条 text 不渲染并告警 | `text` 只允许 3 参数；字号只能靠块级 `FontSize` |
| 4 | text 过长（`Voltage Loop` 从左对齐点向右超出图标宽度）→ 右侧被裁剪 | 掩膜 `text` 左对齐、坐标是左下基线；短标签放在 x ≤ 0.8，或者分两行短词 |
| 5 | `port_label('input',2,'U-')` 但子系统只有 1 个输入 → 告警 "Port number 2 ... exceeds the number of input ports" | 端口标签数量/序号必须与子系统实际端口数一致（生成器按 `ports` 顺序编号，校验只查一致性；实际端口数由建模侧保证） |
| 6 | `plot` 带 `'k'` 颜色参数 → `Invalid arguments passed to 'plot' drawing command` | `plot` 只接受数值；颜色用单独 `color` 命令 |

按修正后的模板（`case_voltage_loop_icon.json`，端口标签 `U+`/`U-`/`Iout`、图标内仅 1 条 ASCII 短标签 `R`）在 R2020b 上实跑（测试模型用 1 入 1 出的子系统与 `U+`/`Iout` 对应）：MATLAB 日志仅 `MASK_DISPLAY_OK`，无警告；导出的 PNG（160 dpi）可见锯齿电阻折线、上下导线、`R` 标注与 `U+`、`Iout` 端口标签，`mask_test.slx` 已保存。此前版本在图标底部加 `U-I` / `Voltage Loop` 文字时出现过底部文字被裁剪的渲染，最终模板已去掉底部文字，只保留 `R` 与端口标签。

说明：脚本本身只生成文本与做静态校验（不调用 MATLAB）；上表是生成片段 + 模板在 R2020b 上的实测证据，并于 2026-12-17 在 R2025b 上复测通过；换 MATLAB 版本或含中文/长标签时请以实机 PNG 为准。

## 5. 模板输入摘要（`templates/case_voltage_loop_icon.json`）

- `meta.block = "my_model/VoltageLoop"`（使用前改成真实块路径）；
- 3 条 `plot`（电阻折线 8 点、下导线 2 点、引线 2 点）、1 条 `text`（`R`，位置 `(0.62, 0.62)`）、2 个输入标签（`U+`、`U-`）、1 个输出标签（`Iout`）；
- 生成结果：`display_chars = 273`，`plots=3, texts=1, input_ports=2, output_ports=1`，`passed = true`。
