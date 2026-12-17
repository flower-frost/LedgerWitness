# LedgerWitness

[English](README.md) · [架构与数据流](docs/architecture.md) · [生态与技术调研](docs/research.md) · [开发路线](ROADMAP.md) · [变更日志](CHANGELOG.md)

**上个月还是 ¥15 的会员，这个月怎么悄悄扣了 ¥22？咖啡店四分钟内刷了两次 ¥18，到底是不是重复扣款？提现、充值和还信用卡把月账单撑虚了一大截，这个月到底真实花了多少？**

微信、支付宝、银行卡导出的 CSV 格式各不相同，编码常在 UTF-8 和 GBK 之间打架，退款还可能既标在原订单上又单出一条流水。想把账对清楚，但既不想把个人流水上传到云端记账软件，也不敢把账单丢给大模型让它“凭感觉口算”。

**LedgerWitness** 是一个完全运行在本机的个人账单审计与可核验 SQL 问答命令行工具：

- **统一入库，精确到分**：把微信、支付宝和通用银行卡 CSV 整批原子导入本地 SQLite，金额全程用整数分存储，不碰浮点数误差。
- **还原真实净支出**：自动把退款冲销回原消费（避免重复扣减），把提现、充值、还信用卡等内部自转排除在收支之外。
- **确定性审计告警**：基于清晰规则抓出疑似自动续费、会员涨价、短时间重复扣款和同类大额异常；每条提醒都附带本地交易编号，方便你回原始流水逐笔核对。
- **结论可核验，拒绝黑盒口算**：每次 `ask` 提问都会同时打印实际执行的只读 SQL、绑定参数和逐笔证据行（`witness_rows`），并在展示前用代码重新加总验算一遍。

无需注册、无需联网、不需要任何 API Key，账本文件始终留在你自己的硬盘里。

---

## 5 分钟跑通演示账单（Windows PowerShell）

需要 Python 3.13+。在项目根目录打开 PowerShell：

```powershell
# 1. 创建虚拟环境、激活并安装（开发可编辑模式）
py -3.13 -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -e ".[dev]"

# 2. 用单独的 demo.db 跑演示，不污染你自己的真实账本
$env:LEDGERWITNESS_DB = ".\demo.db"

# 3. 初始化账本、依次导入 3 份示例账单，再重复导入一次验证幂等去重
ledgerwitness init
ledgerwitness import examples\wechat.csv
ledgerwitness import examples\alipay.csv
ledgerwitness import examples\bank.csv
ledgerwitness import examples\wechat.csv

# 4. 查看 2026-03 月度汇总、运行审计、中文问答、执行只读 SQL
ledgerwitness summary --month 2026-03
ledgerwitness audit --month 2026-03
ledgerwitness ask "2026年3月吃饭花了多少钱？"
ledgerwitness sql "SELECT id, occurred_at, merchant, net_cents FROM ledger WHERE id IN (8, 9)"
```

> **如果不激活 `.venv`**，把命令里的 `ledgerwitness` 换成 `.\.venv\Scripts\ledgerwitness.exe` 即可。
>
> **离线重装**（当 `.venv` 已安装好依赖时）：
> ```powershell
> .\.venv\Scripts\pip.exe install --no-build-isolation --no-deps -e .
> ```

---

## 实跑输出示例（基于 `examples/` 虚构账单）

`examples/` 下的三份虚构账单覆盖 2026 年 1–3 月，共 30 行明细：依次导入后入库 **29 笔有效交易**（微信 15 笔、支付宝 8 笔另跳过 1 笔已关闭订单、银行卡 6 笔）。再次导入 `examples\wechat.csv` 时，新增 **0 笔**，**15 笔**重复记录全部安全跳过。

### 1. 月度汇总（`ledgerwitness summary --month 2026-03`）

