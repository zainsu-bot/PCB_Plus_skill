# 工具、出处与边界

按[版本锁](official.lock)使用技能目录旁的 `.pcb-plus-official/` 缓存（可通过 `PCB_PLUS_OFFICIAL_DIR` 指定，用 `sync_official.py --check` 校验）。因为官方子技能已迁出宿主顶层技能发现目录，各阶段执行前必须显式读取下表对应的官方子技能入口文件，并在台账 `official` 登记实际调用仓库与锁定 commit。

## 锁定官方子技能清单（10/10 全量引用）

| 官方仓库（`official.lock`） | 必读入口（相对于 `.pcb-plus-official/`） | 适用阶段与强制/按需边界 |
|---|---|---|
| `easyeda-api-skill` | `.pcb-plus-official/easyeda-api-skill/SKILL.md` | 第 3–9 步必查：120+ SDK 类/枚举/接口签名、Bridge 服务与源格式参考 |
| `easyeda-cli-skill` | `.pcb-plus-official/easyeda-cli-skill/SKILL.md` | 第 3–9 步 CLI 通道必读：`detect-easyeda-cli`、`doctor`、`doc api/format` 与命令行驱动规范 |
| `easyeda-client-cli` | `.pcb-plus-official/easyeda-client-cli/cli-for-ai.md` | 第 3–9 步内置 CLI（V4.1.70+）运行时命令发现、会话管理与 V3 单位体系（配合 `README.md`） |
| `eext-run-api-gateway` | `.pcb-plus-official/eext-run-api-gateway/README.md` | 第 3–9 步 GUI Bridge 通道配套：编辑器 `49620-49629` 端口握手、自动重连与 `/execute` 网关扩展 |
| `easyeda-enhanced-schematic-skill` | `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md` | **第 4 步强制加载并执行**：模块框、间距、第 143 行起方向与 10 单位标准扇出（旗标/端口）；缺失或跳过阻断写入 |
| `easyeda-schematic-review-skill` | `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md` | **第 5 步强制加载并执行**：`scripts/review.mjs` 只读 `.enet`/live/cli 确定性规则审查与报告 |
| `easyeda-eprj3-skill` | `.pcb-plus-official/easyeda-eprj3-skill/SKILL.md` | 第 3–8 步本地 `.eprj3` 几何与检查：`build.js --geometry/--plan`、`erc.js`、`lint-layout.js`、`drc.js`、`netcheck.js` |
| `easyeda-format-skill` | `.pcb-plus-official/easyeda-format-skill/SKILL.md` | 第 3–8 步只读解析 `.esch2/.epcb2/.esym2/.efoo2` CRDT 行格式，以及派生符号/封装源码 `validate.js` 格式核验 |
| `extension-dev-skill` | `.pcb-plus-official/extension-dev-skill/SKILL.md` | 第 3–9 步 SDK 类型闭包查询（`scripts/eda-api.js`、`recipes/` 场景参考）；新建/打包 `.eext` 插件须负责人另行点名 |
| `spice-model-skill` | `.pcb-plus-official/spice-model-skill/SKILL.md` | 第 4–5 步按需点名仿真：基于原厂手册提取参数、构建并校验原生 `ngspice` 器件与电路模型 |

DeepPCB 等外部自动路由服务不在官方锁内，须负责人另外点名。

