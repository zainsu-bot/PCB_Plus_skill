# 阶段确认、写通道与证据

## 阶段确认

宿主提供结构化选择框、交互提问或弹窗时优先调用：首项预填推荐方案并附简短理由，同时提供调整与暂缓选项，集中询问本轮未决项；无选择框时列出文本选项供明确回复。预选、超时均不构成放行。接棒偏好、每步开工与收尾、层叠、布线规划、Pin/Gate Swap、importChanges、删改人工铜及非常规写盘均须先获负责人明确确认。

| 步骤 | 名称 | 开工句 | 收尾 |
|---|---|---|---|
| 3 | 器件与工程库冻结 | 可以开始：库冻结 | 请确认库冻结清单 |
| 4 | 原理图绘制 + ERC 自检 | 可以开始：原理图绘制 | 转入第 5 步审查 |
| 5 | 原理图审查与签核 | 可以开始：原理图审查 | 请确认原理图 |
| 6 | 板框与机械锁定 | 可以开始：板框机械 | 请确认板框机械 |
| 7 | 分区摆件与整板布局评审 | 可以开始：摆件 | 请确认这一区摆件 / 请确认布局 |
| 8 | 规则驱动布线 + 铺铜 + DRC | 可以开始：布线 | 请确认 PCB |
| 9 | 投板资料导出与 DFM 终审 | 可以开始：投板资料 | 请确认制造文件 |

- **第 8 步布线规划**：审第 8 步前须确认负责人已看过并同意与当前网表、锁定位姿及工艺基线一致的四段式《布线规划单》（含 `fanout_and_vias`、`corridors_and_return.gnd_return_corridor`、`routing_split` 及 `constraints` 中的 `expected_stackup`、`allowed_sides`、`allowed_copper_layers`、`min_width_mil`、`min_via_diameter_mm`、`min_via_hole_mm`）。网表、摆位或层叠换版后须重新确认。
- **局部返修**：明确返修目标与动作（如 `确认局部返修 [U1, C5]：调整晶振旁路位置`），第 8 步布线返修不含挪动已锁定器件。整版删铜、用备份覆盖活工程及最终 DFM 投板放行须由负责人当轮明确确认。
- **连续执行熔断与取证完整性**：即便负责人授权“各项检查通过后连续完成”，也仅在当步核验器退出码为 `0`（`ok: true`）时才可推进下一步；任一核验命令失败立即熔断停机并上报，严禁带病跨进下一阶段，严禁手写脚本二次篡改 `export_schematic_evidence.js` / `export_board_evidence.js` 的原始输出 JSON，严禁手拼非原生 `BOM.csv` 或裸删 `.epro2/.epru` 记录行。
- **官方子技能检查**：不锁定官方仓库版本或 commit，仅确保 `.pcb-plus-official/` 中存在本步所需的官方子技能入口文件（全量清单见[生态工具](ecosystem.md)，可用 `sync_official.py --check` 或 `verify_pcb_plus.py check-official` 核实）。其中第 4 步必有 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md`，第 5 步必有 `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md`。

## 写通道

- 桌面版按[连接规范](ecosystem.md)使用内置 MCP 或 CLI，写前查活动工程、会话和文档。已有目标 GUI 会话时优先复用，禁止另开同工程写入或擅自关闭用户窗口。打开旧工程可能触发升级，提前备份。
- `doctor`、`search`、`pins`、`netlist`、`sch-drc`、`screenshot` 按只读范围使用。截图输出工程外，封装尺寸由几何读回；调用未熟 API 前用 `extension-dev-skill` 的 `scripts/eda-api.js` 查类型定义，只读核查记录行对照 `easyeda-format-skill`，仿真建模须点名启用 `spice-model-skill`。
- `easyeda-eprj3-skill` 在从零新建 `.eprj3` 及已放行阶段常规使用 `init.js`、`build.js`（`--geometry / --plan / --schematic-only / --report`）、`erc.js`、`lint-layout.js`、`drc.js`、`netcheck.js`。其余增量直接改记录脚本须点名。
- `importChanges`、删改人工铜、非常规写盘前展示完整脚本、方法与影响对象，获确认后再执行。
- 无头 `route` / `pour` 和 `run --save` 须点名并匹配当前可写阶段。路由参数、保护对象、停机出口见[第 8 步](layout.md)。
- 故障时保留现场。获负责人同意覆盖前先另存当前工程并记录 SHA256。底层读写限制见[SDK 硬坑](pitfalls.md)。

## 证据与结论

`check-netlist` 仅收含 `components` 或 `parts` 的 JSON 网表；跨网双端电阻须有非模板阻值或型号。0Ω、电感及磁珠跨网边须逐条列入 `--allow-bridged-pair`（如 `AGND:GND,VBUS:VIN`，无序匹配）；有参考网表时传 `--reference-netlist` 核对同网对去耦及上下拉阻容，已确认的参数变更列入 `--allow-reference-diff`。
`check-placement` 每个过孔必填正数 `diameter_mm`，按外圆检查全部焊盘，包括 `smd:false` 通孔盘（PCB 网络名匹配大小写不敏感）。普通贴片同网压孔报 `via_in_smd_pad`；同网仅通孔盘或已确认的 `epad:true` 可放行。
`check-copper` 自动布线前传 `--pre-autoroute` 核查零铺铜，铺铜后核查不存在未灌满的空铺铜壳（`unpoured_copper_region`），兼容原生自动布线器大写网名及网格量化容差（线宽 0.05 mil、孔径/外径 0.003 mm）。

| 证据 | 能支持的结论 |
|---|---|
| 开源/原厂检索与工程实例重开读回（`check-reuse` + `check-library --phase trial\|freeze`） | 已在开工前完成原厂 Demo 与立创开源广场/GitHub 检索并锁定采用等级，活动工程已切换，整份 BOM 指向落盘库件且引脚↔焊盘一致 |
| 重载后 `export_schematic_evidence.js` + `check-schematic` 通过 | 所需 `easyeda-enhanced-schematic-skill` 已就位，10 单位扇出、符号类型、局部直连、防撞及网表一致 |
| 本地原厂手册版本、页码、逐脚核对与三方对照单 | 器件及关键无源外围有独立依据 |
| 三个不共线具名特征及手性、四向线束比较 | 刚体结构/镜像封装方向正确，成组接口顺接 |
| 第 7 步基线与第 8 步实际位姿比对 | 位置、角度、板面及封装在容差内一致 |
| 负责人手调说明及新读回坐标 | 本次手调后的续布基线 |
| 重灌后 DRC 与预期电源焊盘实际连通 | 本版铜区避让后仍接到预期电源脚 |
| `quick` 退出码与数量 | 该次运行的各级数量；读正文须另获同意 |
| 写入脚本与作业记录 | 预期写入内容；实际结果须读回 |
| VLM 位号、视图、坐标、待核问题 | 人工复查线索，不单独放行 |

制造结论分三级：

1. 仅证实导出文件存在且非空：**文件齐套**。
2. 同版 `check-fab` 全绿：**文件齐套，自有只读光绘/钢网/贴片表核验通过（待嘉立创 DFM 终审）**。开口总量无法证明每个开口的位置。
3. 前述核验通过且负责人确认嘉立创 DFM 终审无阻断，才记录**最终投板放行**。

## 统一回执

```text
步骤 / 工程 / 输入基线：
自动检查：工具、退出码、数量及报告路径
证据：真实重载读回 / 原厂手册页 / 本次导出与核验报告
未决：受阻网络、位置、备选方案与负责人决定
结论及本步收尾语：
```
