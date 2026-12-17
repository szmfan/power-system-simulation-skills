# Changelog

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