```text
Summary · 2026-03 · 27 records
Ledger

  Metric                           CNY
 ───────────────────────────────────────────
  Net spending · 净支出            ¥764.50
  Income · 总收入                  ¥4600.00
  Gross purchases · 消费原额       ¥924.30
  Refunds applied · 已冲销         ¥159.80
  Transfers excluded · 排除自转    ¥1900.00
  Unmatched credits · 待核对退款   ¥0.00

Categories

  category   Payments   Net
 ───────────────────────────────
  餐饮美食   8          ¥367.80
  日用购物   2          ¥208.20
  学习办公   3          ¥84.90
  娱乐休闲   1          ¥42.00
  医疗健康   1          ¥32.60
  数字订阅   1          ¥22.00
  交通出行   3          ¥7.00

Top Merchants

  merchant     Payments   Net
 ─────────────────────────────────
  松花江火锅   1          ¥268.00
  京东自营店   1          ¥140.00
  学府路超市   1          ¥68.20
  学苑食堂     5          ¥63.80
  校园书店     1          ¥46.30
```

消费原额 ¥924.30 减去已冲销退款 ¥159.80（北门书店全额退款 ¥59.90 + 京东自营店部分退款 ¥99.90），正好得到净支出 **¥764.50**。提现、余额充值与还信用卡合计 ¥1,900.00 自动排除在收支之外；奖学金与实习收入合计 ¥4,600.00。

### 2. 账单审计（`ledgerwitness audit --month 2026-03`）

```text
Audit · 9 findings · 4 need review
HIGH  duplicate  北门咖啡  ¥18.00
  Two equal charges 240s apart. Check both receipts.
  witness_tx_ids  [8, 9]
MEDIUM  outlier  松花江火锅  ¥268.00
  餐饮美食: at least 3x median ¥13.20 and above median + 6 MAD (¥0.90 MAD).
  witness_tx_ids  [3, 4, 5, 6, 7, 8, 9, 10]
MEDIUM  price_hike  松果音乐  ¥7.00
  Monthly price rose from ¥15.00 to ¥22.00.
  witness_tx_ids  [1, 2, 15]
MEDIUM  recurring  松果音乐  ¥22.00
  3 consecutive monthly charges. Verify renewal settings.
  witness_tx_ids  [1, 2, 15]
INFO  refund  北门书店  ¥59.90
  Refund applied once to the original purchase.
  witness_tx_ids  [13, 14]
INFO  refund  京东自营店  ¥99.90
  Refund applied once to the original purchase.
  witness_tx_ids  [25, 26]
INFO  transfer  本人的储蓄卡  ¥500.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [11]
INFO  transfer  本人余额  ¥200.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [20]
INFO  transfer  本人信用卡  ¥1200.00
  Neutral or internal transfer excluded from spending and income.
  witness_tx_ids  [27]
```

- **短时间重复扣款（`[8, 9]`）**：北门咖啡在 240 秒内连续扣了两笔 ¥18.00。在真正收到退款前，两笔都会如实保留在支出中，工具不会自作主张帮你删账。
- **跨月末续费与涨价（`[1, 2, 15]`）**：松果音乐分别在 1 月 31 日（¥15.00）、2 月 28 日（¥15.00，且商户名带空格 `松果 音乐`）和 3 月 31 日（¥22.00）扣款。即使二月没有 31 日，规则仍能识别出按月续费并报出涨价 ¥7.00。
- 加上 `--fail-on-findings` 后，只要存在 `HIGH` 或 `MEDIUM` 级别告警，进程就会以退出码 **`1`** 结束，方便接入本地自动化检查脚本。

### 3. 带 SQL 与逐笔证据的中文问答（`ledgerwitness ask "2026年3月吃饭花了多少钱？"`）

