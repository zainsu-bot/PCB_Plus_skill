# PCB Plus Skill

面向嘉立创 EDA 专业版（JLC EDA Pro）的正向硬件生产 AI Skill。按 `7step-v2` 执行第 3–9 步门禁，将负责人批准、模块复用、画布只读取证和确定性离线核验贯穿建库、原理图、PCB 与投板资料交付。

| 目录或入口 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | 主流程、阶段门禁与批准条件 |
| [reuse/](reuse/module-reuse.md) | 现有模块复用流程 |
| `../.pcb-plus-official/` | 按版本锁在本机拉取的 10 个 EasyEDA 官方仓库 |
| [ours/](ours/) | 工艺规范、版本锁、取证脚本、离线核验器和测试 |

## 官方依赖

[版本锁](ours/official.lock)记录 10 个仓库名和提交。运行 `python ours/scripts/sync_official.py` 按锁同步，添加 `--check` 可离线复核。默认缓存位于技能源码目录旁的 `.pcb-plus-official`。直接装在宿主技能目录下时使用用户目录的 `.cache/.pcb-plus-official`。需要自定义时设置 `PCB_PLUS_OFFICIAL_DIR`，或向同步器传入 `--official-dir`。缓存须位于技能发现目录之外。

## Quick Start

准备 Git 和 Python 3.10 或更新版本。以下 Python 命令均在仓库根目录执行。

1. 克隆仓库后，按[版本锁](ours/official.lock)同步 10 个官方仓库。以后可运行 `python ours/scripts/sync_official.py --check` 离线核对提交与工作区。

   ```sh
   git clone <repo_url> pcb-plus-skill
   cd pcb-plus-skill
   python ours/scripts/sync_official.py
   ```

2. 仅 slice-pdf 子命令与全量单元测试依赖 pypdf，其余核验子命令仅用 Python 标准库。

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

本技能优先通过宿主选择框记录阶段授权。板框阶段确认层叠与工艺，布局收尾确认《布线规划单》。核验器可比对读回的铜层顺序、贴装面、允许走线层、最小线宽及过孔内外径。

批准模板、委托文件与布线规划单绑定见[审批规范](ours/review.md)。

使用 `python ours/scripts/verify_pcb_plus.py <子命令> --help` 查看参数。

| 子命令 | 用途 |
| --- | --- |
| `check-approval` | 匹配阶段批准记录、工程与输入摘要（第 3 步可附首件/冻结核验） |
| `check-library` | 核验第 3 步首件试放保存重开读回与整份 BOM 逐项库冻结 |
| `slice-pdf` | 从原厂手册提取指定页 |
| `check-netlist` | 核验网络命名、单引脚网络与电源域桥接 |
| `check-placement` | 比对锁定摆位、检查焊盘与过孔重叠 |
| `check-copper` | 核验路径长度、参考面、走线折角与槽孔净距 |
| `check-fab` | 核对 Gerber、钻孔、钢网、BOM 和贴装坐标 |

## 来源与许可

工程判据参考 easyeda-agent、hw-review（MIT），以及 SchemCP、Easy_EDA_PCB_Beautify 和所引用的 EasyEDA 扩展工程规则（Apache-2.0）。各上游项目的许可与采用范围见[生态工具与署名](ours/ecosystem-tools.md)。
