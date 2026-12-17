---
name: pcb-plus-skill
description: 嘉立创 EDA 专业版 / 立创 EDA Pro 正向生产。用于建库、画原理图、画 PCB、摆件、布线、铺铜、DRC、出 Gerber/BOM/CPL 与投板核验。不适用于前期需求定义或竞品逆向分析（逆向请用 rea-pcb）。
---

# 嘉立创正向生产 · 第 3–9 步

从已定案的主控和结构约束接棒。建库、改图与签核使用[原理图与库](ours/schematic-and-lib.md)，机械、摆件、布线与投板使用[布局到投板](ours/layout-steps.md)。第 3、4、7、8 步复用成熟模块时查[内部复用细则](reuse/module-reuse.md)。

## 开工与收尾

| 步骤 | 名称 | 基准开工句 | 收尾 |
|---|---|---|---|
| 3 | 器件与工程库冻结 | 可以开始：库冻结 | 请确认库冻结清单 |
| 4 | 原理图绘制 + ERC 自检 | 可以开始：原理图绘制 | 转入第 5 步审查 |
| 5 | 原理图审查与签核 | 可以开始：原理图审查 | 请确认原理图 |
| 6 | 板框与机械锁定 | 可以开始：板框机械 | 请确认板框机械 |
| 7 | 分区摆件与整板布局评审 | 可以开始：摆件 | 请确认这一区摆件 / 请确认布局 |
| 8 | 规则驱动布线 + 铺铜 + DRC | 可以开始：布线 | 请确认 PCB |
| 9 | 投板资料导出与 DFM 终审 | 可以开始：投板资料 | 请确认制造文件 |

优先使用宿主选择框集中确认未决事项，推荐选项附理由，并提供调整与暂缓。无选择框时列出同一组文本选项供明确回复。阶段收尾不自动放行下一步。第 7 步确认布局时提交四段式布线规划单，负责人看过并批准后才可写第 8 步铜。

收到带有 `sent this message, not the user` 标记的消息，台账必须如实记为 `approver: "delegate:<sender_thread_id>"`，严禁记为 user。整版删铜、备份覆盖活工程、第 9 步及最终 DFM 投板放行仅接受真人 user 当轮直发。

返修选项使用 `确认局部返修 [target1, target2]：<动作说明>`。负责人手打自由原话时，先弹出标准模板获点选确认，再写台账和工程。

## 写入与验收

- 每次写入前核对活动工程、文档、[版本锁](ours/official.lock)，按[生态工具与官方子技能](ours/ecosystem-tools.md)加载 `.pcb-plus-official/` 中对应锁定子技能，并按[批准与证据](ours/review.md)运行 check-approval。执行 Agent 只读外部委托文件。
- 第 4 步原理图写前必须加载并执行 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md`，记录版本、路径、SHA256 与执行证据，缺失或跳过直接阻断写入。扇出仍是 10 单位；电源和地用 NetFlag，同页分开的信号用 NetLabel，跨页信号用 NetPort。保存重载后运行[原理图取证脚本](ours/scripts/export_schematic_evidence.js)与 check-schematic。第 5 步必须加载 `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md`。
- GUI 与无头 CLI 只保留一个写入会话。备份、脚本与证据放在工程外，保存后真实重载核对。
- 遇到掉线、器件消失、检查失败或布线硬熔断，保留现场并按[阶段细则](ours/layout-steps.md)提交决策。
- [离线核验器](ours/scripts/verify_pcb_plus.py)提供批准、库首件与冻结、手册切片、原理图扇出、网表、摆位、铜与制造核验，各命令参数见 `--help`。
- 选择宿主、10 项官方子技能入口与工具边界见[生态工具](ours/ecosystem-tools.md)，异常读回见[SDK 已知硬坑](ours/sdk-pitfalls.md)。
- 收尾报告证据路径、检查结果与未决项，对话与回执禁贴截图。DFM 终审须真人确认。
