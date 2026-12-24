# 开源社区与原厂方案复用（开工必读）

本文件为 [SKILL.md](../SKILL.md) 强制前置规范；未获负责人放行本步开工前，严禁写工程库或画布。核心铁律：**开工前必须先去芯片原厂与开源硬件社区找现成工程，能复用成熟设计就不要从头自己造**；插件与自动算法只补无参考空白。

外部资料由[检索 Agent](../agents/research.md)统一收集，以下涉及 CBB 在线查询、工程导入、另存、转换、库和画布操作的步骤只由主 Agent 执行。检索 Agent 只读主 Agent 提供的本地导出件。

## 一、开工必搜 · 原厂 Demo 与开源工程（强制前置）

进入第 3 步建库前按以下优先级主动检索。已有本地工程且确认直接按 `level_1/level_2` 复用时，可用 `local_refs` 或 `local_cbb` 的工程文件路径（CBB 须先导出工程副本）作为 `query` 和 `selected_source`，免重复外搜。仅有本地资料、手册或不兼容工程不能豁免。

1. **第一优先：立创开源广场（`oshwhub.com`）整板或大功能现成工程**：分别按关键元器件完整型号、系列简称、整机功能单独检索立创开源广场，优先找同芯片、同封装、同层数的嘉立创 EDA 专业版/标准版验证工程，可直接导入为 `.eprj3` 工作副本复用。
2. **第二优先：芯片原厂官方 Demo / EVM**：按完整型号检索原厂评估板（EVM / Demo Board）、Application Note 参考原理图与 Datasheet Layout Example，用于仲裁电路正确性与关键回路摆法。
3. **第三优先：GitHub 开源硬件与本地 `refs/` / CBB 库**：检索 GitHub 开源工程（KiCad/Altium 等）及负责人提供的 `refs/`、本地复用图块库（`eda.lib_Cbb.search`，BETA 接口，切工程前先保存并备份当前工程）。
   - 原生 `.epro/.epro2/.eprj2/.eprj3` 只在工程外副本只读解析或另存为独立 `.eprj3` 副本再改；Altium、KiCad、标准版工程用 `SYS_FileManager.importProjectByProjectFile` 在隔离临时目录转换并核对网表、焊盘与层映射，**严禁直接导入目标活工程**。
   - **找到高匹配完整工程严禁私自降级 `level_3` 重画**：若在立创开源广场搜到高匹配完整工程，但公开网页受登录/风控限制无法无头直下 `.epro2` 时，**必须立即停下**（禁止硬绕验证，也禁止不问负责人就直接填 `level_3` 从头手画），给出 1 个首选链接（最多附 1～2 个备选）请负责人导出工程文件到 `refs/` 后直接按 `level_1 / level_2` 复用。

### 外部参考工程排雷准入

开源社区存在未打样草稿，复用前必须对照芯片官方 Datasheet 筛查：
- **优先采用**：原厂 EVM、有实物打样测试记录、芯片封装后缀一致、目标层数一致、去耦/晶振/功率环路与顶底地回流合理的工程。
- **直接降级或淘汰**：无打样记录且 ERC/DRC 报错严重、引脚或封装镜像画反、Cin 远离芯片或 FB 穿电感底的布局，以及把四层内电层方案硬塞进两层却无回流走廊的铜皮。

### 强制交付《参考源采用清单》（`reuse` 证据）

第 3 步库冻结前，必须按板上的每个核心功能块输出《参考源采用清单》，并写入 `check-reuse`（及 `check-library --phase freeze` 的 `reuse` 字段）校验，未检索或漏项直接阻断冻结：