| 步骤 | 原生能力与官方子技能组合 | 编辑器辅助及边界 |
|---|---|---|
| 3 | `easyeda-api-skill`、`easyeda-cli-skill`、`easyeda-client-cli`、`eext-run-api-gateway`、`easyeda-format-skill`、LIB_*、search/pins | [AI器件3D模型生成器](https://ext.lceda.cn/item/oshwhub/eext-device-model-generator)只辅助外形检查；`extension-dev-skill` 查类型闭包 |
| 4 | **强制** `easyeda-enhanced-schematic-skill`、单一写通道（Bridge 或 CLI；`.eprj3` 配 `easyeda-eprj3-skill`）、原生 ERC | [原理图蓝图](https://ext.lceda.cn/item/emberdd/schematic-blueprint)；光绘草图限隔离副本用 [G2PCB](https://ext.lceda.cn/item/darksteel/eext-gerber-import) 与 [PCB转原理图](https://ext.lceda.cn/item/darksteel/eext-pcbtosch-tool)；仿真用 `spice-model-skill` |
| 5 | **强制** `easyeda-schematic-review-skill`、只读导出 `.enet` 网表（按需配 `easyeda-eprj3-skill` `erc.js`/`lint-layout.js` 与 `spice-model-skill`） | eext-signal-absence-detection、eext-power-net-highlighter 提供孤网和桥接电源域检查思路 |
| 6 | `easyeda-api-skill`、`easyeda-cli-skill`、`easyeda-client-cli`、`easyeda-eprj3-skill`（`netcheck.js`）、importChanges、uniqueId 对账、原生 DXF 或边框层 | [DWG 导入器](https://github.com/easyeda/eext-dwg-importer)处理结构 DWG；正向板框不用 G2PCB |
| 7 | `easyeda-api-skill`、`easyeda-cli-skill`、`easyeda-eprj3-skill`（`build.js --geometry`）、位姿与具名焊盘读回 | [PCB器件分组器](https://ext.lceda.cn/item/oshwhub/eext-pcb-component-grouping)（[源码](https://github.com/easyeda/eext-pcb-component-grouping)）；[PCB自动化工具](https://ext.lceda.cn/item/oshwhub/pcb-automatic-tool)；eext-batch-place-components 限机械阵列 |
| 8 | `easyeda-api-skill`、`easyeda-cli-skill`、`easyeda-eprj3-skill`（`drc.js`）、`extension-dev-skill`（`recipes/pcb_*`）、PCB_Drc、原生自动布线、泪滴、缝合地孔 | 规则生成器、差分对助手、等长与回流路径检查；复杂板可在副本评估 KiRouting / FreeRouting |
| 9 | `easyeda-api-skill`、`easyeda-cli-skill`、`easyeda-client-cli`、原生 Gerber/BOM/CPL 导出、设计 → 检查 DFM | [PCB Delivery Export](https://ext.lceda.cn/item/kingmacth/pcb-delivery-export)、Interactive Html Bom、[嘉立创下单检查](https://ext.lceda.cn/item/oshwhub/jlc-order-dfm-checker)；最终核对本机 DFM |

布线工具：[一键等长](https://ext.lceda.cn/item/oshwhub/eext-quick-equal-length)、[回流路径检查](https://ext.lceda.cn/item/jahseh_kyle/return-path-inspector)、[KiRouting](https://ext.lceda.cn/item/oshwhub/kirouting-integration)。

工程外副本与修尾工具：[FreeRouting](https://ext.lceda.cn/item/oshwhub/freerouting-intergration)、[Easy_EDA_PCB_Beautify](https://github.com/m-RNA/Easy_EDA_PCB_Beautify)。

第 8 步原生路由、工程外副本验证及修尾步骤见[布局与布线](layout-steps.md)。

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

- **check-approval** 核验阶段、批准来源与全部输入摘要。第 4 步强制校验 `official` 含 `easyeda-enhanced-schematic-skill`、磁盘锁定 `SKILL.md` 及 `subskills`（或 `--subskill-evidence`）中的版本、路径、SHA256 与执行参数；第 5 步强制校验 `easyeda-schematic-review-skill`。字段与调用方式见[审批规范](review.md)。
- **slice-pdf** 传 PDF、厂商、完整料号、封装与工程外 --out-dir，可选 --pages 2,6,32-34。空文本或扫描 PDF 由人指定页码并核原图。pin_truth、layout_rules 里的 candidates 须对照原文核实。
- **check-library**（或 `check-approval --stage 3` 附 `--library-phase trial|freeze --bom --library-evidence`）核验第 3 步活动工程切换、库选择器类型（`id`/`uuid`/`path`/`sentinel`，禁止把 `project` 哨兵当路径）、保存关闭重开后首件唯一实例与符号/封装/引脚↔焊盘关联，以及同工程/格式/接口下的整份 BOM 逐项冻结；普通第 3 步开工仍用无附加库的 `check-approval --stage 3`。
- [只读原理图取证脚本](scripts/export_schematic_evidence.js) 在第 4 步保存并重载后经 Bridge 或 `lceda-pro invoke --code-file` 执行，读回器件引脚外向朝向、导线折线、电源/地旗标（`netflag`）、信号端口（`netport`）、文本包围盒、网表与原生 ERC。
- **check-schematic** 核验第 4 步锁定子技能执行证据、标准单脚扇出方向与 10 单位（100 mil）长度、符号类型（电源 `NetFlag:Power`、地 `NetFlag:Ground`、同页信号 `NetLabel`、跨页信号 `NetPort`）、多脚局部正交实体直连无悬空尾线、文字与器件体碰撞及重载网表逐脚一致性。同页跨功能框仍按同页要求 NetLabel。确需放宽单脚扇出长度时，在 `fanout_waivers` 按 `位号.脚号` 注明 `length_units` 与非空 `reason`，未说明偏差一律阻断。
- **check-netlist** 支持专业版 components/props/pinInfoMap，或 parts 位号字典加 nets 网名到端点数组（如 U1.1）。仅收含 components 或 parts 的 JSON 网表；跨网双端电阻逐字段解析：已知零欧（含 0R0）按桥接审批；至少有一项已知非零（如 4R7、10K）且无零欧项才按普通电阻放行；阻值未知（如仅封装名 RES_0603）直接阻断。0Ω、电感及磁珠跨网边须逐条列入 --allow-bridged-pair（如 AGND:GND,VBUS:VIN，无序匹配）。
  测试点可用 --allow-single-pin-prefix TP_,TEST_ 显式放行单脚网前缀。parts 中 Value/value（含 props 内字段）用于辨认 0Ω；bridged_domains 列出经两端元件相通的网络组。
- [只读取证脚本](scripts/export_board_evidence.js) 可用 Bridge 或 lceda-pro invoke --code-file 执行。保留绝对坐标与独立原点偏移。核实封装资料后补标数字编号的 EPAD，按冻结规格加入关键路径 requests 和 clearance_mm。真实投板开启 require_outline_and_drill。
- **check-placement** 输入 components 位号字典或带 ref 的数组，坐标 x_mm/y_mm，角度 rotation，面别 side/layer，封装 footprint；若含取证脚本导出的 mil 制 outline，同时按圆或旋转矩形焊盘实际轮廓核查未悬空落在板框外（pad_outside_outline，实际触边的邮票孔放行）。
  vias 与 pads 使用板上绝对毫米坐标和 net（PCB 网名匹配大小写不敏感），PCB 与原理图均采用 y-UP（+Y 向上）、+rotation 逆时针 CCW（注意原生 `["R", x, y, w, h]` 的 `(x, y)` 为左上角，Y 区间为 `[y-h, y]`）。三点有向面积和焊盘旋转共用该右手系。每个过孔必填正数 diameter_mm，按外圆检查全部焊盘，包括 smd:false 通孔盘。普通贴片同网压孔报 via_in_smd_pad；同网仅通孔盘或已确认的 epad:true 可放行。按外圆与旋转矩形或圆形焊盘的接触判断，圆焊盘给 shape=circle 和 diameter_mm。
  矩形焊盘给 width_mm/height_mm、rotation。three_point_check 给有序 points（name/x_mm/y_mm）与 expected_sign（±1）。候选 candidates 含 angle、segments（每根飞线两端的毫米坐标）；只比较已通过机械与关键回路筛选的朝向。
- **check-copper** 的 requests 含 id、net、layer、start_mm/end_mm、max_mm、plane_layer、plane_net；lines 的 start/end 用 mil；fills 取重灌实测图形，含 pour_id、layer/net/filled/loops 与 unit_mil，首圈为闭合外框，余圈为孔。同网 vias 提供 x/y（mil）或 x_mm/y_mm，可用 layers 限定层跨。异层终点用 end_layer；plane_layers 按走线层号指定参考层。check_angles 检查小于 134.5° 的内角；
  cutouts_mm 或 cutouts_mil 配合 clearance_mm、width_mil 与 diameter_mm 检查槽孔净距。 无完整地平面的双面低速混布板可在对应 requests 项显式设 allow_split_reference: true 与非空 split_reason；工具仍实测线长，保留 reference_continuous: false，并在 warnings 中披露豁免。
- 用[只读制造导出脚本](scripts/export_fab_assets.js)读取 Gerber、BOM、CPL 与画布原点。导出格式与单位见[SDK 已知硬坑](sdk-pitfalls.md)。
- **check-fab** 的 stackup 用原生层号（顶 1、底 2、内层从 15 起）。components 按位号给 smd_pads（按 top/bottom 的预期数量）、side、x_mm/y_mm、mpn/lcsc（无商城编号的自建或客供料保留有效 mpn 并注明非空 no_lcsc_reason，且 BOM 供应商料号须为空）；极性或非对称件给 polarized/asymmetric 及 pin1_rotation。dnp、bom_exclude 按冻结清单。部分关钢网时同时给 no_paste_reason 和 no_paste_pads（各面获批免开的焊盘数量），保留其余焊盘计数。
  columns 可显式映射表头。钢网开口过量时 warnings 提示检查分窗 EPAD 是否掩盖漏开。核原始 CPL 时免贴位号残留阻断；显式传 --out-clean-cpl 时以净化副本核验交付，原表保留。
