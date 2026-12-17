# 电力系统仿真 Skills

面向 WorkBuddy / Agent Skills 的电力系统仿真技能集合。每个技能都是自包含的 `SKILL.md` + 参考文档 + 可执行 Python 脚本（**仅标准库**，Python 3.8+）+ 算例模板，装上即可跑、跑完有校验。

当前版本 **v1.1.1**，包含 8 个技能：5 个电力系统计算/建模技能（潮流计算、短路分析、暂态稳定、新能源并网、负荷建模）+ 3 个 Simulink 仿真技能（无头建模、掩膜图标绘制、导出数据独立校验）。

## 技能一览

| Skill | 用途 | 求解方法 | 脚本 | 模板 |
|---|---|---|---|---|
| [`power-flow-analysis`](skills/power-flow-analysis/SKILL.md) | 稳态潮流：母线电压/相角、支路功率、网损、PV→PQ 无功限值切换、越限检查 | 极坐标 Newton-Raphson | `scripts/power_flow.py` | `case_9bus.json`（WSCC 9 母线） |
| [`short-circuit-analysis`](skills/short-circuit-analysis/SKILL.md) | 短路电流：3ph / slg / ll / llg，`ikss`、冲击峰值 `ip`、相电流、边界条件校验 | IEC 60909 等效电压源（简化）+ 对称分量法 + Zbus 求逆 | `scripts/short_circuit.py` | `case_3bus_fault.json`（110/10.5 kV） |
| [`transient-stability-analysis`](skills/transient-stability-analysis/SKILL.md) | 暂态稳定：摇摆曲线、最大相对功角差、稳定判定、临界切除时间 CCT、等面积定则校验 | 经典二阶模型（SMIB + 多机，Kron 降阶）+ RK4 | `scripts/transient_stability.py` | `case_smib.json`、`case_9bus_classical.json` |
| [`renewable-grid-integration`](skills/renewable-grid-integration/SKILL.md) | 新能源并网：辐射馈线潮流、分布式光伏接纳能力（统一/逐母线）、Volt-Var、LVRT 低穿校核 | 前推回代潮流 + 二分搜索 + 规则校核 | `scripts/renewable_integration.py` | `case_feeder.json`（5 母线 10 kV） |
| [`load-modeling`](skills/load-modeling/SKILL.md) | 负荷建模：ZIP/指数静态模型辨识、电压灵敏度、动态 ERL 恢复负荷仿真 | 非负最小二乘 + 对数回归 + RK4 | `scripts/load_modeling.py` | `case_load.json`（静态测点 + 电压暂降事件） |
| [`simulink-headless-modeling`](skills/simulink-headless-modeling/SKILL.md) | Simulink 无头建模与仿真：JSON 模型规格 → .m 脚本 → 静态 lint →（有 MATLAB 时）`matlab -batch` 实跑 .slx、导出 CSV 并按指标验收 | 内建块库/元数表 + `matlab -batch` + 指标计算（不依赖 RK4） | `scripts/simulink_modeling.py` | `case_rc_step.json`（RC 比例反馈，R2025b/R2020b 实跑） |
| [`simulink-mask-drawing`](skills/simulink-mask-drawing/SKILL.md) | Simulink 掩膜图标/单画布电路图：JSON 绘图规格 → MaskDisplay 文本 + `set_param` 片段，含 R2020b/R2025b 兼容性 lint | 归一化坐标 plot/text/port_label 生成 + 语法校验 | `scripts/mask_drawing.py` | `case_voltage_loop_icon.json`（电阻图标） |
| [`simulink-model-verification`](skills/simulink-model-verification/SKILL.md) | Simulink 导出 CSV 的独立校验：传递函数/状态空间 → Python RK4 参考解，误差与阶跃指标按阈值判据 | 能控标准型状态空间 + RK4 + 阶跃指标 | `scripts/model_verification.py` | `case_rc_step.json`、`case_second_order.json`（附 CSV） |

**触发词速查**：潮流计算/网损/无功限值/电压越限 · 短路电流/对称分量/单相接地/冲击电流 · 暂态稳定/功角/摇摆曲线/临界切除时间/CCT/等面积定则 · 新能源并网/光伏接纳能力/配电网电压/Volt-Var/低电压穿越/LVRT · 负荷建模/ZIP/指数模型/电压灵敏度/动态负荷/ERL · Simulink 建模/无头 `matlab -batch`/.slx/阶跃响应验收 · mask 图标/MaskDisplay/set_param 图标/电路图绘制 · Simulink 仿真校验/导出 CSV 对比/阶跃指标/超调/调节时间。

> Simulink 相关的外部生态（MathWorks 官方 `simulink-agentic-toolkit`、`simulink/skills`、本机 `simulink-auto-modeling`）与选用建议见 [`docs/simulink-ecosystem.md`](docs/simulink-ecosystem.md)。本仓库 3 个 Simulink 技能以 **R2025b（本机默认）** 为主、兼容 R2020b，面向 **无 MCP Server + 无 Simscape Electrical 授权** 的场景，可离线静态校验。

