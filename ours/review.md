# 写入批准与证据

## v2 台账

宿主提供结构化选择框、交互提问或授权弹窗时，必须优先调用。首项预填推荐方案并附简短理由，同时提供调整、暂缓选项；集中询问本轮未决项。仅在宿主没有可用选择工具时列出文本选项。预选、超时均不构成授权。接棒偏好、每步开工及收尾、层叠、布线规划、Pin/Gate Swap，以及 importChanges、删改人工铜、点名非常规写盘均适用。start 放行选项仅含当前一步的标准句，例如“确认布线规划单，可以开始：布线”；拒绝、跨步捆绑或多行文案不可入账。repair 放行选项列对象与动作，不含任何标准开工句，记录非空 targets。quote 逐字保存实际点选或手打原话；--repair-quote 传本次完整原话。

审第 8 步时核对负责人已看到与当前网表、位姿及工艺基线绑定的四段规划并明确确认；较早的开工句不能替代规划确认。

[批准记录](approvals.json)初始为空。真实批准记录按工程维护。第 5 步纯只读审查可沿用第 4 步批准，改图仍匹配第 4 步。

各步肯定模板允许第 3、4、5、6、7、9 步直接使用阶段表中的唯一开工句。需要确认前缀时，在开工句前分别加“确认接棒输入与工艺偏好，”“确认库冻结清单，”“确认第 4 步自检通过，”“确认层叠与制板工艺方案，”“确认板框机械与层叠基线，”或“确认当前 PCB，”。

| 步骤 | 名称 | 开工句 | 收尾 |
|---|---|---|---|
| 3 | 器件与工程库冻结 | 可以开始：库冻结 | 请确认库冻结清单 |
| 4 | 原理图绘制 + ERC 自检 | 可以开始：原理图绘制 | 转入第 5 步审查 |
| 5 | 原理图审查与签核 | 可以开始：原理图审查 | 请确认原理图 |
| 6 | 板框与机械锁定 | 可以开始：板框机械 | 请确认板框机械 |
| 7 | 分区摆件与整板布局评审 | 可以开始：摆件 | 请确认这一区摆件 / 请确认布局 |
| 8 | 规则驱动布线 + 铺铜 + DRC | 可以开始：布线 | 请确认 PCB |
| 9 | 投板资料导出与 DFM 终审 | 可以开始：投板资料 | 请确认制造文件 |

开工选项正文只能使用本步固定肯定模板。例如第 6 步“确认层叠与制板工艺方案，可以开始：板框机械”，第 8 步“确认布线规划单，可以开始：布线”或“确认四段式布线规划单，可以开始：布线”。仅可添加选项序号与推荐标记；推荐理由放在选项说明中。“确认收到”“稍后决定”、自由改写及第 8 步裸开工句均会被拒绝。

第 8 步开工及返修台账的 input 同时记录 project-sha256、enet-sha256、routing-plan-sha256。运行 check-approval --stage 8 时传 --routing-plan（或将规划单作为 --input-file）、--enet-file 和 --placement-baseline。工具实算文件摘要，对照规划单绑定的网表、锁定位姿、层叠、贴装面及线宽和孔径约束。规划单、网表或位姿任一换版，须重新授权。

规划单包含 fanout_and_vias、corridors_and_return.gnd_return_corridor、routing_split（locked_nets、auto_routing_whitelist、ignore_nets）及 baseline（enet_sha256、placement_sha256，可附 project_sha256）。
其中 constraints 必填 expected_stackup、allowed_sides、allowed_copper_layers、min_width_mil、min_via_diameter_mm、min_via_hole_mm。

