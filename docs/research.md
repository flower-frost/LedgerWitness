# LedgerWitness 生态与技术调研报告

> **调研范围与核验原则**：本文档针对 **LedgerWitness**（本地优先的个人账单与消费审计 CLI 工具，支持微信支付 / 支付宝 / 银行 CSV 导入、确定性消费审计检测以及防幻觉只读 SQL 问答）所处的开源生态与关键技术方向进行客观调研。文中所有开源项目、仓库地址、编程语言、开源协议、架构特征及技术机制均已通过公开资料核验，不虚构任何未证实的项目、论文或性能指标。

---

## 1. 相关开源工具与技术生态全景对比

下表覆盖了三个核心相关领域：**个人财务与纯文本记账工具**、**中文支付账单（微信/支付宝）导入工具**，以及**SQLite 只读查询沙箱工程实践**。

| 类别 | 项目名称 | 仓库 / 主页 | 主要语言 | 开源协议 | 核心方案与存储模型 | 对 LedgerWitness 场景的局限性 |
| :--- | :--- | :--- | :--- | :--- | :--- | :--- |
| 本地优先 / 纯文本记账 | **Beancount**（及 Beanquery / Fava） | [beancount/beancount](https://github.com/beancount/beancount)<br>[beancount/beanquery](https://github.com/beancount/beanquery)<br>[beancount/fava](https://github.com/beancount/fava) | Python | `GPL-2.0-only`（Beanquery: `GPL-2.0`；Fava: `MIT`） | 纯文本复式记账（Plain Text Accounting），交易以 `.beancount` 文本保存，运行时解析进内存构建账本树；通过自定义类 SQL 语言 BQL（`beanquery`）或 Web UI（`Fava`）查询分析。 | 学习曲线陡峭（需维护科目表与复式平衡规则）；无内置面向消费异常/订阅/重复扣款的自动化审计器；BQL 非标准 SQLite SQL，不利于通用只读 SQL 沙箱与外部工具直接校验。 |
| 开源个人财务管理 | **Firefly III** | [firefly-iii/firefly-iii](https://github.com/firefly-iii/firefly-iii) | PHP (Laravel) | `AGPL-3.0` | 自托管 Web 个人财务管理系统，面向多账户、预算、分类与报表；推荐 MySQL/MariaDB 或 PostgreSQL（技术上支持 SQLite，但官方文档不建议用于重度生产）。 | 偏重服务端/Docker 部署，非轻量级本地 CLI 优先形态；对中文微信/支付宝非标准账单导出缺乏原生开箱即用适配；不提供防幻觉只读 SQL 问答与证据链审计。 |
| 本地优先个人预算 | **Actual Budget** | [actualbudget/actual](https://github.com/actualbudget/actual) | TypeScript / JavaScript | `MIT` | 本地优先（Local-First）信封预算软件，基于 Electron/Web + 本地 SQLite 存储，金额以**整型“分”**（minor currency units）存库，结合 CRDT 同步服务支持多端离线协作。 | 核心定位是“预算编制与日常记账 UI”而非“导入历史账单做异常审计”；面向欧美银行同步生态，对国内微信/支付宝账单格式与消费审计检测无原生支持；使用自有查询接口（ActualQL）而非面向终端用户的可验证 SQL 审计沙箱。 |
| 纯文本记账看板 | **Paisa** | [ananthakumaran/paisa](https://github.com/ananthakumaran/paisa) | Go, TypeScript (Svelte) | `AGPL-3.0` | 构建于 Ledger / hledger / Beancount 之上的 Web 仪表盘；保持纯文本账本为唯一数据源（Source of Truth），同步解析后缓存至本地 SQLite 以加速图表与投资收益分析。 | 强依赖上游 PTA 工具链与纯文本记账工作流，无法直接把原始微信/支付宝 CSV 作为开箱即用的审计输入；定位偏向资产与投资可视化，不包含确定性消费异常检测或只读 SQL 问答沙箱。 |
| 轻量自托管记账 | **ezBookkeeping** | [mayswind/ezbookkeeping](https://github.com/mayswind/ezbookkeeping) | Go + Web (PWA) | `MIT` | 轻量级自托管个人记账 Web 应用（支持 PWA），支持 SQLite / MySQL / PostgreSQL，内置多格式账单导入功能（包含微信支付、支付宝账单）。 | 以日常手动记账与自托管 Web 界面为核心；缺少 CLI 驱动的自动化消费审计引擎（如周期订阅识别、疑似重复扣款、金额突增异常检测）与可审计的只读 SQL 沙箱问答链路。 |
| 中文账单导入器 | **double-entry-generator** | [deb-sig/double-entry-generator](https://github.com/deb-sig/double-entry-generator) | Go | `Apache-2.0` | 规则驱动的中文账单转换 CLI，原生解析支付宝（CSV）、微信支付（CSV / XLSX）及多家银行/券商账单，按 YAML 规则映射为 Beancount 或 Ledger 纯文本复式分录。 | 定位是“格式转换与规则映射器”而非“账本与审计系统”；输出止步于纯文本分录，本身不维护可查询的关系型账本、不做消费异常审计，也不提供问答能力。 |
| 中文账单导入器 | **china_bean_importers** | [jiegec/china_bean_importers](https://github.com/jiegec/china_bean_importers) | Python | `MIT` | 面向 Beancount v2/v3（`beangulp`）的中文账单导入插件集，覆盖微信支付、支付宝（网页/移动端）及部分国内银行卡账单。 | 强耦合 Beancount 生态与用户自维护的 Python 配置脚本；同样只解决“账单转 Beancount 文本”环节，不具备独立 SQLite 账本、消费审计检测与只读 SQL 沙箱能力。 |
| 只读 SQLite 发布与查询 | **Datasette** | [simonw/datasette](https://github.com/simonw/datasette) | Python | `Apache-2.0` | 面向 SQLite 的只读数据发布与探索引擎；默认只读/不可变（immutable）模式打开数据库，允许安全执行自定义 `SELECT` SQL，并通过 `set_progress_handler` 强制执行查询超时中断。 | 通用数据发布与探索 Web 工具，并非个人账单导入或消费审计工具；但其“SQLite 只读执行 + 虚拟机步进超时保护”是防 DoS 与只读查询沙箱的成熟工程范本。 |

---

## 2. 分类技术深度剖析

### 2.1 本地优先个人财务与纯文本记账生态

开源个人财务工具大致分化为三条技术路线：

1. **纯文本复式记账路线（Beancount + Beanquery / Fava / Paisa）**
   - **优势**：数据完全本地、可读可 `git` 版本控制，复式记账天然保证借贷平衡，配合 `Paisa`（缓存至 SQLite 加速展示）或 `Fava` 可形成强大的长期净资产与投资组合分析体系。
   - **现实门槛**：绝大多数普通用户只是想“把近三个月的微信、支付宝、银行账单导进来，查清楚钱花哪了、有没有忘关的自动续费或重复扣款”。要求他们先设计完整的 `Assets / Liabilities / Expenses / Income` 复式科目树并维护每笔流水的借贷配平，前期成本过高。
2. **自托管 Web 记账路线（Firefly III、ezBookkeeping）**
   - **优势**：开箱即用的 Web/移动端体验，适合长期持续记账与分类管理；其中 `ezBookkeeping` 基于 Go 且直接支持 SQLite 与微信/支付宝导入，部署复杂度远低于基于 PHP/Laravel 且推荐 MySQL/PostgreSQL 的 `Firefly III`。
   - **现实门槛**：仍以“运行一个常驻 Web 服务”为前提，主要面向日常记账和汇总报表，并非面向“离线账单取证审计”与“命令行可脚本化 / 可验证 SQL 问答”的轻量化分析工具。
3. **本地优先桌面应用路线（Actual Budget）**
   - **值得重点借鉴的工程实践**：Actual Budget 将所有金融金额在本地 SQLite 中统一以**整型最小货币单位（分）**存储（例如 `10.00` 存为整型 `1000`，`-4.50` 存为 `-450`，并在应用边界通过 `amountToInteger` / `integerToAmount` 转换），彻底规避 IEEE 754 浮点数在累加与对账时的精度漂移问题。
   - **差异点**：Actual Budget 的核心模型服务于信封预算与 CRDT 多端同步，而非中文多渠道账单的异常审计与可验证 SQL 问答。

### 2.2 中文支付账单（微信支付 / 支付宝）导入生态

国内个人消费高度集中在微信支付与支付宝，而两大平台的导出账单具有显著的工程复杂性，这也是欧美个人财务工具难以直接复用的根本原因：

- **非标准文件结构**：微信支付（CSV / XLSX）和支付宝（CSV）导出文件在表头之前均包含多行非结构化的统计摘要与元信息说明，尾部也可能存在注释行，不能直接交给标准 CSV 解析器从第一行读取。
- **编码与格式差异**：不同导出端（网页版 / 移动端、旧版 / 新版）常出现 GBK/GB18030 与 UTF-8（含 BOM）混杂、金额字段带货币符号（`¥`）或千分位逗号、字符串首尾带制表符或空格等现象。
- **语义噪声与边界账目**：原始流水中混杂大量“不计收支”记录（如零钱通/余额宝转入转出、信用卡还款、退款冲销、亲属卡/转账），若直接按收支汇总，会导致真实消费总额严重虚高。

社区已有的成熟实践证明了该问题的可解性：
- **`deb-sig/double-entry-generator`（Go, Apache-2.0）** 采用独立的平台解析器（Provider）+ YAML 规则引擎，将微信支付（CSV/XLSX）、支付宝（CSV）及银行账单规范化为统一的中间交易结构，再输出为 Beancount/Ledger 文本。
- **`jiegec/china_bean_importers`（Python, MIT）** 基于 Beancount v2/v3（`beangulp`）协议，以 Python 模块化方式实现微信、支付宝与国内银行账单的解析和去重导入。

但两者的设计终点都是**生成纯文本复式记账分录**，并未围绕“账单导入 -> 结构化落地 -> 消费异常审计 -> 可验证自然语言/SQL 问答”构建端到端的审计闭环。

### 2.3 SQLite 只读沙箱与防幻觉可验证 SQL 架构

当 CLI 工具允许用户（或借助 LLM 辅助生成）通过 SQL 查询本地财务数据库时，同时面临两类核心风险：**执行安全风险**（误写/篡改账本、恶意挂载外部库、慢查询拖死进程）和**大模型幻觉风险**（虚构表名/列名/字段取值、脱离真实数据凭空估算汇总金额）。

#### A. SQLite 纵深防御只读沙箱（Defense-in-Depth）

仅靠正则表达式检查 SQL 字符串是否以 `SELECT` 开头极易被注释、多语句拼接、CTE 或 `PRAGMA` / `ATTACH` 绕过。基于 SQLite 官方机制与 **Datasette（`simonw/datasette`, Apache-2.0）** 的工程实践，可靠的只读沙箱应由四层正交防线组成：

1. **连接层只读（OS / 驱动层）**：使用 URI 方式以只读标志打开数据库，如 `file:<db_path>?mode=ro`（底层对应 `SQLITE_OPEN_READONLY`），从文件描述符层面禁止写操作。
2. **引擎层只读（Connection 级）**：建立连接后立即执行 `PRAGMA query_only = ON;`，确保引擎拒绝一切 DML/DDL 写入，即使上层校验出现疏漏也会直接抛出只读错误。
3. **编译期白名单授权（`set_authorizer`）**：利用 SQLite 原生 `sqlite3_set_authorizer`（Python 中为 `sqlite3.Connection.set_authorizer`）在 SQL **编译阶段**逐动作审查，采取**默认拒绝（Default Deny）+ 严格白名单**策略：
   - 仅放行必要的只读动作码：`SQLITE_SELECT`（允许 `SELECT` 语句）、`SQLITE_READ`（逐表逐列读取授权，且可进一步限定允许访问的表/视图集合）以及受控的 `SQLITE_FUNCTION`（聚合与标量函数，如 `SUM`、`COUNT`、`ABS`、`COALESCE` 等）。
   - **显式拒绝高危动作**：必须拒绝 `SQLITE_ATTACH`（防止通过 `ATTACH DATABASE` 挂载外部文件绕过主库只读限制）、`SQLITE_PRAGMA`（防止修改运行时配置或探测敏感状态），以及一切 `INSERT` / `UPDATE` / `DELETE` / `CREATE` / `DROP` / `ALTER` 动作。
4. **执行期资源熔断（`set_progress_handler`）**：参考 Datasette 的查询超时实现，通过 `conn.set_progress_handler(callback, n)` 每隔固定数量的 SQLite 虚拟机指令回调一次检查器，超过步数或墙钟时间阈值即返回非零值强制中断查询，有效防御笛卡尔积连接、深层递归 CTE 等引发的 CPU 拒绝服务（DoS）。

#### B. 防幻觉与执行驱动的可验证 SQL 问答

在 Text-to-SQL 与数据问答领域，学术界与工程界已广泛验证“仅靠模型静态生成容易出现 Schema 幻觉与数值幻觉”：
- **执行驱动验证（Execution-Guided Verification）**：例如 Chenglong Wang 等人（2018）在 *Robust Text-to-SQL Generation with Execution-Guided Decoding*（`arXiv:1807.03100`）中提出在解码与生成阶段结合真实数据库执行反馈剔除语法/语义无效查询；现代基于 SQLite 沙箱的架构进一步将 Schema Grounding（限定真实表结构）、Value Grounding（校验筛选值在库内真实存在）与沙箱试运行自纠错结合，使查询错误率大幅下降。
- **财务场景的“证据绑定”原则**：个人账单审计对数字零容忍。真正可信的防幻觉问答要求：
  1. **计算下沉到确定性引擎**：所有加总、均值、环比、计数必须由只读 SQLite 沙箱内的整型分运算得出，绝不由自然语言模型直接估算；
  2. **过程与证据透明可复现**：输出结果同时附带实际执行的只读 SQL 语句与支撑结论的原始交易记录 ID / 摘要行（Witness Evidence），用户可随时脱离工具自行复核。

---

## 3. 诚实的技术对比：LedgerWitness 的真实差异化与边界

为避免过度包装，下面客观说明现有工具的不可替代之处，以及 LedgerWitness 真正切入的细分空白：

### 3.1 什么时候不应使用 LedgerWitness，而应选择现有成熟工具？
- **需要完整的资产负债表、多币种持仓与长期复式记账**：应直接使用 **Beancount + Fava / Paisa**，并配合 **double-entry-generator** 或 **china_bean_importers** 导入中文账单。
- **需要多设备实时同步与信封预算规划**：应直接使用 **Actual Budget**。
- **需要常驻自托管 Web / 移动端日常手动记账**：应直接使用 **Firefly III** 或 **ezBookkeeping**。

### 3.2 LedgerWitness 的核心差异化定位

LedgerWitness 并非“又一个复式记账系统”或“全功能自托管记账 Web 应用”，而是聚焦于**“零服务部署、本地账单导入即审计、问答结果全证据可核验”**的 CLI 审计工具。其技术差异化体现在三点协同设计：

1. **本地优先的 SQLite 整型“分”审计账本（Integer-Cent Ledger）**
   - 借鉴 Actual Budget 等成熟金融工程的整型分存储规范（`amount_cents INTEGER`），杜绝浮点汇总误差；
   - 摒弃复式记账科目配置与 Web 服务部署，以单文件 SQLite + CLI 完成多源账单（微信支付 / 支付宝 / 银行 CSV）的规范化入库、幂等去重指纹（防重复导入）与原始字段留痕，确保每笔金额都能回溯到源文件与原始行。
2. **确定性、证据链驱动的消费审计检测器（Deterministic Evidence-Backed Audit Detectors）**
   - 现有记账工具与中文导入器主要止步于“把账导入并分类画图”，缺少主动的消费异常体检；
   - LedgerWitness 将“疑似重复扣款检测”“隐形周期订阅/自动续费识别”“商户/类目异常高额消费波动检测”实现为完全确定性、可单元测试的规则与统计检测器，每条审计结论必须附带触发规则、量化指标与关联交易证据 ID，不依赖黑盒概率猜测。
3. **纵深防御只读 SQL 沙箱与可验证问答（Defense-in-Depth Read-Only SQL Sandbox for Verifiable QA）**
   - 将 Datasette 验证有效的 SQLite 只读与超时保护思路，进一步与 `mode=ro` + `PRAGMA query_only = ON` + `set_authorizer` 严格白名单 + `set_progress_handler` 资源限制组合成四层纵深防御沙箱；
   - 无论是用户手写 SQL 还是辅助生成的查询语句，都必须在只读沙箱内通过编译期白名单审查与确定性执行，输出“原始 SQL + 精确整型分换算结果 + 证据明细行”，从机制上消除财务问答中的数值幻觉与数据篡改风险。

---

## 4. 开源协议合规与工程伦理声明

本调研涵盖的开源项目采用了多种不同严格程度的开源许可证，LedgerWitness 在设计与实现过程中必须严格遵守以下合规边界：

1. **强传染性 Copyleft 协议隔离（禁止复制与派生）**
   - **Beancount**（`GPL-2.0-only`）、**Beanquery**（`GPL-2.0`）、**Firefly III**（`AGPL-3.0`）、**Paisa**（`AGPL-3.0`）均采用强 Copyleft 协议。
   - **合规要求**：严禁复制、改写或嵌入上述项目的任何源代码、解析器实现或内部算法；本调研仅作公开生态与功能定位参考。
2. **宽松协议的尊重与独立实现原则**
   - **Actual Budget**（`MIT`）、**Fava**（`MIT`）、**ezBookkeeping**（`MIT`）、**china_bean_importers**（`MIT`）、**double-entry-generator**（`Apache-2.0`）、**Datasette**（`Apache-2.0`）采用宽松开源协议。
   - **合规要求**：即便目标项目采用 MIT / Apache-2.0 协议，LedgerWitness 仍坚持**核心账单解析器、审计检测器与只读 SQL 沙箱全部原创实现**，不直接拷贝第三方业务源码；仅吸收行业通用的公开架构原则（如金额整型分存储、SQLite 官方只读授权与进度回调 API 组合）。若未来工程中通过包管理器引入任何第三方开源库，须在仓库中完整保留对应的 LICENSE、NOTICE 与版权归属声明。

---

## 5. 核验参考来源

- Beancount: <https://github.com/beancount/beancount> （`GPL-2.0-only`）
- Beanquery: <https://github.com/beancount/beanquery> （`GPL-2.0`）
- Fava: <https://github.com/beancount/fava> （`MIT`）
- Firefly III: <https://github.com/firefly-iii/firefly-iii> （`AGPL-3.0`）
- Actual Budget: <https://github.com/actualbudget/actual> （`MIT`）
- Paisa: <https://github.com/ananthakumaran/paisa> （`AGPL-3.0`）
- ezBookkeeping: <https://github.com/mayswind/ezbookkeeping> （`MIT`）
- double-entry-generator: <https://github.com/deb-sig/double-entry-generator> （`Apache-2.0`）
- china_bean_importers: <https://github.com/jiegec/china_bean_importers> （`MIT`）
- Datasette: <https://github.com/simonw/datasette> （`Apache-2.0`）
- SQLite 官方文档：`sqlite3_set_authorizer`、`PRAGMA query_only`、`sqlite3_open_v2` / URI `mode=ro`、`sqlite3_progress_handler`（<https://www.sqlite.org/>）
- Chenglong Wang, Kedar Tatwawadi, Marc Brockschmidt, Po-Sen Huang, Yi Mao, Oleksandr Polozov, Rishabh Singh (2018), *Robust Text-to-SQL Generation with Execution-Guided Decoding*, <https://arxiv.org/abs/1807.03100>
