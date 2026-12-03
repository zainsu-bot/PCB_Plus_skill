# PCB Plus Skill

面向嘉立创 EDA 专业版（JLC EDA Pro）的正向硬件生产 AI Skill。按 `7step-v2` 执行第 3–9 步门禁，将负责人批准、模块复用、画布只读取证和确定性离线核验贯穿建库、原理图、PCB 与投板资料交付。

| 目录或入口 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | 主流程、阶段门禁与批准条件 |
| [reuse/](reuse/SKILL.md) | 现有模块复用流程 |
| `official/` | 按版本锁在本机拉取的 10 个 EasyEDA 官方仓库（已由 `.gitignore` 忽略，不随本仓上传） |
| [ours/](ours/) | 工艺规范、版本锁、取证脚本、离线核验器和测试 |

## `official/` 官方依赖获取说明

`official/` 目录已在 [`.gitignore`](.gitignore) 中排除，不会上传到 GitHub。克隆本仓库后可通过以下任一方式获取全部 10 个官方仓库并检出到 [ours/official.lock](ours/official.lock) 锁定的精确版本：

- **方式一（推荐 · 一键脚本拉取）**：在仓库根目录执行 `python ours/scripts/sync_official.py`（离线复查执行 `python ours/scripts/sync_official.py --check`）。
- **方式二（手动逐仓获取）**：全部上游仓库均位于 GitHub `easyeda` 官方组织下，源地址与锁定 Commit 如下：

| 本地目录 | 官方获取地址 | 锁定 Commit SHA |
| --- | --- | --- |
| `official/easyeda-api-skill` | <https://github.com/easyeda/easyeda-api-skill> | `0394d633a54f62979544dc0006df5d26efc424d5` |
| `official/easyeda-cli-skill` | <https://github.com/easyeda/easyeda-cli-skill> | `d7470ddacb0a1f06bf4108756b375a30343f3208` |
| `official/easyeda-client-cli` | <https://github.com/easyeda/easyeda-client-cli> | `5452c638fca802ea29e27277479a56d869feb10a` |
| `official/easyeda-eprj3-skill` | <https://github.com/easyeda/easyeda-eprj3-skill> | `acb1ed3a8c25cd4365cff95198885e46902b054d` |
| `official/easyeda-enhanced-schematic-skill` | <https://github.com/easyeda/easyeda-enhanced-schematic-skill> | `0c4b9a0ad94d532923dee5c828a6efa7444f4506` |
| `official/easyeda-format-skill` | <https://github.com/easyeda/easyeda-format-skill> | `4fcab1747d47b2ae01d7f93a485859970c5cf933` |
| `official/easyeda-schematic-review-skill` | <https://github.com/easyeda/easyeda-schematic-review-skill> | `9158d0ee061f625abb6438081d93ace17ceb7297` |
| `official/eext-run-api-gateway` | <https://github.com/easyeda/eext-run-api-gateway> | `72f2f17ef594bd4af761aed476699c56e7eb2c17` |
| `official/extension-dev-skill` | <https://github.com/easyeda/extension-dev-skill> | `d9148cba524149d17afcbfd196fab3226a8df5da` |
| `official/spice-model-skill` | <https://github.com/easyeda/spice-model-skill> | `44b55c5eb094ad6cacd8db6fe1c40694464fd951` |

## Quick Start

准备 Git 和 Python 3.10 或更新版本。以下 Python 命令均在仓库根目录执行。

1. 克隆仓库后，按[版本锁](ours/official.lock)同步 10 个官方仓库。以后可运行 `python ours/scripts/sync_official.py --check` 离线核对提交与工作区。

   ```sh
   git clone <repo_url> pcb-plus-skill
   cd pcb-plus-skill
   python ours/scripts/sync_official.py
   ```

2. PDF 手册切片使用可选依赖 `pypdf`。全套测试包含切片用例，验证发布版本时请先安装。

   ```sh
   python -m pip install pypdf
   python -m unittest discover -s ours/tests -v
   ```

3. 将克隆目录链接到 Agent 的技能目录。请先创建父目录，并将路径占位符替换为克隆目录的绝对路径。

   Windows（cmd.exe）：

   ```bat
   mklink /J "%USERPROFILE%\.agents\skills\pcb-plus-skill" "<repo_path>"
   ```

   macOS / Linux：

   ```sh
   ln -s "<repo_path>" "$HOME/.agents/skills/pcb-plus-skill"
   ```

## 离线核验器

v1.1.0 优先通过宿主选择框记录阶段授权。板框阶段确认层叠与工艺，布局收尾确认《布线规划单》。核验器可比对读回的铜层顺序、贴装面、允许走线层、最小线宽及过孔内外径。

第 8 步 start 台账须逐字记录同时含“确认…布线规划…”前缀和唯一开工句的选项，例如“确认布线规划单，可以开始：布线”。仅写“可以开始：布线”、尾部追加其他步骤指令或含暂缓、否定词，check-approval 均阻断。

使用 `python ours/scripts/verify_pcb_plus.py <子命令> --help` 查看参数。

| 子命令 | 用途 |
| --- | --- |
| `check-approval` | 匹配阶段批准记录、工程与输入摘要 |
| `slice-pdf` | 从原厂手册提取指定页 |
| `check-netlist` | 核验网络命名、单引脚网络与电源域桥接 |
| `check-placement` | 比对锁定摆位、检查焊盘与过孔重叠 |
| `check-copper` | 核验路径长度、参考面、走线折角与槽孔净距 |
| `check-fab` | 核对 Gerber、钻孔、钢网、BOM 和贴装坐标 |

## 来源与许可

工程判据参考 easyeda-agent、hw-review（MIT），以及 SchemCP、Easy_EDA_PCB_Beautify 和所引用的 EasyEDA 扩展工程规则（Apache-2.0）。各上游项目的许可与采用范围见[生态工具与署名](ours/ecosystem-tools.md)。
