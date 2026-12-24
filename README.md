# PCB Plus Skill

面向嘉立创 EDA 专业版的正向设计 Skill。主控方案和机械约束确定后，由 `pcb-plus-skill` 从第 3 步接手，负责建库、原理图、PCB 和制造交付。

## 一张文字图看懂设计流程

```text
主 Agent 接收设计输入
  ├─ 只有实物、照片或测量记录 → 先用 rea-pcb 还原，核实后再交接
  └─ 主控和结构已定 → 进入 pcb-plus-skill
       │
       ├─ 需要外查 → 检索 Agent 返回候选、依据和 reuse.json
       └─ 已有可直接复用的本地工程 → 核验工程与采用清单
       │
       ▼
  3  建库与冻结 ──┬─ 从零新建 → easyeda-eprj3-skill
                 └─ 已有工程 → 核实工作副本，保留原件
       │  首件保存重开 → 整份 BOM 核对 → 确认库冻结清单
       ▼
  4  绘制原理图 → easyeda-enhanced-schematic-skill
       │  保存重开、逐脚核对网表、通过 ERC 和图面检查
       ▼
  5  审查原理图 → easyeda-schematic-review-skill
       │  处理审查发现 → 负责人确认原理图
       ▼
  6  锁定板框与机械位置 → 核对导入 PCB 的器件与网络
       ▼
  7  分区摆件 → 评审整板布局 → 批准布线规划单
       ▼
  8  布线与铺铜 → 原生 DRC、飞线与铜层检查 → 确认 PCB
       ▼
  9  导出 Gerber、BOM、CPL → 制造文件核验 → 人工 DFM 终审
```

**箭头表示设计顺序。** 每步按[阶段确认规则](references/review.md)放行。检查失败时停在当前阶段，保留原始证据，修正后重验。整板任务默认做到第 9 步，负责人明确要求停在布线时才止于第 8 步。

## 每一步调用什么

主 Agent 负责设计决策和 EDA 写入。[检索 Agent](agents/research.md) 是主 Skill 分派的独立任务，只查资料、评估候选和交付证据。下表中的 `check-*` 都是[本地核验器](scripts/verify_pcb_plus.py)的子命令。

| 时机 | 调用与用途 | 继续前核对 |
|---|---|---|
| [开工前检索](references/reuse.md) | 先查立创开源广场，分别搜关键料号、系列和功能，再查原厂或 GitHub。已有可靠本地工程可直接评估复用。 | 主 Agent 用当前 BOM 跑 `check-reuse`。高匹配工程受登录限制时先交链接，不能直接重画。 |
| [3 · 建库](references/library.md) | 新建默认用 `easyeda-eprj3-skill` 的 `build.js` 或 `init.js` 创建 `.eprj3`。接手已有工程时先核对路径和工程 ID。 | `check-library --phase trial` 验证首件，`--phase freeze` 核对全部位号和同一份复用清单。 |
| [4 · 绘图](references/schematic.md) | 写图前**必须执行** `easyeda-enhanced-schematic-skill`。同页分离信号用 NetLabel，跨页用 NetPort，电源和地用 NetFlag。 | 重开后用 [export_schematic_evidence.js](scripts/export_schematic_evidence.js) 取证，检查原生 ERC，运行 `check-schematic`。 |
| [5 · 审图](references/schematic.md) | **必须执行** `easyeda-schematic-review-skill` 的 `review.mjs`。已有 `.enet` 时选 `--source file`。 | 审阅报告。有参考 JSON 网表时加跑 `check-netlist --reference-netlist`，解释差异后确认。 |
| [6 · 板框](references/layout.md) | 确认同步变更后导入 PCB。用 `easyeda-eprj3-skill` 的 `netcheck.js` 核对重载后的连接。 | 核对器件、网络、位号映射、板框、孔槽与连接器位置。 |
| [7 · 布局](references/layout.md) | 用 `easyeda-eprj3-skill` 的 `build.js --geometry` 读取几何。可用 `A.pcbTools` 比较候选摆位。 | 运行 `check-placement`，提交布局和四段式布线规划单。获批后才能写走线和过孔。 |
| [8 · 布线](references/layout.md) | 按规划布线、铺铜。可用 `easyeda-eprj3-skill` 的 `drc.js` 辅查。候选算法只辅助选路，不能代替原生 DRC。 | 用 [export_board_evidence.js](scripts/export_board_evidence.js) 取证，复跑 `check-placement`、`check-copper`，确认原生 DRC 通过且飞线清零。 |
| [9 · 制造](references/fabrication.md) | 通过已选 EDA 通道运行 [export_fab_assets.js](scripts/export_fab_assets.js)，从同版工程导出制造资料。 | `check-fab` 核对 Gerber、钻孔、钢网、BOM 和贴片坐标。最终投板须负责人确认。 |

## 跨阶段工具怎么选