```text
Answer · 结论
2026-03
餐饮美食 净支出 ¥367.80
SQL
SELECT COALESCE(SUM(net_cents), 0) AS net_cents FROM ledger WHERE kind = 'expense' AND occurred_at >= :start AND occurred_at < :end AND category = :category
{"start": "2026-03-01", "end": "2026-04-01", "category": "餐饮美食"}
Witness SQL
WITH chosen AS (SELECT id FROM ledger WHERE kind = 'expense' AND occurred_at >= :start AND occurred_at < :end AND category = :category)
SELECT id, occurred_at, merchant, category, kind, amount_cents, refunded_cents, net_cents, matched_expense_id
FROM ledger
WHERE id IN (SELECT id FROM chosen)
   OR matched_expense_id IN (SELECT id FROM chosen)
ORDER BY occurred_at, id
{"start": "2026-03-01", "end": "2026-04-01", "category": "餐饮美食"}
Witness rows · 逐笔证据 (8)

  ID   Time                  Merchant     Kind      Amount    Net
 ─────────────────────────────────────────────────────────────────────
  3    2026-03-02 08:15:00   学苑食堂     expense   ¥12.30    ¥12.30
  4    2026-03-03 12:21:00   学苑食堂     expense   ¥13.20    ¥13.20
  5    2026-03-05 18:00:00   学苑食堂     expense   ¥11.80    ¥11.80
  6    2026-03-06 11:50:00   学苑食堂     expense   ¥12.50    ¥12.50
  7    2026-03-09 12:30:00   学苑食堂     expense   ¥14.00    ¥14.00
  8    2026-03-11 15:10:00   北门咖啡     expense   ¥18.00    ¥18.00
  9    2026-03-11 15:14:00   北门咖啡     expense   ¥18.00    ¥18.00
  10   2026-03-15 18:30:00   松花江火锅   expense   ¥268.00   ¥268.00
```

汇总查询和逐笔证据查询在同一个只读 SQLite 快照内执行；输出前会用 `verify_evidence` 对 `witness_rows` 里的 `net_cents` 重新加总校验，算不对直接报错，不把可疑数字端到你面前。

### 4. 只读 SQL 沙箱拦截（`ledgerwitness sql "DROP TABLE transactions"`）

```text
Error: Read-only SQL must start with SELECT or WITH.
```

退出码为 **`2`**。除了外层语法预检，底层 SQLite 连接还叠加了 URI `mode=ro`、`PRAGMA query_only = ON`、默认拒绝的 `set_authorizer` 白名单以及 `set_progress_handler` 步数上限四层防线。

---

## 更多常用问法

```powershell
ledgerwitness ask "按分类汇总支出"
ledgerwitness ask "最贵的5笔消费"
ledgerwitness ask "每月消费趋势"
ledgerwitness ask "北门咖啡一共花了多少"
ledgerwitness ask "有哪些自动续费"
ledgerwitness ask "有没有重复扣款" --format json
```

- 问“本月”时会按你电脑当前的系统月份查询。演示数据在 2026 年 1–3 月，查样例时建议直接写出月份（如 `2026年3月`）。
- 离线路由器只支持一组明确的中英文模板，遇到不支持的问法会直接给出示例问法并以退出码 `2` 退出，不会胡乱猜测。
- 问“自动续费”或“重复扣款”时，会先用 SQL 拉出按时间排序的流水，再调用与 `audit` 完全一致的确定性规则。

---

## 命令速查与退出码

数据库路径按 `--db 路径` > 环境变量 `LEDGERWITNESS_DB` > 当前目录 `.\ledgerwitness.db` 的优先级查找。
所有命令都支持 `--format text|json`。JSON 输出中所有以 `_cents` 结尾的金额字段均为整数分。

| 命令 | 用途 |
| --- | --- |
| `init` | 创建本地 SQLite 账本，或校验已有账本的 schema |
| `import 文件 [--source auto\|wechat\|alipay\|generic]` | 整份 CSV 校验通过后再原子写入，输出新增、更新、跳过、转账、退款统计 |
| `summary [--month YYYY-MM]` | 展示净支出、收入、退款冲销、排除自转、分类统计、前五名商户、SQL 与证据编号 |
| `audit [--month YYYY-MM] [--window-minutes 10] [--fail-on-findings]` | 持久化本次审计记录，列出风险项与排除项说明 |
| `sql "SELECT ..."` | 执行单条只读 `SELECT` 或非递归 `WITH ... SELECT`；JSON 使用位置数组保留重名列 |
| `ask "问题"` | 本地离线解析中英文提问，输出结论、SQL、参数与逐笔证据行 |

