# Simulink 相关 Skill 生态速览

> 检索日期：2026-12-17。仅作选型参考，不构成本仓库的依赖；本仓库的 Simulink 技能以 R2025b（本机默认）为主、兼容 R2020b，均为离线可校验的独立实现。

## 官方与社区已有技能

| 来源 | 技能（节选） | 前置条件 | 说明 |
|---|---|---|---|
| [matlab/simulink-agentic-toolkit](https://github.com/matlab/simulink-agentic-toolkit)（MathWorks 官方，约 1.5k star，License 标注 NOASSERTION） | `building-simulink-models`、`simulink-simulate-model`、`simulink-arrange-model-layout`、`finding-simulink-examples` 等 20+ 个 | MATLAB R2023a+、MATLAB MCP Server、Simulink Agentic Toolkit 安装包 | 通过 MCP 工具（`model_read` / `model_edit` / `model_check` 等）读写模型，建模最佳实践最完整；强依赖新版 MATLAB 与 MCP 会话 |
| [simulink/skills](https://github.com/simulink/skills)（Guy on Simulink，BSD-3-Clause，约 159 star） | `simulink-interactions`、`simulink-simulation`、`simulink-baseline-test`、`simulink-profiler-analyzer` 等 6 个 | MATLAB MCP Server | 面向 `Simulink.SimulationInput` 等新语法的原型技能，同样需要 MCP Server |
| WorkBuddy 技能市场 `simulink-auto-modeling`（本机已安装） | Simulink 自动建模与仿真验证（R2023a+，机电液控制场景） | R2023a+、Simscape 授权、需探测库路径 | 面向比例阀/液压缸等系统的完整建模方法论；对 R2020b 与无 Simscape Electrical 授权的场景不适用 |

> 以上外部技能**未复制进本仓库**（依赖 MCP Server/R2023a+，且第三方内容有各自许可）；本仓库只收录可离线校验的原创实现。

## 本仓库新增的 3 个 Simulink 技能（定位互补）

| 技能 | 解决的问题 | 与上述生态的关系 |
|---|---|---|
| `simulink-headless-modeling` | R2025b（默认）/R2020b 下用 `matlab -batch` 无头生成 .slx；算例 JSON → .m 脚本 → 静态 lint →（有 MATLAB 时）实跑回传指标与验收 | 不依赖 MCP Server；对官方 toolkit 的「MCP + R2023a+」路线做低版本离线兜底 |
| `simulink-mask-drawing` | 用 MaskDisplay 的 plot/text/port_label 画子系统图标/单画布电路图，规避 `color('k')` 无效、`text` 不支持 fontsize、中文渲染成 `???` 等坑（R2020b 实测、R2025b 复测通过） | 官方 toolkit 未覆盖 mask 图标绘制；面向论文插图级单画布绘制 |
| `simulink-model-verification` | 把 Simulink 导出 CSV 与独立 Python 状态空间/RK4 参考解交叉验证，并计算阶跃响应指标与判据 | 独立于 Simulink 的「第二实现」校验，可发现模型连线/参数/单位错误 |

## 选用建议

- 本机默认 MATLAB 为 **R2025b**（仍兼容 R2020b）、无 MCP Server（Simscape Electrical 未确认授权）：优先用本仓库 3 个技能（纯标准库 Python + 可选 `matlab -batch`；没有 MATLAB 也能做静态校验与 .m 交付）。
- 升级到 R2023a+ 并接入 MATLAB MCP Server 后：可并用官方 `building-simulink-models`（模型结构最佳实践）与本仓库的 `simulink-model-verification`（独立数值校验）。
- 三个技能的推荐串联：`simulink-headless-modeling --run-matlab` 生成并仿真 → 把 `outputs.csv` 交给 `simulink-model-verification` 做独立数值复核；图标类需求用 `simulink-mask-drawing` 生成并粘贴到 `set_param(blk,'MaskDisplay',md)`。