每次写前核 stage（字符串）、project（规范化绝对路径）、input（本步真实输入文件的 SHA256 摘要项）、quote、at（ISO 时间）、official（实际使用的仓库及[锁定 commit](official.lock)，全量入口见[生态工具](ecosystem-tools.md)）。
  其中**第 4 步** `official` 必含 `easyeda-enhanced-schematic-skill`，且必须加载磁盘锁定文件 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md`。
  在台账 `subskills["easyeda-enhanced-schematic-skill"]` 或外部 `--subskill-evidence` 记录其 `version`、`path`、`sha256`、`commit` 及 `execution`
  （`fanout_offset_units: 10`、`channel`、`power_symbol: "NetFlag:Power"`、`ground_symbol: "NetFlag:Ground"`、
  `signal_symbol: "NetLabel:same-page;NetPort:cross-page"`，可选 `script_path`/`script_sha256`）。
  只写 `NetPort` 的旧执行证据不能通过第 4 步。
  缺失或跳过时 `check-approval --stage 4` 直接报错阻断；**第 5 步** `official` 必含 `easyeda-schematic-review-skill` 并核实磁盘锁定文件存在。
  check-approval 默认读取技能台账；可用 --approvals 指定被核工程目录外的项目台账，同样核对 7step-v2 与技能锁文件，实算 --project 活工程哈希，逐项核对台账全部摘要。--input-file 必填且须对应所声明的摘要；仅 project-sha256 或指定该标签时必须传工程本体。
  --input-tag 限定输入角色，--enet-file 可另传网表。人工另核真实活动文档、输入版本、实际调用仓库集合。工具通过仅表示记录匹配。
常规开工仅匹配 kind 缺省或 start。返修须显式 kind=repair、targets 为非空具体对象字符串数组、quote 为本次局部授权原话，且同工程同步骤已有更早的合法 start。局部返修限第 3、4、6、7、8 步当前允许范围。记录负责人原话和具体对象；将本次独立收到的原话传 --repair-quote，不得从旧记录取值补作授权。第 8 步返修权不含挪件。跨步或输入变更须重新匹配授权。

### 批准来源与委托文件

收到带有 `sent this message, not the user` 标记的消息，台账必须如实记为 `approver: "delegate:<sender_thread_id>"`，严禁记为 user。整版删铜、备份覆盖活工程、第 9 步及最终 DFM 投板放行仅接受真人 user 当轮直发。

- 每条 7step-v2 记录必填 approver，真人填写 user；代理标识使用 delegate: 加线程 ID，ID 仅含 ASCII 字母、数字、下划线、点、冒号或连字符。quote 逐字保存当轮确认选项。
- 真人或外部测试启动器预先提供 --delegation-file，执行 Agent 严禁创建或修改该文件。普通文件须位于工程目录之外，并与台账及全部输入物理独立。
- 委托 JSON 的 workflow 为 7step-v2，project 为工程绝对路径，delegate 精确匹配 approver。allowed_stages 为第 3–8 步字符串列表，含第 8 步须给布尔 allow_copper_routing: true。
- issued_at、expires_at 使用带时区 ISO 时间，最长 24 小时；签发记录与当前放行时间均须在有效期。max_entries 为 1–30，本委托时间窗内同工程同代理有效记录总数受此上限约束。quote 填真人明确委托的单行原话。
- check-approval 核验记录与委托文件的字段、时间窗及摘要一致性，无法从密码学上鉴别写入者身份。真人与代理的区分依靠宿主的 not the user 标记和如实记账。
- 执行 Agent 禁止自建委托文件。整版删铜、备份覆盖活工程及最终 DFM 放行须真人当轮直发。这些流程约束依靠宿主与执行者落实；核验器对第 9 步强制检查 approver 等于 user。
- 成功回执记录 approver，代批附 delegation_path、delegation_sha256。上下文压缩后仍须重验授权文件。
- 返修选项使用 `确认局部返修 [target1, target2]：<动作说明>`。负责人手打自由原话时，先弹出标准模板获点选确认，再写台账和工程。 目标标识只用 ASCII 字母、数字和 _ . : / -，大小写不敏感去重，方括号与 targets 的集合必须一致。动作说明至少两字，使用肯定措辞；未通、未连、未灌可用于描述技术状态。说明中识别到的器件位号必须列入目标，带引脚的位号也可由整件目标覆盖。

## 写通道

- GUI Bridge（`easyeda-api-skill` + `eext-run-api-gateway` `/execute`）写前核活动工程与文档。使用无头 CLI（`easyeda-cli-skill` + `easyeda-client-cli`）前先运行 `detect-easyeda-cli` / `doctor` 并关闭同工程 GUI。打开旧工程可能触发升级，提前备份。
- doctor、search、pins、netlist、sch-drc、screenshot 按只读范围使用。截图输出工程外，封装尺寸由几何读回；调用未熟 API 前用 `extension-dev-skill` 的 `scripts/eda-api.js` 查类型定义，只读核查记录行对照 `easyeda-format-skill`，仿真建模须点名启用 `spice-model-skill`。
- `easyeda-eprj3-skill` 常规使用 `build.js --geometry / --plan`、`erc.js`、`lint-layout.js`、`drc.js`、`netcheck.js`。其他脚本须点名。
- importChanges、删改人工铜、非常规写盘前展示完整脚本、方法与影响对象，记录所有命中的确认项。
- 无头 route / pour 和 run --save 须点名并匹配当前可写阶段。路由参数、保护对象、停机出口见[第 8 步](layout-steps.md)。
- 故障时保留现场。获真人同意覆盖前先另存当前工程并记录 SHA256。底层读写限制见[SDK 硬坑](sdk-pitfalls.md)。

## 证据与结论

check-netlist 仅收含 components 或 parts 的 JSON 网表；跨网双端电阻须有非模板阻值或型号。0Ω、电感及磁珠跨网边须逐条列入 --allow-bridged-pair（如 AGND:GND,VBUS:VIN，无序匹配）；有参考网表时传 --reference-netlist 核对同网对去耦及上下拉阻容，已批准的参数变更列入 --allow-reference-diff。 check-placement 每个过孔必填正数 diameter_mm，按外圆检查全部焊盘，包括 smd:false 通孔盘（PCB 网络名匹配大小写不敏感）。普通贴片同网压孔报 via_in_smd_pad；
  同网仅通孔盘或已确认的 epad:true 可放行。 check-copper 自动布线前传 --pre-autoroute 核查零铺铜，铺铜后核查不存在未灌满的空铺铜壳（unpoured_copper_region），兼容原生自动布线器大写网名及网格量化容差（线宽 0.05 mil、孔径/外径 0.003 mm）。

| 证据 | 能支持的结论 |
|---|---|
| 工程实例保存关闭重开读回（check-library trial/freeze 或 check-approval --stage 3 联合核验） | 活动工程已切换，当前放置与整份 BOM 冻结均指向落盘工程库件且引脚↔焊盘一致；确认后才能晋升个人库 |
| 重载后 export_schematic_evidence.js + check-schematic 通过 | 已执行锁定版 easyeda-enhanced-schematic-skill，10 单位扇出、符号类型、局部直连、防撞及网表一致 |
| 本地原厂手册版本、页码、逐脚核对与三方对照单 | 器件及关键无源外围有独立依据 |
| 三个不共线具名特征及手性、四向线束比较 | 刚体结构/镜像封装方向正确，成组接口顺接 |
| 第 7 步基线与第 8 步实际位姿比对 | 位置、角度、板面及封装在容差内一致 |
| 负责人手调说明及新读回坐标 | 本次手调后的续布基线 |
| 重灌后 DRC 与预期电源焊盘实际连通 | 本版铜区避让后仍接到预期电源脚 |
| quick 退出码与数量 | 该次运行的各级数量；读正文须另获同意 |
| 写入脚本与作业记录 | 预期写入内容；实际结果须读回 |
| VLM 位号、视图、坐标、待核问题 | 人工复查线索，不单独放行 |

制造结论分三级：

1. 仅证实导出文件存在且非空：**文件齐套**。
2. 同版 check-fab 全绿：**文件齐套，自有只读光绘/钢网/贴片表核验通过（待嘉立创 DFM 终审）**。开口总量无法证明每个开口的位置。
3. 前述核验通过且负责人确认嘉立创 DFM 终审无阻断，才记录**最终投板放行**。

## 统一回执

```text
步骤 / 工程 / 输入版本：
批准记录：workflow、stage、quote、at、实际仓库与 commit
自动检查：工具、退出码、数量及报告路径
证据：真实重载读回 / 原厂手册页 / 本次导出与核验报告
未决：受阻网络、位置、备选方案与负责人决定
结论及本步收尾语：
```


### 跨天返修与历史台账迁移

- 保存开工时的原始委托文件与核验回执。返修传 `--historical-delegation-file` 指向该归档文件，按开工时间、工程、代理、步骤与窗口额度回查；当次代理返修另传有效的 `--delegation-file`。真人返修可只传归档委托。
- 单文件工程的外置台账和委托文件须放在工程文件父目录之外；目录工程则放在工程树之外。
- v1.2.0 起，同名 `7step-v2` 协议要求显式 approver 和结构化返修口令。历史台账只读留档，使用对应旧版核验器复核历史结论。新操作另建外置台账，按现行模板重新确认开工，绑定当轮工程、输入摘要和来源。
- 禁止批量补写 user、替历史自由文本补造点选记录或覆盖原件。动作说明写肯定句；“禁止……”子句会被拒绝。修改板框使用 outline 目标，修改铺铜使用 pour 目标。