- 每块必填 `block`、非空 `refs`（该块位号）、`searches`、`level`、`reason` 和 `selected_source`（仅 `none_found` 可省略来源）。先运行 `check-reuse --plan reuse.json --bom bom.json`。无 BOM 的预检无法核对元器件覆盖情况，冻结必须带 BOM。
- 本地直接复用的路径相对于清单文件，必须指向现有非空工程文件（.epro、.epro2、.eprj2、.eprj3、.kicad_pro、.PrjPcb）或含唯一 .eprj3 索引的目录。冻结时检查其位于目标工程目录之外。仅凭 CBB 标识、手册、空文件或目标工程自身不能豁免。
- 先查立创站内（`source: oshwhub, route: internal`），再用搜索引擎限定域名（`source: oshwhub, route: site`，`query` 含独立词 `site:oshwhub.com`）。另查 `vendor_demo` 或 `github`。所有渠道记录实际 `source/query`。登录受限、验证码或超时标记 `status: blocked`，不得算作零命中。交负责人链接，补查成功后更新为 `ok`，或取得真实工程后走本地直接复用。
- 两条立创渠道合计至少三类独立查询，每条记录 `kind`。① `model` 单搜一个块内完整 MPN，可加中英文双引号。所有功能块合计须覆盖 BOM 中 U、IC、Q 加数字的位号，各块逐一核对，其他关键元器件用 `key_refs` 补充（须属于 `refs`）。② `family` 单搜已查型号中的连续简称，不能与完整料号相同。③ `function` 搜整机功能或模块俗称，不夹带料号或已填简称。组合搜索可另作补充，不能代替独立查询。
- 立创每条 `results` 列出项目 HTTPS 详情页，无命中填空数组。GitHub 和原厂候选也列入对应查询的 `results`。全部链接去重后逐一写入 `candidates`（无候选填空数组），记录 `url/match/analysis`。按型号、封装、功能、层数、工程可用性及验证记录说明适配范围与淘汰原因。对照时忽略 www、尾斜杠、查询串及片段。
- `level_1/2` 选择已评估的候选链接。有完整适配的 `high` 时必须优先选用，否则可选可迁移的 `partial`。禁止采用 `pending`（待获取或待核实）或 `rejected`（已淘汰）。存在 `high` 或 `pending` 时禁止降级。型号相同仍需核实工程内容。
- `level_3` 与 `none_found` 每次立创查询另交独立 UTF-8 存档（`capture`，.txt/.md，路径相对清单或内嵌清单的 evidence.json）。查询原文独占一行，另行保存结果摘录或零命中提示，`excerpt` 至少四字符且不得截取查询词。全文含正文及 Markdown 中的立创详情链接须与该次 `results` 一致。离线比对无法证明原文真伪或技术判断正确。
- 负责人导出已查到的工程后，保留所有原始检索和候选。新版本追加 `{"source":"local_refs","query":"../../refs/example.epro2","source_url":"https://oshwhub.com/example/board"}`，`selected_source` 填同一本地路径。只有一个可选候选时可省略 source_url。核实后才更新候选状态，优先 high。下载受阻与查询失败分开记录，失败查询保留旧版并补查，禁止将失败改写成成功。
- 各级凡填写 capture 都会检查。外部清单与内嵌 reuse 不可同时提交。独立交接须按交接规范记录清单摘要，旧证据未带摘要时仅重验当前内容，无法证明与上次清单一致。
- 立创查询记录示例（字段示意，执行时替换为真实结果）：
  ```json
  {"source":"oshwhub","route":"site","kind":"function","query":"site:oshwhub.com 温湿度计","results":["https://oshwhub.com/example/board"]}
  ```
- 采用等级如下
  1. `level_1`（**迁移原理图、相对摆位与顶底分工/主干铜**）：芯片封装后缀、层叠和关键回路兼容（含成熟双层开源板的顶层信号+底层电源/地分工）。
  2. `level_2`（**迁移原理图与相对摆位，按目标层叠重布走线**）：拓扑与封装兼容，但层数或板框结构差异大。
  3. `level_3`（**仅复用电路拓扑与阻容参数**）：仅有原厂手册典型应用图或 PDF 示意图，无现成工程文件。
  4. `none_found`（**检索后确无可用现成方案，降级自建**）：必须保留各渠道真实检索词，并在 `reason` 写明未命中或淘汰的具体原因，**严禁不搜直接填自建**。

