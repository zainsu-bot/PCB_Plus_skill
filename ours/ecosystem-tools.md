# 工具、出处与边界

按[版本锁](official.lock)使用 official/ 副本。查文档优先 api-skill；cli-skill 与 client-cli 只适配同一条写通道，eprj3-skill 用于已批准的本地工程操作；format-skill 仅读格式。extension-dev-skill、spice-model-skill、DeepPCB 须另外点名。

| 步骤 | 原生能力与官方 skill | 编辑器辅助及边界 |
|---|---|---|
| 3 | LIB_Device / LIB_Symbol / LIB_Footprint、工程库 UUID、search/pins | [AI器件3D模型生成器](https://ext.lceda.cn/item/oshwhub/eext-device-model-generator)只辅助外形检查 |
| 4 | enhanced-schematic、单一 API Bridge、原生 ERC | [原理图蓝图](https://ext.lceda.cn/item/emberdd/schematic-blueprint)复用子图；仅有参考光绘时在隔离副本用 [G2PCB](https://ext.lceda.cn/item/darksteel/eext-gerber-import) 与 [PCB转原理图](https://ext.lceda.cn/item/darksteel/eext-pcbtosch-tool)或 eext-generate-schematic-from-netlist 生成待核草图 |
| 5 | schematic-review、只读导出网表 | eext-signal-absence-detection、eext-power-net-highlighter 提供孤网和桥接电源域检查思路 |
| 6 | importChanges、uniqueId 对账、netcheck.js、原生 DXF 或边框层（BoardOutline / Cutout） | [DWG 导入器](https://github.com/easyeda/eext-dwg-importer)处理结构 DWG；正向板框不用 G2PCB |
| 7 | 器件位姿、包围盒及具名焊盘读回 | [PCB器件分组器](https://ext.lceda.cn/item/oshwhub/eext-pcb-component-grouping)按原理图框分区；[源码回退](https://github.com/easyeda/eext-pcb-component-grouping)；[PCB自动化工具](https://ext.lceda.cn/item/oshwhub/pcb-automatic-tool)辅助单模块布局与导入导出；eext-batch-place-components 限无网表机械阵列 |
| 8 | PCB_Drc、原生 pcb_Document.startAutoRouting（45°）、泪滴、缝合地孔 | eext-design-rule-generator、差分对助手、[一键等长](https://ext.lceda.cn/item/oshwhub/eext-quick-equal-length)、[回流路径检查](https://ext.lceda.cn/item/jahseh_kyle/return-path-inspector)；[KiRouting](https://ext.lceda.cn/item/oshwhub/kirouting-integration) / [FreeRouting](https://ext.lceda.cn/item/oshwhub/freerouting-intergration) 用于高密板备选；[Easy_EDA_PCB_Beautify](https://github.com/m-RNA/Easy_EDA_PCB_Beautify) 仅布通后按需圆弧化 |
| 9 | 原生 Gerber/BOM/CPL 导出、设计 → 检查 DFM | [PCB Delivery Export](https://ext.lceda.cn/item/kingmacth/pcb-delivery-export)、Interactive Html Bom、[嘉立创下单检查](https://ext.lceda.cn/item/oshwhub/jlc-order-dfm-checker)；最终核对本机 DFM |

第 8 步获批、规则读回、关键铜与应打的 GND 地孔已写入并 primitiveLock 后，普通信号唯一默认原生接口为 `pcb_Document.startAutoRouting`，无需额外点名。同步 autoRouting 有 900 s 硬上限，超时或失败不提交中间几何。显式传普通网白名单 `RoutingNets`、`existingPrimitiveMode: 'keep'`、`cornerStyle: 0`（45°）、`optimization: 1`（优先布通率）及实际启用铜层；`ignoreNets` 排除 GND 和整网已完成锁定的关键网。仅锁了扇出短桩、余段待布的普通网仍入白名单，路由后比对短桩。 超时按原 jobId 续查状态与日志，终态与保护对象按[作业验收细则](layout-steps.md)核实。无头 eda.js route / pour 须单独点名。复杂高密板可在编辑器交互选用 KiRouting / FreeRouting，或由负责人点名运行。getDsnFile → 本地 FreeRouting → importAutoRouteSesFile 往返时，SES 导入无增量、覆盖或护锁参数；每种宿主版本或板型首次使用前，先在工程外同基线副本核实板框与槽孔边界（若有）、禁区及规则的导出结果及导入前后受保护对象差异，结果不明禁止写活板。Easy_EDA_PCB_Beautify 仅用于布通后修尾，属线形几何编辑，完成后重载复核间距、线长与 DRC。

未列单品地址的编辑器工具可按全名在[扩展广场](https://ext.lceda.cn/)检索。选用前核对发布者、宿主版本与输入格式；插件写盘遵循[写通道规则](review.md)。

## 工程判据署名

| 来源 | 许可 | 本流程采用范围 |
|---|---|---|
| [easyeda-agent](https://github.com/zhoushoujianwork/easyeda-agent) | MIT | 建库预检、模块紧邻实线、member pad → owner pad、布局/布线后读回判据 |
| [hw-review](https://github.com/ericshang98/hw-review) | MIT | 独立原厂 PDF 逐脚审阅、页码版本、三方差异对照 |
| [Easy_EDA_PCB_Beautify](https://github.com/m-RNA/Easy_EDA_PCB_Beautify) | Apache-2.0 | 编辑器内按需圆弧化已有走线，修尾后重载并复核间距、长度及 DRC |
| [SchemCP](https://github.com/yuanzihao/SchemCP) | Apache-2.0 | 连接拓扑与原理图结构对账思路 |
| [EasyEDA 扩展项目](https://github.com/easyeda) | Apache-2.0（所引用的 eext 工程规则） | 孤立信号检查、无源桥接电源域、模块分组、网络类与工程内几何核验 |

上述来源仅用于规则与判据，外部插件不随技能分发。核验器沿用自研 manufacture.py、copper.py、datasheet.py 中的确定性算法，其余 CLI 和检查用 Python 标准库实现；仅 PDF 切片按需导入 pypdf。

## 二期接棒

竞品逆向单独立项。二期可交带来源、版本与已核实范围的参考工程、网表和机械数据；一期由负责人先定主控/约束，按[接棒核对](schematic-and-lib.md)读取，不从逆向草图直接签核或放行。
## 离线读回格式

路径传给 `python ours/scripts/verify_pcb_plus.py` 的相应子命令。可运行的最小输入见[测试夹具](tests/test_verify_pcb_plus.py)。每次输出使用工程外新文件名，工具拒绝覆盖现有产物。

- **check-approval** 默认读取技能台账；可用 --approvals 指定被核工程目录外的项目台账，同样核对 7step-v2 与技能锁文件，实算 --project 活工程哈希，逐项核对台账全部摘要。--input-file 必填且须对应所声明的摘要；仅 project-sha256 或指定该标签时必须传工程本体。--input-tag 限定输入角色，--enet-file 可另传网表。台账用分号分隔，每种标签只出现一次；用 project-sha256 绑定工程，或用 sha256 绑定作为主输入的工程本体。三类摘要同时出现时分别提供工程、输入与网表。目录型 .eprj3 按相对 POSIX 路径排序，对每个文件依次拼入路径和内容（各自加 8 字节大端长度前缀）计算 SHA256。回显 project_sha256、verified_inputs 的逐标签路径与摘要、台账/锁文件路径和 SHA256；返修另传本次授权原话 --repair-quote。
- **slice-pdf** 传 PDF、厂商、完整料号、封装与工程外 --out-dir，可选 --pages 2,6,32-34。空文本或扫描 PDF 由人指定页码并核原图。pin_truth、layout_rules 里的 candidates 须对照原文核实。
- **check-netlist** 支持专业版 components/props/pinInfoMap，或 parts 位号字典加 nets 网名到端点数组（如 U1.1）。仅收含 components 或 parts 的 JSON 网表；跨网双端电阻逐字段解析：已知零欧（含 0R0）按桥接审批；至少有一项已知非零（如 4R7、10K）且无零欧项才按普通电阻放行；阻值未知（如仅封装名 RES_0603）直接阻断。0Ω、电感及磁珠跨网边须逐条列入 --allow-bridged-pair（如 AGND:GND,VBUS:VIN，无序匹配）。测试点可用 --allow-single-pin-prefix TP_,TEST_ 显式放行单脚网前缀。parts 中 Value/value（含 props 内字段）用于辨认 0Ω；bridged_domains 列出经两端元件相通的网络组。
- [只读取证脚本](scripts/export_board_evidence.js) 可用 Bridge 或 lceda-pro invoke --code-file 执行。保留绝对坐标与独立原点偏移。核实封装资料后补标数字编号的 EPAD，按冻结规格加入关键路径 requests 和 clearance_mm。真实投板开启 require_outline_and_drill。
- **check-placement** 输入 components 位号字典或带 ref 的数组，坐标 x_mm/y_mm，角度 rotation，面别 side/layer，封装 footprint；若含取证脚本导出的 mil 制 outline，同时按圆或旋转矩形焊盘实际轮廓核查未悬空落在板框外（pad_outside_outline，实际触边的邮票孔放行）。vias 与 pads 使用板上绝对毫米坐标和 net（PCB 网名匹配大小写不敏感），PCB 与原理图均采用 y-UP（+Y 向上）、+rotation 逆时针 CCW（注意原生 `["R", x, y, w, h]` 的 `(x, y)` 为左上角，Y 区间为 `[y-h, y]`）。三点有向面积和焊盘旋转共用该右手系。每个过孔必填正数 diameter_mm，按外圆检查全部焊盘，包括 smd:false 通孔盘。普通贴片同网压孔报 via_in_smd_pad；同网仅通孔盘或已确认的 epad:true 可放行。按外圆与旋转矩形或圆形焊盘的接触判断，圆焊盘给 shape=circle 和 diameter_mm。矩形焊盘给 width_mm/height_mm、rotation。three_point_check 给有序 points（name/x_mm/y_mm）与 expected_sign（±1）。候选 candidates 含 angle、segments（每根飞线两端的毫米坐标）；只比较已通过机械与关键回路筛选的朝向。
- **check-copper** 的 requests 含 id、net、layer、start_mm/end_mm、max_mm、plane_layer、plane_net；lines 的 start/end 用 mil；fills 取重灌实测图形，含 pour_id、layer/net/filled/loops 与 unit_mil，首圈为闭合外框，余圈为孔。同网 vias 提供 x/y（mil）或 x_mm/y_mm，可用 layers 限定层跨。异层终点用 end_layer；plane_layers 按走线层号指定参考层。check_angles 检查小于 134.5° 的内角；cutouts_mm 或 cutouts_mil 配合 clearance_mm、width_mil 与 diameter_mm 检查槽孔净距。 无完整地平面的双面低速混布板可在对应 requests 项显式设 allow_split_reference: true 与非空 split_reason；工具仍实测线长，保留 reference_continuous: false，并在 warnings 中披露豁免。
- 用[只读制造导出脚本](scripts/export_fab_assets.js)读取 Gerber、BOM、CPL 与画布原点。BOM/CPL 须显式指定 fileType='csv'，CPL 单位选 mm；省略格式会得到 XLSX。
- **check-fab** 的 stackup 用原生层号（顶 1、底 2、内层从 15 起）。components 按位号给 smd_pads（按 top/bottom 的预期数量）、side、x_mm/y_mm、mpn/lcsc（无商城编号的自建或客供料保留有效 mpn 并注明非空 no_lcsc_reason，且 BOM 供应商料号须为空）；极性或非对称件给 polarized/asymmetric 及 pin1_rotation。dnp、bom_exclude 按冻结清单。部分关钢网时同时给 no_paste_reason 和 no_paste_pads（各面获批免开的焊盘数量），保留其余焊盘计数。columns 可显式映射表头。钢网开口过量时 warnings 提示检查分窗 EPAD 是否掩盖漏开。核原始 CPL 时免贴位号残留阻断；显式传 --out-clean-cpl 时以净化副本核验交付，原表保留。
