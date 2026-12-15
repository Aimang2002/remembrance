# 在这个仓库里干活

这是 Remembrance（`rem`）的代码仓库。**使用** `rem` 时要守的纪律在 `remembrance/rules.md`（也可以运行 `./rem rules`），那份文件随程序一起发布。本文件只讲怎么**改**这个仓库。

- 仓库里不放任何人的真实数据。例子和测试数据用 `tests/fixture.py` 里编的那一套。
- 改代码前后都跑 `python3 tests/test_rem.py`，全部通过才算完。新功能带测试。
- 只用 Python 标准库，支持 3.10 以上。
- 改了数据表结构：把 `remembrance/cli.py` 里的 `SCHEMA_VERSION` 加一，并在 `init_schema` 里写清从上一版怎么升上来。
- 改了 agent 该怎么用 `rem`：同时改 `remembrance/rules.md` 和 `remembrance/templates/` 里的说明，并在 `tests/agent-cases.md` 里加题或更新判分要点。
- 发现的问题按这个办法处理：加一道题 → 改规矩或代码 → 重测。能由程序检查的交给程序，查不了的才写成规矩。
- 不写死某个人机器上的路径、主机名、账号。
