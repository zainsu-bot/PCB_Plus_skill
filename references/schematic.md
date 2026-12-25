# 原理图绘制与审核

## 第 4 步 · 原理图绘制 + ERC 自检

开工句：`可以开始：原理图绘制`。

1. **强制确认并执行官方原理图子技能**：任何原理图写入前，必须确认 `.pcb-plus-official/easyeda-enhanced-schematic-skill/SKILL.md` 存在并加载执行（配合 `easyeda-api-skill` + `eext-run-api-gateway` Bridge，或 `easyeda-cli-skill` + `easyeda-client-cli` 无头 `invoke`；本地 `.eprj3` 配合 `easyeda-eprj3-skill` 与 `easyeda-format-skill`；点名仿真时加载 `.pcb-plus-official/spice-model-skill/SKILL.md`）。
   - 写前可用 `check-official --stage 4` 核实所需官方子技能存在，缺失或跳过一律阻止写入并报错。
2. 整板近似时复制参考页到隔离副本或批准的目标工程，删多余外设，只改差异阻容和接口。
3. 多模块组合优先拷开源板、本地 CBB 或「原理图蓝图」成熟子图。私有网先加通道前缀，如 BUCK1_FB、BUCK2_FB；只改参数与跨块连接。
4. 只有 PCB/光绘时，在隔离副本配合 G2PCB、PCB转原理图或 eext-generate-schematic-from-netlist 得草图。光绘无可靠网络或层映射处记为待核，逐网还原后再改。此处仅接收已有参考，不开展竞品逆向项目。
5. 画彩色矩形模块框供第 7 步分组，放冻结件；无头 CLI 放多脚大符号优先 `sch_SourcePrimitiveComponent.add`，内外层 `--timeout` 同步放大。首次放置须读回引脚和连线，异常按[SDK 已知硬坑](pitfalls.md)处理。改旧图时清除被替代的同网蜘蛛网旧线与旧旗标/端口并读回网络。
6. **标准 10 单位扇出与局部实体连线分工**：严格按 `easyeda-enhanced-schematic-skill/SKILL.md` 第 143 行起的外向方向与 **10 单位（100 mil）** 偏移规则处理全部标准单脚扇出（`rot=0→(x+10,y)`、`rot=180→(x-10,y)`、`rot=270→(x,y-10)`、`rot=90→(x,y+10)`）。
   电源与地一律使用 `createNetFlag("Power"|"Ground", ...)`；注意嘉立创 `Power` 旗默认 `0°` 朝上、`Ground` 旗默认 `0°` 朝下，外向角为 `outward` 时应传 `Power: (outward - 90) % 360`、`Ground: (outward + 90) % 360`（勿照抄 `flagRot = pinRot` 导致横躺倒置）。
   普通信号按页选择：同一页内分开的同名信号用 `createNetLabel`（属性层生成默认 `rotation=0` 水平标签，取证脚本自动归入 `netlabel`）；跨页才用 `createNetPort`。同页上的功能框仍算同一页。官方子技能默认把信号画成 `createNetPort` 时，同页信号改成 `createNetLabel`。严禁用 85～95 单位裸线贴网络名代替扇出。
   - 同时保留晶振与负载电容、DC-DC 电感/输入输出电容/反馈分压、去耦电容组、RC 复位、上下拉、LED 限流及同侧多脚共地等**多脚块内正交实体直连**，不得将 10 单位误作局部实体直连的长度上限；但局部实体线所有自由端必须落到引脚或合法旗标/端口，禁止悬空尾线。确因局部防撞需调整单脚扇出长度时，须在 `fanout_waivers` 逐脚声明长度与理由。
7. **保存重载与几何/网表双重自检**：空脚按[SDK 已知硬坑](pitfalls.md)核实并披露；核对全部器件均落在图纸边框（`sheet_bbox`）内并避开右下角标题栏，消除位号与标签文字碰撞。保存并真实重载后，直接将[原理图取证脚本](../scripts/export_schematic_evidence.js)原始输出交 `check-schematic`（禁手改取证 JSON）。
   原生 ERC 零电气错误且零电气告警（纯商城属性匹配提示 `ATTRMATCHCODE` 降级记入 `warnings` 披露）且 `check-schematic` 返回 `ok: true`，方可转入第 5 步审查。任一检查未过（即便在连续完成授权下）必须立即停下保留图面并询问负责人，**严禁 `check-schematic` 未过仍强行同步 PCB**。

## 第 5 步 · 原理图审查与签核

签核前核对 USB、电池、外部电源并接时的切换路径、防反接与倒灌，上电时序、复位和 Boot 脚默认上下拉。线对板、排针排母、FPC 和板边接口按实物公母插接面（Mating Face）核对左右、上下与脚序，再提交选择框签核。

开工句：`可以开始：原理图审查`。

1. **强制加载官方审查子技能** `.pcb-plus-official/easyeda-schematic-review-skill/SKILL.md`（可用 `check-official --stage 5` 核实存在；点名仿真核验时一并加载 `.pcb-plus-official/spice-model-skill/SKILL.md`）：
   CLI 审查前记录会话清单。invoke 超时后停止后续阶段，保留命令、stderr、退出码及前后会话差异。渲染端可能仍在运行，先确认调用结束。只清理由本次任务创建且确认无未保存更改的临时会话，无法确认时保留现场。
   排除会话冲突后，可在副本上加 `--invoke-timeout 180000` 重试一次。仍超时记为受阻。同版真实导出的 .enet 可单列文件审查结果，不能回填 CLI 通过。
   给定 `.enet` 用 `--source file`；无头 `eda.js`（`.pcb-plus-official/easyeda-eprj3-skill/SKILL.md`）`search/pins/netlist/sch-drc/screenshot` 虽不主动改图元，打开本地工程前仍须关闭同工程 GUI；打开 `.eprj3` 可能升级文件格式，事前提醒备份。审查报告写工程外。`--mode quick` 只报退出码与各级数量，阅读正文先征得用户同意。运行 `check-netlist` 查单端、拼写近似孤立网、跨电感/磁珠/0Ω 的电源域及 FB/COMP/SW 私有网碰撞；按[SDK 已知硬坑](pitfalls.md)逐项复核并披露 P0 / P2。
  凡有参考原理图或参考网表输入，必须逐轨输出《参考图 vs 当前图 器件数量与阻容值差异对账表》（核清每条电源轨去耦容值/颗数与复位/配置上下拉阻值；有参考 JSON 网表时加跑 `check-netlist --reference-netlist`，刻意删改对传 `--allow-reference-diff`），严禁静默漏掉参考去耦电容或擅改阻容参数。第 4 步已批准工程可先做纯只读审查。
2. 第二次精读下载到本地的原厂 PDF。每颗 IC 和关键无源件逐项注明具体版本、页码、位号/脚号，核供电去耦、分压公式、使能耐压、启动电平、EPAD 接地、NC/DNC，以及晶振负载电容、功率电感饱和电流、天线匹配。依据独立于模型生成结果。与开源板冲突则交《三方对照审阅单》，并列手册典型接法、参考板接法、本次采用方案及理由。
3. P0/P1 回第 4 步批准范围修清、重检；交精简对账摘要与报告路径，请负责人打开嘉立创工程核实。**请确认原理图**。签核锁网表哈希；只改板框/层叠沿用该签核，改变器件料号、封装或连接关系须退回重审。

参考网络改名时，用 `--reference-net-map` 提供 JSON 对象（参考名 → 当前名）。无源器件跨接的参考网对若缺失，核验会报告并阻断；确属批准差异时，按映射后的网名逐对列入 `--allow-reference-diff`。
