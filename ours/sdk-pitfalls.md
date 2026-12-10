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