## 二、一次快照，贯穿三步搬运（第 4 / 7 / 8 步）

原理图整页、子图、反推草图与局部新增的顺位见[原理图绘制](schematic.md)。对 `level_1` / `level_2` 参考工程执行“提取一次、分步落地”：

- **提取一次**：只读参考工程副本，以块内主芯片为局部锚点 `(0,0)`，记录器件角色、相对位姿、**顶底层信号与电源走线分工**，以及四项映射（源实例→目标实例、源焊盘→目标焊盘、源网络→目标网络、源层→目标层）。对 `level_1` 同步记录电源主干粗线、敏感短回路、过孔阵列，区分铺铜 `Pour`（`PCB_PrimitivePour`）与实心铜区 `Region` 的完整轮廓（外边界、内孔、避让挖空）。
- **第 4 步 搬原理图**：整板近似直接基于参考页删改差异外设；多模块组合拷成熟子图并给私有网加通道前缀（如 `BUCK1_FB`），不漏参考去耦电容与上下拉阻容。
- **第 7 步 搬相对摆位**：按主芯片锚点整块四向（0°/90°/180°/270°）旋转对齐目标连接器与板框，同型号不同封装后缀不硬搬，大封装阻容电感外推防撞；本步不写铜线、过孔或铺铜。详见[布局与布线](layout.md)。
- **第 8 步 搬顶底分工与主干铜**：优先沿用成熟参考板已验证的**顶底电源/差分/地层分工**（例如成熟双层板在底层走局部电源主干、顶层保差分对净空，避免脱离参考把全部网络硬塞在同一层压到连接器安装槽）。
  对 `level_1` 在布局锁定后按主芯片最终位姿变换快照，逐支核对两端焊盘无越界、截断或碰撞后再迁主干铜与过孔阵列，Pour 在目标板重灌并核对 DRC 与电源连通性；无法可靠映射的支路降为参考重布。

## 三、单颗元器件五级搜库与派生改库

1. **前四级整件复用**：先查当前工程库同料号已核验件 → 个人库/收藏库/团队库 → 系统库（`eda.js search --q/--lcsc`、`lib_Device.getByLcscIds`，用 `eda.js pins` 与封装几何对照 Datasheet 核脚序、焊盘尺寸与 Pin 1）→ 已入选开源参考工程自带库（完全吻合直接引用）。
2. **第五级拆库派生**：整颗 `LIB_Device` 缺失或局部有差异时，结合 `.pcb-plus-official/easyeda-api-skill/SKILL.md` 与 `.pcb-plus-official/easyeda-cli-skill/SKILL.md`，用 `LIB_Symbol.search` / `LIB_Footprint.search` 找最近似基底，另存 `*_MOD`、`*_MIRRORED` 或 `*_INVERTED`，只改差异脚、局部焊盘、EPAD 或定位孔。
   解析或结构化修改 `esym/efoo` 对照 `.pcb-plus-official/easyeda-format-skill/skill_zh-cn/SKILL.md` 的 `validate.js`，绑定新 UUID 后从工程实例独立读回。
3. **工程库读写与落盘核验**：确认前派生件只写当前工程库（[内置 MCP 或 CLI](ecosystem.md) 的 `invoke`，浏览器版按需走 Gateway V2；本地 `.eprj3` 使用 `.pcb-plus-official/easyeda-eprj3-skill/SKILL.md` 的 `add-symbol.js` / `add-footprint.js` 须负责人单独点名确认）。
   严格遵守[SDK 已知硬坑](pitfalls.md)：不把 `'project'` 哨兵当文件路径，`.eprj2` 内读写绑定同一库选择器，保存、完整关闭工程并逐字符用原路径重开核实。确认后方可按无冲突新名沉淀进个人库或本地 CBB。
4. **自建兜底**：仅当规则触点阵列用少数手册尺寸即可精确生成，或近似件槽孔/阻焊/钢网偏移难以安全剥离时才按 Datasheet 参数化自建，并分别记录符号库与封装库搜过的关键词及自建理由。
