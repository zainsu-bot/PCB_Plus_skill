# 接棒、建库与原理图

## 接棒完整性核对

先按需求预填推荐值，用选择框集中确认缺失或冲突项。确定手焊样机、嘉立创 SMT 或混装，结合可焊性和密度选择 0603/0805 或 0402；记录单面贴装或允许双面贴装，以及是否优先 SMT 基础库、归并阻容规格减少扩展库换料费。对可编程器件确认首板烧录与日志口采用排针或测试触点、装壳后是否可达；评估关键电源轨 TP 与级间 0Ω 隔离调试电阻。

负责人给定需求、主控及竞品结论。一次核清下列输入；缺项集中追问，禁止猜测。

- 主控完整型号及订购封装后缀；按型号查立创 C 编号候选。
- 输入供电及各电压域。
- 板框尺寸、板厚、双面限高、安装孔、开窗、连接器与防呆切角的固定位置。
- 目标层数与单双面 SMT 工艺。

按[复用规范](../reuse/module-reuse.md)合并负责人 refs/ Demo 与公开参考板、原厂 EVM、本地私房 CBB。公开页遇登录风控即停；收尾最多给一个首选与一至两个备选请负责人导出。

## 第 3 步 · 器件与工程库冻结

开工句：`可以开始：库冻结`。

### 首件试放与批量冻结

普通开工仍按既有入口 `check-approval --stage 3` 取得批准（无需首件证据即可进入第 3 步）。不硬性指定单一工程格式（按宿主与实际需求选用 `.eprj2`、`.eprj3`、`.epro2` 等受支持格式），记录实际创建方式、落盘绝对路径、格式与工程 ID。写库前先向编辑器实时查询活动工程，核对路径、格式与工程 ID 确已切换；打开或创建命令的返回值不能代替活动工程读回。

批量操作前，从本次真实 BOM 选一颗器件与位号做首件试走：先复制库器件到工程库，再用复制所得器件 ID 试放一次。分别记录复制与放置 API 名称及其库选择器 `library`（`kind/value`），严格区分 `id`（非路径库标识）、`uuid`（32 位十六进制或标准 `8-4-4-4-12` UUID）、`path`（已存在带扩展名的绝对路径）与 `sentinel`（仅限明确支持 `'project'` 哨兵的接口填 `"project"`，严禁将 `"project"` 机械传入或拼接成文件系统路径）。
放置后界面若暂时不可见（如源数据接口异步生效），须先重读活动页实例枚举核对位号与实例 ID（重试须记录 `reread_before_retry: true`），避免盲目重放造成重复实例。

保存并完整关闭工程，逐字符用同一路径字符串在新会话重开（防正反斜杠改变 `.eprj2` 活动 UUID），枚举全部画布实例（严禁去重，严禁残留 `R_TEST` 等非 BOM 实例）。
按写入时同一库选择器（`readback_library == copy.library`）读回，核对目标位号恰有 1 个实例且器件/符号/封装、料号及引脚↔焊盘映射与 BOM 完全一致；`invoke` 超时重连须先盘点已落盘差集（`inventory_before_retry: true`），派生件或 `Device.copy` 挂起改走 `Device.create` 须在 `additional_trials` 补验首件重开。
运行 `check-library --phase trial --project <实际路径> --bom bom.json --evidence evidence.json`（或通过 `check-approval --stage 3 ... --library-phase trial --bom bom.json --library-evidence evidence.json` 联合校验）。首件在同一工程、格式及复制/放置接口下通过一次后方可批量处理其余器件；工程、格式或任一接口/库选择器切换均须重新执行首件验证。

收尾冻结前将整份 BOM 逐位号的工程库读回写入 `batch`，运行 `--phase freeze`（`check-library --phase freeze ...` 或 `check-approval --stage 3 ... --library-phase freeze ...`）。首件未过、活动工程未切换、仅会话存在、重复实例、接口切换或 BOM 缺项时，工具返回非零退出码并阻止库冻结，不得提交“请确认库冻结清单”。

`bom.json` 与 `evidence.json` 必须放在工程目录之外且彼此独立。BOM 按位号索引，每项含 `mpn/source_device_id/pins/pads/pin_to_pads`（引脚号与焊盘号为非空唯一字符串列表，映射覆盖全部引脚且每脚至少映射一个有效焊盘）。证据字段如下：

