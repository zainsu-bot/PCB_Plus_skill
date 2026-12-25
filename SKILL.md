---
name: pcb-plus-skill
description: 嘉立创 EDA 专业版 / 立创 EDA Pro 正向生产。用于建库、画原理图、画 PCB、摆件、布线、铺铜、DRC、出 Gerber/BOM/CPL 与投板核验。不适用于前期需求定义或竞品逆向分析（逆向请用 rea-pcb）。
---

# 嘉立创正向生产 · 第 3–9 步

从已定案的主控和结构约束接棒。**开工前必读[开源与原厂复用细则](references/reuse.md)**。第 3 步前由下述检索 Agent 优先搜索立创开源广场站内和站外 `site:oshwhub.com`，逐个单搜关键元器件完整型号，再独立搜系列简称和功能词，另查原厂 Demo 或 GitHub。保存检索结果，逐个评估候选工程。高匹配完整工程优先直接复用，登录受限先交链接，禁止无依据降级重画。
## 默认分工

- 主 Agent 负责设计决策、创建工程、建库、原理图、PCB、验收和负责人沟通。无论规模，首次需要外部检索或补查时按[独立检索与交接](agents/research.md)派一个独立上下文的检索 Agent，合并同批问题，不传聊天历史。只有主 Agent 可操作 EDA。
- 若你收到的角色是检索 Agent，只执行[检索任务](agents/research.md)，不得再分派或进入设计阶段。用户要求单人、宿主不允许独立分派或工具不可用时，由主 Agent 按同样的证据规则执行并说明。纯本地已核实复用、有效缓存命中或无需检索时不启动子任务。
- 主 Agent 默认只看结果摘要和核验输出。第 3 步前用当前 BOM 独立复核交接清单，冻结时传同一份外部清单。缺证、冲突或失败须先解决，子任务完成不能代替阶段确认。

按当前阶段加载规范。第 3 步读[接棒与建库](references/library.md)，第 4–5 步读[原理图](references/schematic.md)，第 6–8 步读[机械、布局与布线](references/layout.md)，第 9 步读[制造交付](references/fabrication.md)。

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

优先使用宿主选择框集中确认未决事项，推荐选项附理由，并提供调整与暂缓。无选择框时列出同一组文本选项供明确回复。阶段收尾不自动放行下一步；即便获负责人授权“各项检查通过后连续完成”，任一核验命令返回非零退出码（`ok: false`）立即自动熔断停止，严禁带病跨入下一阶段或手改取证 JSON。第 7 步确认布局时提交四段式布线规划单，批准后才可写第 8 步铜；未单独声明仅停在布线时，整板任务默认须跑完第 9 步导出真实 Gerber/BOM/CPL 并过 `check-fab`。

返修由负责人明确指出目标对象与动作说明（如 `确认局部返修 [target1, target2]：<动作说明>`），确认后再写工程。

## 写入与验收

- 每次写入前核对活动工程、当前文档，并确认 `.pcb-plus-official/` 中所需官方子技能存在（可运行 `check-official` 或 `sync_official.py --check`），按[生态工具与官方子技能](references/ecosystem.md)读取对应子技能入口。从零新建工程（`from_scratch`）默认必须走官方 `easyeda-eprj3-skill` `build.js`/`init.js` 创建 `.eprj3`（禁擅建 `.eprj2` 或事后转换冒充）。写通道与证据要求见[确认与证据](references/review.md)。
- 第 4 步原理图写前必须确认 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md` 存在并加载执行，缺失或跳过直接阻断写入。扇出仍是 10 单位；电源和地用 NetFlag，同页分开的信号用 NetLabel，跨页信号用 NetPort。保存重载后运行[原理图取证脚本](scripts/export_schematic_evidence.js)与 `check-schematic`。第 5 步必须加载 `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md`。
- 桌面版首选客户端内置 MCP（国内版 `lceda-pro --mcp stdio`）或同版本 CLI，按[连接与版本检查](references/ecosystem.md)先核对会话。浏览器版按需选 Gateway V2。只保留一个写入会话，不并行写入。备份、脚本与证据放在工程外，保存后真实重载核对。
- 遇到掉线、器件消失、检查失败或布线硬熔断，保留现场并按[阶段细则](references/layout.md)提交决策。
- 第 3 步冻结前必须提交《参考源采用清单》（通过 `check-reuse --plan reuse.json --bom bom.json` 及 `check-library --phase freeze` 复用门禁），第 4、7、8 步按清单优先搬运成熟原理图、相对摆位与顶底走线/主干铜分工，只改差异。
- [离线核验器](scripts/verify_pcb_plus.py)提供官方子技能存在性、开源复用检索、库首件与冻结、手册切片、原理图扇出、网表、摆位、铜与制造核验，各命令参数见 `--help`。
- 选择宿主、10 项官方子技能入口与工具边界见[生态工具](references/ecosystem.md)，异常读回见[SDK 已知硬坑](references/pitfalls.md)。
- 各项分别注明模拟、离线工程或真机。脚本构造的会话、空 ERC、几何和制造样包只验证检查逻辑。真机通过须有原始输出，写入后还须保存重开读回。不得将离线通过计为真机签核。
- 收尾报告证据路径、检查结果与未决项，对话与回执禁贴截图。DFM 终审须真人确认。
