# Changelog

## [1.1.1] - 2026-12-17

### Changed

- 默认 MATLAB 版本改为 **R2025b**（`C://Program Files\MATLAB\R2025b\bin\matlab.exe`，`25.2.0.2998904`），R2020b 保留为兼容版本；`simulink-headless-modeling` 的 `find_matlab` 默认探测顺序改为：`--matlab-exe` → `MATLAB_EXE` → `PATH` → `C:/Program Files/MATLAB/*`（版本号倒序取最新）→ `D:/Matlab 2020b`。
- 三个 Simulink 技能的 `SKILL.md`、`references/verification.md`、模板说明统一改为「R2025b 默认 + R2020b 兼容」口径（版本号升至 1.1.0）；`README.md`、`docs/simulink-ecosystem.md` 同步更新。
- 修正 `simulink-mask-drawing` 文档中模板 `display_chars` 记录：272 → 273。

### Verified

- `simulink-headless-modeling / case_rc_step.json` 在 R2025b 实跑：`executed=true, passed=true`（10/10 checks），终值 0.499997、超调 0.0001%、上升 0.55081 s、调节 1.02741 s，与 R2020b 结果到小数点后 5 位一致。
- `simulink-mask-drawing / case_voltage_loop_icon.json` 在 R2025b 实机应用生成的 MaskDisplay 并导出 PNG：日志 `MATLAB 25.2.0.2998904 (R2025b)`、`MASK_DISPLAY_OK`，无警告，图标与 R2020b 一致。
- `scripts/validate_repo.py` 在更新后离线校验仍 8/8 PASS。

## [1.1.0] - 2026-12-17

### Added

- 新增 3 个 Simulink 仿真技能（均含 `SKILL.md`、`references/verification.md`、纯标准库脚本、模板；`category: simulink-simulation`；面向 R2020b、无 MATLAB MCP Server 的场景，MATLAB 仅作可选实跑后端）：
  - `simulink-headless-modeling`：JSON 模型规格 → .m 建模脚本 → 端口元数/布局/脚本 lint → 可选 `matlab -batch` 实跑 .slx、导出 `outputs.csv` 并按终值/超调/上升时间/调节时间验收。模板 `case_rc_step.json`（RC 比例反馈闭环）已在 **MATLAB R2020b 实跑通过**（终值 0.499997、上升 0.55081 s、调节 1.02741 s，`passed=true`）。
  - `simulink-mask-drawing`：JSON 绘图规格 → MaskDisplay 文本 + `set_param` 片段，内置 R2020b 兼容性 lint；模板 `case_voltage_loop_icon.json` 生成的片段已在 **R2020b 实机** 设置到子系统并导出 PNG（无警告）。实测新增规则：`color` 须用完整颜色名、掩膜文本不接受非 ASCII、`text` 仅 3 参数、过长/越界文字被裁剪、`port_label` 序号不得超过实际端口数。
  - `simulink-model-verification`：Simulink 导出 CSV 与独立 Python 状态空间/RK4 参考解逐点比对（RMSE/最大误差/相对误差）+ 阶跃响应指标（超调、上升时间、调节时间、稳态误差）按阈值判据；模板 `case_rc_step.json`（一阶 RC）、`case_second_order.json`（二阶 RLC，ζ=0.35）及配套 CSV。
- `docs/simulink-ecosystem.md`：外部 Simulink 技能生态速览（MathWorks 官方 `simulink-agentic-toolkit`、`simulink/skills`、本机 `simulink-auto-modeling`）与本仓库 3 个技能的定位、选用建议。
- `scripts/validate_repo.py`：`TEMPLATE_TO_SCRIPT` 登记 3 个新技能的脚本映射（仓库校验现覆盖 8 个技能、11 个模板）。

### Changed

- `README.md`：版本升至 v1.1.0；技能一览与触发词、快速开始、模板基准结果、依赖/边界说明补充 Simulink 三个技能。
- `docs/CONVENTIONS.md`：`category` 增加 `simulink-simulation`；允许 `templates/` 附带数据文件（如 CSV）；允许 Simulink 技能以 `matlab -batch` 作为可选后端（离线校验不得依赖 MATLAB）。

## [1.0.0] - 2026-12-17

### Added

- 仓库基础规范：`README.md`、`docs/CONVENTIONS.md`、仓库级校验脚本 `scripts/validate_repo.py`。
- 新增 5 个电力仿真技能（每个含 `SKILL.md`、`references/verification.md`、`scripts/*.py`、`templates/*.json`）：
  - `power-flow-analysis`：Newton-Raphson 极坐标潮流、PV→PQ 无功限值切换、电压/热稳越限检查；模板 `case_9bus.json`（WSCC 9 母线，对照 MATPOWER 基准）。
  - `short-circuit-analysis`：IEC 60909 简化等效电压源 + 对称分量法，3ph/slg/ll/llg 短路电流、冲击峰值、边界校验；模板 `case_3bus_fault.json`。
  - `transient-stability-analysis`：SMIB（等面积定则校验）+ 多机经典二阶模型（Kron 降阶、RK4），摇摆曲线 CSV 与 CCT 二分；模板 `case_smib.json`、`case_9bus_classical.json`。
  - `renewable-grid-integration`：前推回代潮流、分布式光伏接纳能力（统一/逐母线）、Volt-Var、LVRT 轨迹校核；模板 `case_feeder.json`。
  - `load-modeling`：ZIP 非负最小二乘与指数模型辨识、电压灵敏度、动态 ERL 仿真；模板 `case_load.json`。
- 统一约定：技能目录 `kebab-case` 与 frontmatter `name` 一致；全部脚本 Python 3.8+ 仅标准库；算例 UTF-8 JSON；结果 JSON 统一含 `checks[]` 与 `passed`；退出码 0/1/2。

### Verification

- `python scripts/validate_repo.py`：5 个技能全部 PASS（规范检查 + 自检 + 7 个模板烟雾测试）。
