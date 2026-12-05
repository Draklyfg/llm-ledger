# llm-ledger

[![CI](https://github.com/Draklyfg/llm-ledger/actions/workflows/ci.yml/badge.svg)](https://github.com/Draklyfg/llm-ledger/actions/workflows/ci.yml)

[English](README.md) | **简体中文**

把多家 LLM 提供商的 API 用量和花费，记在同一本本地账上。

`llm-ledger` 是个小命令行工具：不管用量来自 OpenAI、Anthropic、Google、DeepSeek、xAI 还是你自己的服务，都记进本机的一个 SQLite 数据库，再按内置价格表算钱。月底最想知道的那几个问题——总共花了多少、花在哪家、哪个 key 花的、是不是快超预算了——它都能答。

不用注册账号，不发网络请求，没有遥测。用量数据一步都不会离开你的机器。

## 功能

- **一家一本账，不用来回切换。** 手动记的和批量导入的共用一套结构：时间戳、提供商、模型、输入/输出/缓存 token、API key 标签（只是你自己起的名字，永远不是密钥本身），还有备注。
- **算钱算得准。** token 数是整数，金额用 `Decimal` 算，存储和汇总都是整数微美元（micro-dollars），加多少遍都不会漂。
- **内置价格表**（美元 / 每 100 万 token，输入/输出/缓存三档），覆盖 OpenAI、Anthropic、Google、DeepSeek、xAI 的现行模型，文件里标了日期，也可以用自己的价格文件覆盖。查不到价格的模型会明说 *unpriced*，不会悄悄按 $0 算。汇总时如果一组里既有已定价又有未定价的模型，会显示已定价部分的小计并标上 `+ unpriced`，小计照样计入总计；只有整组都没有价格时，才显示一个光秃秃的 `unpriced`。
- **导入可以放心重跑。** 每行导入数据都按内容做哈希，同一个文件导入第二遍什么都不会多。格式不对的行会被单独挑出来报告，不会因为一行坏数据整批失败。
- **预算，赶在账单吓人之前。** 可以设全局的月预算，也可以按提供商分别设。`summary` 和 `check` 到 80% 会警告，超了会明确报错。
- **导出还能再导回来。** 账本可以导成 CSV 或 JSONL，格式和导入完全一致，导出去的文件原样导回来不会丢东西。

## 安装

需要 Python 3.11 或更新版本。运行时只用标准库，没有第三方依赖。

```sh
pip install .
llm-ledger --help
```

开发环境：

```sh
python3 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m pytest
```

## 快速上手

```sh
# 手动记一笔
llm-ledger add --provider openai --model gpt-4o \
    --input-tokens 12500 --output-tokens 830 --cached-tokens 4000 \
    --key-label work --note "weekly report draft"

# 导入用量文件（CSV 或 JSONL）
llm-ledger import usage-december.csv

# 这个月按提供商分组花了多少？
llm-ledger summary --period month --by provider

# 设个预算，再检查一下
llm-ledger budget set --global --amount 50
llm-ledger check
```

账本文件的位置依次看：`$LLM_LEDGER_DB`、`--db PATH`，都没有的话默认放在 `~/.local/share/llm-ledger/ledger.db`（遵循 `$XDG_DATA_HOME`）。

## 命令一览

| 命令 | 用途 |
| --- | --- |
| `add` | 手动记一条用量。 |
| `import FILE` | 批量导入 CSV 或 JSONL；重复的行跳过，坏行逐行报告。只要有行被拒，退出码就是 1。 |
| `summary` | 按提供商、模型、key 标签（或三者组合）汇总，时间范围用 `--period day\|week\|month\|all`，或 `--from`/`--to` 指定区间。 |
| `budget set/list/remove` | 管理月预算，全局或按提供商。 |
| `check` | 把本月花费（或 `--month YYYY-MM` 指定的月份）和预算对比。 |
| `export` | 把账本导出为 CSV 或 JSONL。 |
| `prices` | 查看当前生效的价格表和它的“截至”日期。 |

`summary` 和 `check` 的退出码：`0` 在预算内，`1` 达到或超过 80% 警告线，`2` 已超预算。

## 导入格式

带表头的 CSV，或者每行一个 JSON 对象（JSONL）。字段如下：

```text
timestamp,provider,model,input_tokens,output_tokens,cached_tokens,key_label,note
2026-12-01T08:30:00Z,openai,gpt-4o,12500,830,4000,work,weekly report draft
```

- `timestamp`——ISO 8601；带时区偏移的会换算成 UTC，没写时区的按 UTC 处理。只写日期的话，算那天的零点。
- `cached_tokens`——`input_tokens` 里走提供商提示缓存的那部分，不能超过 `input_tokens`。
- `cached_tokens`、`key_label`、`note` 可以不填。

## 价格与覆盖

内置价格表是 `llm_ledger/data/prices.json`，带一个 `as_of` 日期。里面的价格都是官方标价，提供商改价不会通知任何人，所以记得看日期，对不上的自己覆盖：

```json
{
  "as_of": "2027-01-15",
  "models": {
    "openai/gpt-4o": { "input": "2.00", "output": "8.00", "cached_input": "1.00" },
    "my-provider/my-model": { "input": "0.50", "output": "1.50" }
  }
}
```

```sh
llm-ledger --prices-file my-prices.json summary
```

覆盖文件里列出的模型会被替换，也可以新增；没列到的继续用内置表。某个模型没有 `cached_input` 价格时，缓存 token 按输入价计费。

## 设计说明

- 存储就是单个 SQLite 文件，用标准库的 `sqlite3` 模块。两张表：`entries` 和 `budgets`。
- 导入的行带一个按规范内容算出的 SHA-256 哈希，并有唯一约束——导入能幂等靠的就是它。手动 `add` 的条目会在哈希里掺一个随机 nonce，所以同一笔调用手动记两次，第二条不会被当成重复吞掉。
- 费用是出报告时按价格表现算的，所以改了价格，历史账目会跟着一致地重新计价。

## 局限

- 只负责记账，不负责采集：不会自动去轮询各家提供商的计费 API。数据得从你自己的导出文件或日志喂进来。
- 只支持一种货币（USD）和一种预算周期（自然月，UTC）。
- 价格按标价算；谈下来的折扣、免费额度这些没有建模——用价格覆盖文件对齐你的实际合同价。

## 许可证

MIT — 见 [LICENSE](LICENSE)。
