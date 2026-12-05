# 示例：一周的用量，从导入到查预算

[English](README.md) | **简体中文**

这个文件夹里的 `sample-import.csv` 是一周的虚构 API 用量：6 家提供商、8 次调用，key 标签有 `work`、`side-project` 和几个 `personal`。其中一行 `mistral/mistral-large` 是故意选的——这个模型不在内置价格表里，正好可以看未定价的用量在报表里长什么样。

下面这段会话是在这个文件夹里对着一个临时账本跑的，输出是从真实运行里复制的，不是手写的。

## 导入

```console
$ llm-ledger --db demo.db import sample-import.csv
imported 8 new row(s), 0 duplicate(s) skipped, 0 rejected
```

## 汇总

```console
$ llm-ledger --db demo.db summary --period month --by provider
period: 2026-12-01T00:00:00Z .. 2027-01-01T00:00:00Z  (prices as of 2026-12-05)
group                                           calls        input       output       cached               cost
---------------------------------------------------------------------------------------------------------------
anthropic                                           2       484400        82950       120000            $1.2714
deepseek                                            1      1250000       310000       900000            $0.2534
google                                              1       540800        96300            0            $0.4030
mistral                                             1        76400        19800            0           unpriced
openai                                              2      2392340       522110      1560000            $1.3090
xai                                                 1        45200        12800            0            $0.3276
---------------------------------------------------------------------------------------------------------------
TOTAL (priced rows)                                 8      4789140      1043960      2580000 $3.5644 + unpriced rows

unpriced models (no price in table, excluded from cost totals):
  mistral/mistral-large
```

已定价的行合计 $3.5644。mistral 那一行计入调用次数和 token 总数，但标为 `unpriced` 并在表格下方单独列出——它被排除在金额总计之外，而不是被悄悄按 $0 算。所以这个总计应该看作实际花费的下限。

## 查预算

设一个全局月预算 $4，再查一下 12 月的情况：

```console
$ llm-ledger --db demo.db budget set --global --amount 4
budget set: global monthly limit $4.0000

$ llm-ledger --db demo.db check
month: 2026-12
budget global: $3.5644 of $4.0000 (89.1%) - WARNING (some rows unpriced, spend is a lower bound)

$ echo $?
1
```

89.1% 已经过了 80% 的警告线，所以 `check` 退出码是 1。预算内很宽裕时退出 0，超支时退出 2——所以它可以挂在定时任务或 CI 里，赶在账单吓人之前先提醒你。

## 同一个文件再导一遍，什么都不会变

```console
$ llm-ledger --db demo.db import sample-import.csv
imported 0 new row(s), 8 duplicate(s) skipped, 0 rejected
```

导入的行按内容做哈希，所以重复导入是安全的——不管是每晚的定时任务和手动导入撞上了，还是同一个文件上周已经喂过一次。
