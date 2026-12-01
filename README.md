# PCB Plus Skill

面向嘉立创 EDA 专业版（JLC EDA Pro）的正向硬件生产 AI Skill。按 `7step-v2` 执行第 3–9 步门禁，将负责人批准、模块复用、画布只读取证和确定性离线核验贯穿建库、原理图、PCB 与投板资料交付。

| 目录或入口 | 用途 |
| --- | --- |
| [SKILL.md](SKILL.md) | 主流程、阶段门禁与批准条件 |
| [reuse/](reuse/SKILL.md) | 现有模块复用流程 |
| `official/` | 按版本锁在本机生成的 10 个 EasyEDA 官方工作副本 |
| [ours/](ours/) | 工艺规范、版本锁、取证脚本、离线核验器和测试 |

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