| 遇到什么情况 | 使用哪个官方组件 |
|---|---|
| 桌面版连接编辑器 | 优先用客户端内置 MCP 或 CLI。按 `easyeda-cli-skill` 检测安装，按 `easyeda-client-cli` 查询命令、运行 `doctor` 并确认会话。 |
| 使用浏览器版或指定扩展 | 按 `eext-run-api-gateway` 的 Gateway V2 说明接入。一个工程同一时间只用一个写入通道。 |
| 需要查 API、参数或类型 | 查 `easyeda-api-skill`。遇到未熟悉的接口，再用 `extension-dev-skill` 核对类型与示例。 |
| 解析或生成工程源码 | 查 `easyeda-format-skill`。单图元用 `validate.js`，完整源码另用 `validate-source.js`。 |
| 第 4–5 步明确要求仿真 | 才调用 `spice-model-skill`，依据原厂资料建立并校验模型。 |

例如，准备画原理图时，先运行 `python scripts/verify_pcb_plus.py check-official --stage 4`。它只检查该阶段的依赖入口是否齐备。随后仍需读取并执行绘图 Skill，仿真等可选工具按需启用。完整入口路径见[官方组件清单](references/ecosystem.md)。

## 目录与入口

| 目录或入口 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | 主流程、阶段表与验收入口 |
| [复用规范](references/reuse.md) | 模块复用与[独立检索交接](agents/research.md)，由支持子任务的宿主调度 |
| `../.pcb-plus-official/` | 本机同步的 10 个所需 EasyEDA 官方子技能目录 |
| [references/](references/) | 按阶段加载的设计与验收规范 |
| [scripts/](scripts/) | 取证、离线核验与官方组件同步 |

## 安装与发布

正式版解压后使用 pcb-plus-skill 目录，无需克隆仓库。开发版运行 `python tests/build_release.py` 可在仓库同级的 dist 目录生成新版 ZIP，仅包含入口、说明、agents、references 和 scripts。开发测试、版本控制文件和本地缓存均不打包。
逆向交接可设置 `FORWARD_NETLIST_VERIFIER` 指向解压后 scripts/verify_pcb_plus.py。开发仓另保留旧路径的转发入口。

## 官方子技能

运行 `python scripts/sync_official.py` 克隆或更新所需的 10 个官方仓库，添加 `--check`（或 `verify_pcb_plus.py check-official`）仅核实所需子技能入口文件均存在，不锁定版本或 commit。默认目录位于技能源码目录旁的 `.pcb-plus-official`；直接装在宿主技能目录下时使用用户目录的 `.cache/.pcb-plus-official`。需要自定义时设置 `PCB_PLUS_OFFICIAL_DIR`，或传入 `--official-dir`。该目录须位于宿主技能发现目录之外。

## Quick Start

准备 Git 和 Python 3.10 或更新版本。以下 Python 命令均在仓库根目录执行。

1. 解压正式版或克隆开发仓库后同步 10 个官方子技能仓库，以后可运行 `python scripts/sync_official.py --check` 离线确认所需官方技能齐备。

   ```sh
   python scripts/sync_official.py
   ```

2. 仅 `slice-pdf` 子命令与 PDF 单测依赖 `pypdf`，其余核验子命令仅用 Python 标准库。

   ```sh
   python -m pip install pypdf
   # 仅开发版运行以下测试
   python -m unittest discover -s tests -v
   ```

3. 将技能目录链接到 Agent 的技能目录。请先创建父目录，并将路径占位符替换为克隆目录的绝对路径。

   Windows（cmd.exe）：

   ```bat
   mklink /J "%USERPROFILE%\.agents\skills\pcb-plus-skill" "<repo_path>"
   ```

   macOS / Linux：

   ```sh
   ln -s "<repo_path>" "$HOME/.agents/skills/pcb-plus-skill"
   ```

## 离线核验器

阶段确认、写通道与证据要求见[确认与证据](references/review.md)。使用 `python scripts/verify_pcb_plus.py <子命令> --help` 查看参数。

| 子命令 | 用途 |
| --- | --- |
| `check-official` | 核验所需官方子技能目录与入口文件存在 |
| `check-reuse` | 核验开工前芯片原厂 Demo 与立创开源广场/GitHub 检索记录及《参考源采用清单》 |
| `check-library` | 核验第 3 步首件试放保存重开读回、整份 BOM 逐项库冻结及开源复用门禁 |
| `slice-pdf` | 从原厂手册提取指定页 |
| `check-schematic` | 核验第 4 步 10 单位扇出、符号类型、局部直连、防撞及重载网表 |
| `check-netlist` | 核验网络命名、单引脚网络与电源域桥接 |
| `check-placement` | 比对锁定摆位、检查焊盘与过孔重叠及槽孔净距 |
| `check-copper` | 核验路径长度、参考面、走线折角与槽孔净距 |
| `check-fab` | 核对 Gerber、钻孔、钢网、BOM 和贴装坐标 |

## 来源与许可

工程判据参考 easyeda-agent、hw-review（MIT），以及 SchemCP、Easy_EDA_PCB_Beautify 和所引用的 EasyEDA 扩展工程规则（Apache-2.0）。各上游项目的许可与采用范围见[生态工具与署名](references/ecosystem.md)。