## 目录结构

```
.
├── README.md                       本文件：仓库说明、技能一览、统一约定
├── CHANGELOG.md                    版本记录
├── docs/
│   ├── CONVENTIONS.md              仓库规范：命名、frontmatter、目录、算例格式、CLI、依赖、验证
│   └── simulink-ecosystem.md       Simulink 技能生态速览（官方 toolkit / 社区 / 本仓库定位）
├── scripts/
│   └── validate_repo.py            仓库级校验：规范检查 + 依赖检查 + 自检/模板烟雾测试
└── skills/
    └── <skill-name>/
        ├── SKILL.md                技能定义（frontmatter + 用途/场景/输入输出/参数/流程/验证/依赖/陷阱）
        ├── references/
        │   └── verification.md     公式推导、解析基准、判据与容差
        ├── scripts/
        │   └── <solver>.py         可执行求解器（含 --selftest 内置自检）
        └── templates/
            ├── case_*.json         可直接运行的算例模板
            └── *.csv               模板配套数据（仅 simulink-model-verification 需要）
```

## 统一约定（摘要）

完整规范见 [`docs/CONVENTIONS.md`](docs/CONVENTIONS.md)。

- **命名**：技能目录 `kebab-case`，与 SKILL.md frontmatter 的 `name` 完全一致；脚本 `<name>.py`；模板 `case_<场景>.json`。
- **格式**：每个技能结构对称（`SKILL.md` + `references/verification.md` + `scripts/*.py` + `templates/*.json`）；frontmatter 字段统一为
  `name, version, display_name, display_name_en, description, description_zh, description_en, category, tags, author, agent_created`；正文必备章节 `用途 / 适用场景 / 输入输出 / 参数配置 / 工作流程 / 验证方式 / 依赖 / 常见陷阱`。
- **依赖**：全部脚本 **Python 3.8+ 且仅用标准库**；不依赖 numpy/scipy/MATLAB/外部数据。Simulink 技能只有在显式 `--run-matlab` 时才调用本机 `matlab -batch`（可选），没有 MATLAB 也能完成静态校验与 .m 片段交付。
- **分类**：`category` 取 `power-simulation`（电力系统计算类）或 `simulink-simulation`（Simulink 仿真类）。
- **算例格式**：统一 UTF-8 JSON；`meta.base_mva` 基准；母线/支路公共字段统一（`buses[].id/type/pd_mw/qd_mvar`、`branches[].from/to/r_pu/x_pu/b_pu/tap`），潮流算例可直接作为暂态稳定算例的初始网络。Simulink 三个技能各自有专用规格（块表/绘图操作/校验算例），字段见各自 SKILL.md；`templates/` 可附带模板数据文件（如 CSV，按模板 JSON 所在目录解析相对路径）。
- **命令行**：`python scripts/<name>.py --case <case.json> --out <result.json>`；`--selftest` 运行内置自检；退出码 `0` 通过 / `1` 校验失败 / `2` 输入错误。结果 JSON 统一含 `checks[]`（`name, passed, value, criterion`）与 `passed`。

## 快速开始

```bash
# 仓库级校验：规范 + 依赖 + 8 个技能自检 + 11 个模板烟雾测试
python scripts/validate_repo.py

# 单个技能自检
python skills/power-flow-analysis/scripts/power_flow.py --selftest

# 运行模板算例（结果写入 result.json）
python skills/power-flow-analysis/scripts/power_flow.py \
  --case skills/power-flow-analysis/templates/case_9bus.json --out result.json

python skills/transient-stability-analysis/scripts/transient_stability.py \
  --case skills/transient-stability-analysis/templates/case_9bus_classical.json \
  --out result.json --cct --traj-csv swing.csv

python skills/renewable-grid-integration/scripts/renewable_integration.py \
  --case skills/renewable-grid-integration/templates/case_feeder.json --out result.json --mode all

python skills/load-modeling/scripts/load_modeling.py \
  --case skills/load-modeling/templates/case_load.json --out result.json --mode all

# Simulink 三件套（不传 --run-matlab 时只做静态校验，无需 MATLAB）
python skills/simulink-headless-modeling/scripts/simulink_modeling.py \
  --case skills/simulink-headless-modeling/templates/case_rc_step.json \
  --out result.json --emit-m out/rc_build.m --run-matlab

python skills/simulink-mask-drawing/scripts/mask_drawing.py \
  --case skills/simulink-mask-drawing/templates/case_voltage_loop_icon.json \
  --out mask_result.json --emit-m mask.m

python skills/simulink-model-verification/scripts/model_verification.py \
  --case skills/simulink-model-verification/templates/case_rc_step.json --out verify_result.json
```

### 模板算例基准结果

