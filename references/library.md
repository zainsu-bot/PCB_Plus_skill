# 接棒与器件建库

## 接棒完整性核对

先按需求预填推荐值，用选择框集中确认缺失或冲突项。确定手焊样机、嘉立创 SMT 或混装，结合可焊性和密度选择 0603/0805 或 0402；记录单面贴装或允许双面贴装，以及是否优先 SMT 基础库、归并阻容规格减少扩展库换料费。对可编程器件确认首板烧录与日志口采用排针或测试触点、装壳后是否可达；评估关键电源轨 TP 与级间 0Ω 隔离调试电阻。

负责人给定需求、主控及竞品结论。一次核清下列输入；缺项集中追问，禁止猜测。

- 主控完整型号及订购封装后缀；按型号查立创 C 编号候选。
- 输入供电及各电压域。
- 板框尺寸、板厚、双面限高、安装孔、开窗、连接器与防呆切角的固定位置。
- 目标层数与单双面 SMT 工艺。

按[独立检索与交接](../agents/research.md)和[复用细则](reuse.md)在开工前安排检索芯片原厂 Demo/EVM、立创开源广场（oshwhub.com）、GitHub 开源工程及本地 `refs/` 与 CBB，禁止未检索直接从头自造。公开页遇登录风控即停；收尾最多给一个首选与一至两个备选请负责人导出到 `refs/`。

## 第 3 步 · 器件与工程库冻结

开工句：`可以开始：库冻结`。

### 首件试放与批量冻结

获负责人放行后进入第 3 步（先确认所需官方子技能存在）。严格区分**从零新建（`project_mode: "from_scratch"`）**与**接手既有/开源复用工程（`project_mode: "existing"`）**：
- **从零新建（`from_scratch`）**：默认必须采用 **`.eprj3`** 文件夹格式，并优先走 `.pcb-plus-official/easyeda-eprj3-skill/SKILL.md` 官方 `scripts/build.js`（或 `scripts/init.js`）创建，在 `created` 记录 `project_mode/method/command/path/format/project_id`（`build.js` 另附工程外 `design_path` 与 `build_report`）。
  严禁从零擅建 `.eprj2` 再在收尾转换成 `.eprj3` 冒充官方新建；仅当负责人明确指定其他格式（`user_requested: true`）或官方 `.eprj3` 入口实测报错（记录 `failed_command` 与 `error_output`）时，才可在 `format_exception` / `official_entry_exception` 留证后例外处理。
- **既有或开源复用工程（`existing`）**：优先将 `refs/` 中的立创开源广场 `.epro2` 导入另存为 `.eprj3` 工作副本，也兼容直接在负责人既有 `.eprj3/.eprj2/.epro2` 工程上作业。写库前先向编辑器实时查询活动工程，核对路径、格式与工程 ID 确已切换；打开或创建命令的返回值不能代替活动工程读回。

批量操作前，从本次真实 BOM 选一颗器件与位号做首件试走：先复制库器件到工程库，再用复制所得器件 ID 试放一次。分别记录复制与放置 API 名称及其库选择器 `library`（`kind/value`），严格区分 `id`（非路径库标识）、`uuid`（32 位十六进制或标准 `8-4-4-4-12` UUID）、`path`（已存在带扩展名的绝对路径）与 `sentinel`（仅限明确支持 `'project'` 哨兵的接口填 `"project"`，严禁将 `"project"` 机械传入或拼接成文件系统路径）。
放置后界面若暂时不可见（如源数据接口异步生效），须先重读活动页实例枚举核对位号与实例 ID（重试须记录 `reread_before_retry: true`），避免盲目重放造成重复实例。

保存并完整关闭工程，逐字符用同一路径字符串在新会话重开（防正反斜杠改变 `.eprj2` 活动 UUID），枚举全部画布实例（严禁去重，严禁残留 `R_TEST` 等非 BOM 实例）。
按写入时同一库选择器（`readback_library == copy.library`）读回，核对目标位号恰有 1 个实例且器件/符号/封装、料号及引脚↔焊盘映射与 BOM 完全一致；`invoke` 超时重连须先盘点已落盘差集（`inventory_before_retry: true`），派生件或 `Device.copy` 挂起改走 `Device.create` 须在 `additional_trials` 补验首件重开。
运行 `check-library --phase trial --project <实际路径> --bom bom.json --evidence evidence.json`。首件在同一工程、格式及复制/放置接口下通过一次后方可批量处理其余器件；工程、格式或任一接口/库选择器切换均须重新执行首件验证。

收尾冻结前将整份 BOM 逐位号的工程库读回（`batch`）写入 `evidence.json`，运行 `check-library --phase freeze --project <实际路径> --bom bom.json --evidence evidence.json --reuse-plan <交接目录>/reuse.json`。兼容原有内嵌 `reuse`，交接时只用外部清单，按交接规范记录 reuse_plan_sha256，以免相对路径失效。未执行原厂/开源工程检索、首件未过、活动工程未切换、仅会话存在、重复实例、接口切换或 BOM 缺项时，工具返回非零退出码并阻止库冻结，不得提交“请确认库冻结清单”。

