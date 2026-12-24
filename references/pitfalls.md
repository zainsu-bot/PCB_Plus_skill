# 嘉立创 EDA Pro SDK 已知硬坑速查

1. MathPolygon 的 "R" 以左上角为原点，Y 范围为 [y-h, y]。写板框、禁区与覆铜一律用显式 'L' 闭合顶点，再读回包围盒。
2. .epcb2/.esch2 中的 `|||` 是 CRDT 删除墓碑。仅经官方 SDK 改图，禁止裸删记录行。
3. LIB_* 可能只写会话内存。保存、完整关闭工程再重开，核器件、符号与封装 UUID、脚号、盘数和几何。自建多脚符号首次放置若读回 0 引脚，移除该实例、重放并核对引脚与连线。
4. 原生 No-Connect 接口未实现时，逐脚披露合法空脚或由负责人在可见窗口补 NC。0Ω/磁珠同源桥接触发 P0 时，对照批准网对与手册逐条披露，不盲删器件。
5. 无头 importChanges 可能返回 true 但导入 0 个器件。比较同步前后器件/网络计数，失败时改用可见窗口或 Bridge 并核跨文档 uniqueId。
6. 从 2 层升 4/6 层时介质与内铜可能共享 zIndex=1001。只按铜层核顺序；无头物理叠层写入返回 false 时，把压合要求写入制造规格，并在可见窗口或下单 DFM 核实。
7. 规则写回使用 overwriteCurrentRuleConfiguration(current.config)，校验 true 并重读。规则表为 mm，checkDetailed 的间距数值每单位 10 mil（0.254 mm）。
8. 显式调用 getBomFile("bom","csv")、getPickAndPlaceFile("cpl","csv","mm")；省略类型可能得到 XLSX。核实文件头、坐标原点和单位。
9. startAutoRouting 线宽可有约 0.02 mil 量化偏差，网络名可能转为大写。按容差与大小写不敏感方式核对。铺铜前查焊盘口偶发 90° 拐角，对未锁定拐点做 45° 斜切并复核。
10. 符号源文档 `.esym` 中 `PIN.rotation` 记录由端点指向符号本体的内向画线角，而画布扇出须沿远离器件中心的外向方向（`rot=0→+10x`、`180→-10x`、`90→+10y`、`270→-10y`）。编写扇出或取证脚本时对照器件引脚形心校验外向角，避免把短线反插进符号内部。
11. 单文件 `.eprj2` 的活动工程 UUID 由打开时的路径字符串计算，正反斜杠混用会改变活动 UUID；创建、重开与冻结必须逐字符复用同一路径字符串。`LIB_Device.get` 在部分工程格式下不可用，改用 `Device.search` 配合写入时同一库选择器读回。
12. `.eprj2` 内传工程 UUID 调 `Device.copy` 写顶层 `devices` 表，传哨兵 `'project'` 调 `Device.create` 写文档快照，两套视图互不自动同步。几何读回必须绑定写入时的同一 `library` 选择器；半离线 `Device.copy` 挂起或派生改库需切 `Symbol/Footprint + Device.create` 时，在 `additional_trials` 补做该通道首件重开核验。
13. `lceda-pro invoke` 报 `REQUEST_TIMEOUT`（exit 3）只断开 CLI 等待，后台可能已异步落盘；重连后必须先只读盘点已落盘器件并按差集续做（记录 `inventory_before_retry: true`），严禁整批重跑。首件试放须直接用正式 BOM 位号，任何临时非 BOM 实例（如 `R_TEST`）会阻断库冻结。
14. 从零新建工程一律用 `.eprj3` 以彻底规避 `.eprj2` 双库视图割裂。接手旧 `.eprj2` 时，先调 `Device.copy` 写工程 UUID 再调 `sch_SourcePrimitiveComponent.add` 传工程 UUID 会因双视图隔离报 `DEVICE_NOT_FOUND`；直接向 `sch_SourcePrimitiveComponent.add` 传系统库 `libraryUuid` 可自动拷入 `'project'` 快照库并持久化。
15. 在 PCB 画布调 `pcb_PrimitivePad.delete` 删除封装自带焊盘（如传感器禁放铜的中心散热盘）只改临时状态，关工程重开或同步网表后会复活。必须在第 3 步用官方 SDK 建立去焊盘的派生符号与封装并重开核验后再放置，严禁事后解压 `.epro2` 裸删 `.epru` 记录行。
16. `sch_PrimitiveAttribute.createNetLabel` 生成的是属性图元（`Name`/`NET`/`_NETLABEL_`，默认水平 `rotation=0`）而非 `PrimitiveComponent`。`createNetFlag` 的 `Power` 旗 `0°` 朝上、`Ground` 旗 `0°` 朝下，扇出外向角为 `outward` 时应传 `Power: (outward - 90) % 360`、`Ground: (outward + 90) % 360`。