| 技能 | 模板 | 关键结果 | 校验 |
|---|---|---|---|
| power-flow-analysis | `case_9bus.json` | 5 轮收敛；网损 4.641 MW；平衡机 71.641 MW；母线 9 电压 0.995631 pu | 与 MATPOWER case9 基准一致，`passed=true` |
| short-circuit-analysis | `case_3bus_fault.json` | 母线 2：3ph 5.644 kA（ip 12.183 kA）、slg 3.672 kA、ll 4.888 kA、llg 5.093 kA；母线 3：3ph 16.644 kA（ip 42.457 kA）、slg 14.481 kA | 边界条件/峰值范围检查通过 |
| transient-stability-analysis | `case_9bus_classical.json` | 1.0 s 母线 7 故障、1.1 s 切除并跳开 6-7 线：稳定，最大相对功角差 42.89°；CCT = 1.294 s | 初始平衡误差 0，CCT 两侧夹逼通过 |
| transient-stability-analysis | `case_smib.json` | 0.10 s 切除稳定，最大功角 76.29°，等面积残差 0.0；CCT = 1.188 s（切除时长 0.188 s，与解析等面积解一致） | 等面积 + CCT 夹逼通过 |
| renewable-grid-integration | `case_feeder.json` | 统一比例接纳能力 27.42 MW（母线 5 过压 1.07 pu 为约束）；单点：母线 4 为 12.67 MW、母线 5 为 17.78 MW；LVRT：0.2 pu/0.3 s 通过、0.2 pu/0.8 s 不通过 | 功率平衡 + 接纳边界 + LVRT 分类通过 |
| load-modeling | `case_load.json` | P 的 ZIP = 0.3499/0.2450/0.4051（RMSE 0.0021，R² 0.9994），指数 n=0.9377；ERL 暂降期间 P 最低 0.8915 | ZIP 系数和/非负/RMSE/R² + ERL 暂态/稳态/时间常数校验通过 |
| simulink-headless-modeling | `case_rc_step.json` | **R2025b（默认）与 R2020b 均实跑通过**：生成 `rc_step_model.slx` 并导出 `outputs.csv`；两版本指标一致：终值 0.499997、超调 0.0001%、上升 0.55081 s、调节 1.02741 s（闭环 `0.5/(0.25s+1)` 理论 0.5493 s / 0.978 s） | 静态 4 项 + 实跑 `matlab_run` + 4 项验收共 10 项全过；无 MATLAB 时仅静态 4 项、`executed=false` |
| simulink-mask-drawing | `case_voltage_loop_icon.json` | 电阻图标：3 条 plot + `R` 文字 + `U+`/`U-`/`Iout` 端口标签，MaskDisplay 273 字符 | 3 项静态 checks 通过；生成片段在 **R2025b（默认）与 R2020b 实机** 设置到子系统并导出 PNG，无警告（实测发现并规避 `color('k')` 无效、中文渲染 `???`、text 无 fontsize、长文字裁剪等坑） |
| simulink-model-verification | `case_rc_step.json` / `case_second_order.json` | RC 一阶：RMSE 0.001058、超调 0.132%、上升 1.095 s；RLC 二阶（ζ=0.35）：RMSE 0.001415、超调 31.18%、上升 0.6955 s、调节 5.52 s | 各 7 项 checks 全过（3 项误差 + 4 项阶跃/稳态） |

## 在 WorkBuddy 中安装使用

技能目录可直接复制到用户级技能目录（跨项目可用）：

```bash
cp -r skills/<skill-name> ~/.workbuddy/skills/
```

或在 WorkBuddy 中把任意 `skills/<skill-name>` 作为技能包导入；随后用自然语言触发（如"用 9 母线算例算一下潮流并检查电压越限"），技能的 `SKILL.md` 会指导 agent 运行脚本、读取 `checks` 并解读结果。

## 适用边界与免责声明

- 八个技能均以**可验证的教学/筛查级模型**为目标：每项都内置解析基准或独立一致性校验（见各 `references/verification.md`），但**不替代** PSASP/BPA/PSS/E、PSCAD/EMTDC、EMTP、OpenDSS、DIgSILENT 等生产级工具。
- 短路计算为 IEC 60909 简化实现（未含完整阻抗修正系数、电动机反馈等）；暂态稳定为经典模型（不含详细发电机/励磁/调速）；LVRT 为给定轨迹的规则校核；负荷模型参数须由使用方提供。
- Simulink 三件套在 **R2025b（本机默认）与 R2020b** 上实测校准：无头建模当前仅支持标量单速率模型（不支持 Subsystem/Stateflow/Simscape/向量线）；掩膜图标 lint 规则来自 R2020b 实测并在 R2025b 复测（其他版本可能有差异）；导出数据校验只支持线性时不变单输入单输出参考模型。
- 工程设计与并网申报请以现行标准、设备厂家数据与具备资质的计算报告为准。

## 新增技能

1. 在 `skills/` 下新建 `kebab-case` 目录，按上述结构放置 `SKILL.md`、`references/verification.md`、`scripts/*.py`、`templates/*.json`；
2. 在 `scripts/validate_repo.py` 的 `TEMPLATE_TO_SCRIPT` 中登记（若脚本名不是 `<skill>.py` 的固定映射也需同步）；
3. 运行 `python scripts/validate_repo.py`，全部 `PASS` 后在本 README 的"技能一览"补充一行，并在 `CHANGELOG.md` 记录。