`bom.json` 与 `evidence.json` 必须放在工程目录之外且彼此独立。BOM 按位号索引，每项含 `mpn/source_device_id/pins/pads/pin_to_pads`（引脚号与焊盘号为非空唯一字符串列表，映射覆盖全部引脚且每脚至少映射一个有效焊盘）。证据字段如下：

- `created` 记录 `project_mode`（`"from_scratch"` 或 `"existing"`）及 `method/path/format/project_id`（`format` 省略前导点；`from_scratch` 默认必填 `"eprj3"` 并附 `command`，走 `build.js` 时附工程外 `design_path/build_report`，例外附 `format_exception` 或 `official_entry_exception`）。
  `active` 与 `reopened` 分别记录实时查询的 `path/format/project_id/session`（两会话 ID 必须不同），顶层 `saved: true`、`closed: true` 记录保存与关工程动作，`ref` 为首件位号。
- `copy` 与 `place` 各含 `api/library/device_id`（`library` 含 `kind/value`，`copy` 可选附 `source_library`）。`copy` 另含 `source_device_id/symbol_id/footprint_id`；`place` 另含 `instance_id`（若曾重试须含 `attempts` 与 `reread_before_retry: true`）。
- `reopened` 含 `project_sha256` 与完整枚举数组 `instances`，每项含 `ref/instance_id/mpn/device_id/symbol_id/footprint_id/pins/pads/pin_to_pads`。
- `batch`（`freeze` 必填）含 `path/format/project_id/project_sha256`、实际批量使用的 `copy/place`（`api/library` 须与首件一致）及覆盖整份 BOM 全部位号的 `parts`（每项含 `mpn/source_device_id/device_id/symbol_id/footprint_id/pins/pads/pin_to_pads`）。工程摘要按核验器 `project_hash` 算法计算。
- 复用清单（冻结必填）按[检索与候选证据规范](reuse.md)逐块填写。立创站内与站外搜索均须记录，按块填写 refs，逐个单查 BOM 关键元器件型号，再独立查系列和功能。保存候选链接与适配分析，`level_3` 和 `none_found` 另附原始检索摘录。先跑 `check-reuse --plan reuse.json --bom bom.json`，冻结时用同一清单。

按五级搜库顺序查整件再拆搜符号与封装。写前先查 `.pcb-plus-official/easyeda-api-skill/SKILL.md` 与 `.pcb-plus-official/extension-dev-skill/SKILL.md`（`scripts/eda-api.js` / `recipes/`），通过已批准的单一通道写工程库（桌面版通过[内置 MCP 或 CLI](ecosystem.md) 的 `invoke` 调 `LIB_*`，浏览器版按 Gateway V2 实际工具能力执行）。
解析或校验 `esym/efoo` 记录须对照 `.pcb-plus-official/easyeda-format-skill/skill_zh-cn/SKILL.md` 的 `validate.js`。
按[SDK 已知硬坑](pitfalls.md)关闭重开并核实库件落盘；对本地 `.eprj3` 配合 `.pcb-plus-official/easyeda-eprj3-skill/SKILL.md` 使用 `add-symbol.js` / `add-footprint.js` 等非白名单脚本，须负责人单独点名，事前展示脚本全文与影响范围并获确认。第 3 步改库或读回核验出错时，保留当前库件，停止写入并询问用户。确认前只写工程库；不能直写就上报限制。严禁绕过官方 SDK 手改 `.epcb2/.esch2` 原始记录行。

第一次精读原厂 Datasheet，可用 slice-pdf 切 Pin Configuration、Package Outline。逐脚核死订货后缀、脚号↔脚名↔物理焊盘、Pin 1 极性、中心散热盘/禁铜区（如无底盘 DFN 传感器手册禁放中心铜盘）、安装面与底视镜像。凡需增删焊盘或顶层左右镜像（PCB 实例无左右镜像字段，禁止翻到底层充当镜像），**必须在本步用官方 SDK 建好派生符号与封装并重开核验后再放件**；在 PCB 画布调 `pcb_PrimitivePad.delete` 重开必复活，严禁布线后解压 `.epro2` 裸删 `.epru` 记录行。第 7 步改封装须回库冻结并重审原理图。

核对钢网。仅 bom_exclude: true 的免贴触点可默认关钢网，装贴 SMD 焊盘关钢网必须给出 no_paste_reason 和适用焊盘。可提示负责人在编辑器用 AI器件3D模型生成器辅助核对外观。

收尾逐件单列焊盘尺寸/形状、引脚↔焊盘映射、倒装/底视镜像、免钢网理由。**请确认库冻结清单**。
