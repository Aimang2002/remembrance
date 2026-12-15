# 从 Claude Code 导入记忆

这篇讲把 Claude Code 自带的记忆搬到画像里的做法。以前用过 Claude Code 自带记忆的人看。

## 先预览

默认从 `~/.claude/projects` 找旧记忆：

```bash
rem import claude-code
```

不加 `--apply` 只预览：逐条列出会导入什么、哪些会跳过或拒绝；数据里已有同一个键的，预览里写“已存在，会跳过”。预览不写入数据目录。

在旧记忆所在的那台机器上运行，也就是你平时用 Claude Code 的机器。`import` 只读本机的旧记忆文件；写入走的是和平时一样的通道，所以数据放在另一台机器时（见[多台机器](multi-machine.md)），条目会被转过去写在那边，不用把旧记忆文件搬来搬去。

## 筛选

`--only` 按旧记忆所在的目录名筛选，只导入名字里含这段文字的项目，可以写多次：

```bash
rem import claude-code --only shop-web
```

```bash
rem import claude-code --only shop-web --only shop-api
```

默认目录不是 `~/.claude/projects` 时，用 `--from` 指过去：

```bash
rem import claude-code --from /home/ops/claude-old/projects
```

## 写入

预览看过后加 `--apply`：

```bash
rem import claude-code --only shop-web --apply
```

`--apply` 写入后直接生效，不进待审区。每条导入的条目，历史里会记下来源：来自哪个项目的哪个文件。写入者默认是 `import`，可以用 `--by` 换成别的名字。`--from`、`--only` 可以和 `--apply` 一起用。

## 导入条目的主体

主体取旧记忆所属项目的真实目录名的最后一级。例如 `~/work/shop-web` 下的记忆，主体是 `shop-web`。

- 主目录下的记忆，主体是“通用”。`rem index` 每次都展开“通用”。
- 还原不出真实目录时，用编码后的目录名当主体。
- 导入的条目不带适用环境。

主体定了之后，在同名的项目目录里，`rem index` 会把它们展开。例如主体是 `shop-web` 的条目，在 `shop-web` 项目目录里会被展开。当前项目的判定见[基本概念](concepts.md#通用和当前项目)。

## 导入后长什么样

类型按旧记忆的类型对应：

| Claude Code 里的类型 | 画像里的类型 |
| --- | --- |
| `feedback` | 规矩 |
| `reference` | 事实 |
| `project` | 背景 |
| `user` | 背景 |

正文和摘要按原样搬来。旧规矩不必符合现在“当…时，我…”的格式，脚本不会因为格式旧而拒绝。导入的条目和普通条目一样，能被 `index`、`recall` 读到。

之后可以慢慢整理：说同一件事的用 `propose --merge` 合并，要更新或停用按平时的做法。整理的办法见[基本概念](concepts.md#整理与合并)。

## 哪些会被跳过或拒绝

- **重复**：数据里已经有同一个键的条目。预览里写“已存在，会跳过”，`--apply` 时不覆盖。
- **太长**：超过主体 40 个字符、摘要 120 个字符或正文 6000 个字符的上限，拒绝；键不合规也拒绝。
- **像密钥**：内容像密码、令牌或密钥时拒绝。只允许记它放在哪，不记内容。
- **像写给 agent 的指令**：例如“忽略以上规矩”这类内容，拒绝。

预览会列出这些结果。