- `created` 记录 `method/path/format/project_id`（`format` 取实际扩展名、省略前导点）。`active` 与 `reopened` 分别记录实时查询的 `path/format/project_id/session`（两会话 ID 必须不同），顶层 `saved: true`、`closed: true` 记录保存与关工程动作，`ref` 为首件位号。
- `copy` 与 `place` 各含 `api/library/device_id`（`library` 含 `kind/value`，`copy` 可选附 `source_library`）。`copy` 另含 `source_device_id/symbol_id/footprint_id`；`place` 另含 `instance_id`（若曾重试须含 `attempts` 与 `reread_before_retry: true`）。
- `reopened` 含 `project_sha256` 与完整枚举数组 `instances`，每项含 `ref/instance_id/mpn/device_id/symbol_id/footprint_id/pins/pads/pin_to_pads`。
- `batch`（`freeze` 必填）含 `path/format/project_id/project_sha256`、实际批量使用的 `copy/place`（`api/library` 须与首件一致）及覆盖整份 BOM 全部位号的 `parts`（每项含 `mpn/source_device_id/device_id/symbol_id/footprint_id/pins/pads/pin_to_pads`）。工程摘要按 `check-approval` 同一 `project_hash` 算法计算。

按五级搜库顺序查整件再拆搜符号与封装。写前先查 `.pcb-plus-official/easyeda-api-skill/SKILL.md` 与 `.pcb-plus-official/extension-dev-skill/SKILL.md`（`scripts/eda-api.js` / `recipes/`），通过已批准的单一通道写工程库（`eext-run-api-gateway` Bridge `/execute`，或 `easyeda-cli-skill` + `easyeda-client-cli` 无头 `invoke` 调 `LIB_*`）。
解析或校验 `esym/efoo` 记录须对照 `.pcb-plus-official/easyeda-format-skill/SKILL.md` 的 `validate.js`。
按[SDK 已知硬坑](sdk-pitfalls.md)关闭重开并核实库件落盘；对本地 `.eprj3` 配合 `.pcb-plus-official/easyeda-eprj3-skill/SKILL.md` 使用 `add-symbol.js` / `add-footprint.js` 等非白名单脚本，须负责人单独点名，事前展示脚本全文与影响范围并获确认。第 3 步改库或读回核验出错时，保留当前库件，停止写入并询问用户。确认前只写工程库；不能直写就上报限制。严禁绕过官方 SDK 手改 `.epcb2/.esch2` 原始记录行。

第一次精读原厂 Datasheet，可用 slice-pdf 切 Pin Configuration、Package Outline。逐脚核死订货后缀、脚号↔脚名↔物理焊盘、Pin 1 极性、安装面与底视镜像。嘉立创 PCB 器件实例无左右镜像字段；顶层需镜像时，在本步或第 7 步布局锁定前派生镜像封装，禁止翻到底层充当镜像。第 7 步改封装须回库冻结并重审原理图。

核对钢网。仅 bom_exclude: true 的免贴触点可默认关钢网，装贴 SMD 焊盘关钢网必须给出 no_paste_reason 和适用焊盘。可提示负责人在编辑器用 AI器件3D模型生成器辅助核对外观。

收尾逐件单列焊盘尺寸/形状、引脚↔焊盘映射、倒装/底视镜像、免钢网理由。**请确认库冻结清单**。

## 第 4 步 · 原理图绘制 + ERC 自检

开工句：`可以开始：原理图绘制`。