### 退出码说明

| 退出码 | 含义 |
| :---: | --- |
| `0` | 执行成功（包含未加 `--fail-on-findings` 的 `audit`，或仅存在 `INFO` 提示项时） |
| `1` | `audit --fail-on-findings` 检测到至少 1 条 `HIGH` 或 `MEDIUM` 级别告警 |
| `2` | 参数/输入非法、CSV 或数据库错误、不支持的 `ask` 问法、SQL 语法错误或被只读沙箱拦截（错误信息输出到 `stderr`） |

---

## 导入你自己的账单

```powershell
$env:LEDGERWITNESS_DB = ".\private\my-bills.db"
ledgerwitness init
ledgerwitness import ".\private\微信支付账单.csv" --source auto
ledgerwitness summary --month 2026-03
ledgerwitness audit --month 2026-03 --window-minutes 5
```

- **微信与支付宝账单**：直接导入明细 CSV，**保留开头的说明行即可**。原生支持 UTF-8、带 BOM 的 UTF-8 和 GBK 编码。如果拿到的是 `.xlsx` 表格，请先另存为 CSV。
- **通用银行卡 CSV**：参考 [examples/bank.csv](examples/bank.csv)，最小格式如下：
  ```csv
  date,merchant,description,amount,direction,transaction_id,refund_of,status
  2026-02-02,Campus cafe,Lunch,24.80,expense,C01,,posted
  2026-02-03,Campus cafe,Returned drink,6.00,refund,R01,C01,posted
  ```
- **金额与方向**：人民币元，最多两位小数。同时支持单列正负金额（无方向列时负数为支出、正数为收入）以及分开的借方/贷方列。
- **退款配对**：退款行带有 `refund_of` 或与原订单号一致时可直接精准配对（支持部分退款）；无原单号时仅在“同来源、同商户、同金额、90 天内”条件下做保守匹配。无法确定的退款单列在 `Unmatched credits`，绝不硬猜。配对成功的退款冲减原消费所在月份。
- **安全重导**：同一份账单可以放心重复导入；没有平台单号的记录会用归一化内容加文件内出现序号生成指纹。

---

## 隐私说明与当前边界

先把当前能做什么、不能做什么讲清楚：

- **本地 SQLite 文件未加密**：账本就是普通 SQLite 文件，能访问 `.db`、原始 CSV 或导出 JSON 的人就能看到你的流水明细。请妥善保管个人账单，不要提交进 Git，也只打开自己信任的本地数据库。
- **只读沙箱防写不脱敏**：沙箱用于阻止写库、改表、`PRAGMA`、`ATTACH` 和恶意慢查询，它默认允许你查看自己账本中的全部列，不做数据脱敏或权限隔离。
- **暂不支持跨平台自动去重**：如果同一笔消费既出现在微信账单里，又出现在扣款银行卡账单里，同时导入会被统计两次。导入前请自行规避同一笔支出的重复渠道。
- **启发式规则仅作提醒**：分类基于商户关键词；续费识别至少需要连续 3 笔且前两笔金额一致；异常消费至少需要同分类 5 笔历史记录。规则只是提醒你核对小票，不会替你改账。
- **纯离线范围**：当前版本没有云端服务、Web 页面或在线大模型调用。后续可选的 LLM 查询规划器评测见 [ROADMAP.md](ROADMAP.md)。

---

## 文档与本地开发

运行全部自动化测试与代码风格检查：

```powershell
.\.venv\Scripts\python.exe -m pytest -v
.\.venv\Scripts\ruff.exe check src tests
```

- [架构与数据流](docs/architecture.md) — 模块边界、SQLite 表结构、退款冲销、审计规则与只读沙箱设计
- [生态与技术调研](docs/research.md) — 与 Beancount、Firefly III、Actual Budget、Paisa、ezBookkeeping、中文账单导入工具及 SQLite 沙箱方案的实证对比
- [开发路线](ROADMAP.md) · [变更日志](CHANGELOG.md)