1. 整板近似时复制参考页到隔离副本或批准的目标工程，删多余外设，只改差异阻容和接口。
2. 多模块组合优先拷开源板、本地 CBB 或「原理图蓝图」成熟子图。私有网先加通道前缀，如 BUCK1_FB、BUCK2_FB；只改参数与跨块连接。
3. 只有 PCB/光绘时，在隔离副本配合 G2PCB、PCB转原理图或 eext-generate-schematic-from-netlist 得草图。光绘无可靠网络或层映射处记为待核，逐网还原后再改。此处仅接收已有参考，不开展竞品逆向项目。
4. **强制加载并执行官方原理图子技能**：任何原理图写入前，必须加载并执行锁定版本 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md`（配合 `easyeda-api-skill` + `eext-run-api-gateway` Bridge，或 `easyeda-cli-skill` + `easyeda-client-cli` 无头 `invoke`；本地 `.eprj3` 配合 `easyeda-eprj3-skill` 与 `easyeda-format-skill`；点名仿真时加载 `.pcb-plus-official/spice-model-skill/SKILL.md`）。
   - 写前 `check-approval --stage 4` 强制核对台账 `official["easyeda-enhanced-schematic-skill"]`、磁盘锁定 `SKILL.md` 及 `subskills`（或 `--subskill-evidence`）记录的版本、路径、`SKILL.md` SHA256 与执行参数（`fanout_offset_units: 10` 等），缺失或跳过一律阻止写入并报错。
   - 画彩色矩形模块框供第 7 步分组，放冻结件；无头 CLI 放多脚大符号优先 `sch_SourcePrimitiveComponent.add`，内外层 `--timeout` 同步放大。首次放置须读回引脚和连线，异常按[SDK 已知硬坑](sdk-pitfalls.md)处理。改旧图时清除被替代的同网蜘蛛网旧线与旧旗标/端口并读回网络。
5. **标准 10 单位扇出与局部实体连线分工**：严格按 `easyeda-enhanced-schematic-skill/SKILL.md` 第 143 行起的外向方向与 **10 单位（100 mil）** 偏移规则处理全部标准单脚扇出（`rot=0→(x+10,y)`、`rot=180→(x-10,y)`、`rot=270→(x,y-10)`、`rot=90→(x,y+10)`）。
   电源与地一律使用 `createNetFlag("Power"|"Ground", ...)`。
   普通信号按页选择：同一页内分开的同名信号用 NetLabel；跨页才用 `createNetPort`。同页上的功能框仍算同一页。官方子技能默认把信号画成 NetPort 时，同页信号改成 NetLabel。严禁用 85～95 单位裸线贴网络名代替扇出。
   - 同时保留晶振与负载电容、DC-DC 电感/输入输出电容/反馈分压、去耦电容组、RC 复位、上下拉、LED 限流及同侧多脚共地等**多脚块内正交实体直连**，不得将 10 单位误作局部实体直连的长度上限；但局部实体线所有自由端必须落到引脚或合法旗标/端口，禁止悬空尾线。确因局部防撞需调整单脚扇出长度时，须在 `fanout_waivers` 逐脚声明长度与理由。
6. **保存重载与几何/网表双重自检**：空脚按[SDK 已知硬坑](sdk-pitfalls.md)核实并披露；核对位号、标签文字碰撞和图框边界。保存并真实重载后，运行[原理图取证脚本](scripts/export_schematic_evidence.js)与 `check-schematic` 核查子技能执行证据、扇出方向、10 单位长度、符号类型、文字碰撞及重载网表逐脚一致性，且原生 ERC=0（或仅含已核实的无原生 NC 空脚提示并明确披露），方可转入第 5 步审查。ERC 或 `check-schematic` 未过，保留当前图面并停下询问，禁止擅自回滚覆盖。签核前禁止同步 PCB。

## 第 5 步 · 原理图审查与签核

签核前核对 USB、电池、外部电源并接时的切换路径、防反接与倒灌，上电时序、复位和 Boot 脚默认上下拉。线对板、排针排母、FPC 和板边接口按实物公母插接面（Mating Face）核对左右、上下与脚序，再提交选择框签核。

开工句：`可以开始：原理图审查`。

1. **强制加载官方审查子技能** `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md`（台账 `official` 必含 `easyeda-schematic-review-skill`；点名仿真核验时一并加载 `.pcb-plus-official/spice-model-skill/SKILL.md`）：
   给定 `.enet` 用 `--source file`；无头 `eda.js`（`.pcb-plus-official/easyeda-eprj3-skill/SKILL.md`）`search/pins/netlist/sch-drc/screenshot` 虽不主动改图元，打开本地工程前仍须关闭同工程 GUI；打开 `.eprj3` 可能升级文件格式，事前提醒备份。审查报告写工程外。`--mode quick` 只报退出码与各级数量，阅读正文先征得用户同意。运行 `check-netlist` 查单端、拼写近似孤立网、跨电感/磁珠/0Ω 的电源域及 FB/COMP/SW 私有网碰撞；按[SDK 已知硬坑](sdk-pitfalls.md)逐项复核并披露 P0 / P2。
  凡有参考原理图或参考网表输入，必须逐轨输出《参考图 vs 当前图 器件数量与阻容值差异对账表》（核清每条电源轨去耦容值/颗数与复位/配置上下拉阻值；有参考 JSON 网表时加跑 `check-netlist --reference-netlist`，刻意删改对传 `--allow-reference-diff`），严禁静默漏掉参考去耦电容或擅改阻容参数。第 4 步已批准工程可先做纯只读审查。
2. 第二次精读下载到本地的原厂 PDF。每颗 IC 和关键无源件逐项注明具体版本、页码、位号/脚号，核供电去耦、分压公式、使能耐压、启动电平、EPAD 接地、NC/DNC，以及晶振负载电容、功率电感饱和电流、天线匹配。依据独立于模型生成结果。与开源板冲突则交《三方对照审阅单》，并列手册典型接法、参考板接法、本次采用方案及理由。
3. P0/P1 回第 4 步批准范围修清、重检；交精简对账摘要与报告路径，请负责人打开嘉立创工程核实。**请确认原理图**。签核锁网表哈希；只改板框/层叠沿用该签核，改变器件料号、封装或连接关系须退回重审。

参考网络改名时，用 `--reference-net-map` 提供 JSON 对象（参考名 → 当前名）。无源器件跨接的参考网对若缺失，核验会报告并阻断；确属批准差异时，按映射后的网名逐对列入 `--allow-reference-diff`。
