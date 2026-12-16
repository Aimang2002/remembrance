# 接入 agent

这篇讲怎么把画像接到 Claude Code、读 `AGENTS.md` 的 agent 和其他 agent 上，以及 agent 接入后会怎么读写。正在接入或换 agent 的人看。

下面的命令写 `rem`；从仓库直接用的写成 `./rem`。

## Claude Code

运行：

```bash
rem setup
```

它主要装两样东西：

- `~/.claude/skills/remembrance/SKILL.md`：Skill 说明。告诉 Claude，第一次写入前先读 `rem rules`，开工跑 `rem index`，碰到主体先 `recall`，用户说的当场用 `save` 记下，从用户做法里学到的经验用 `learn`，读到“把握：不足”的条目先问用户。
- `~/.claude/CLAUDE.md` 里一段带标记的指令：每个会话都读。它规定写入走画像、不往 Claude Code 自带的记忆里写新内容、连不上数据机器时要说明。旧记忆可以读，和画像不一致时以画像为准。

它还会在需要时建立 `rem` 链接，并创建数据目录。`CLAUDE.md` 里别的内容不动。先看它要写什么：

```bash
rem setup --print
```

新会话才生效，已经开着的会话读不到新指令。想把 Claude Code 自带的旧记忆搬进来，见[从 Claude Code 导入记忆](import.md)。装好后怎么确认 agent 在用，见[安装与卸载](install.md#确认-agent-用上了)。撤掉接入用 `rem uninstall`。

### 可选的启动钩子

如果希望每次开新会话就自动运行 `rem index`：

```bash
rem setup --hook
```

它在 Claude Code 的 `settings.json` 里加一个 SessionStart 钩子，会话启动时运行 `rem index`。这是可选项；不需要可以不加。`rem uninstall` 会把它删掉，别的设置不动。`rem doctor` 也会检查它装没装。

加 `--print` 可以只预览钩子内容，不改文件：

```bash
rem setup --print --hook
```

## 读 AGENTS.md 的 agent

把 `<路径>` 换成那个 agent 每次都会读的指令文件，例如它的 `AGENTS.md`：

```bash
rem setup --agent generic --file <路径>
```

写进去的那一段包含使用 `rules`、`index`、`recall`、`save`、`learn` 的要求，带起止标记，文件里别的内容不动。下一次会话生效。不加 `--file` 时只打印这一段，不改文件。细节见[安装与卸载](install.md)。

也可以让那个 agent 自己装：把[给 agent 的安装说明](agent-install.md)的链接交给它。

## 其他 agent

用上面那段 generic 片段（不加 `--file` 打印出来）。把它放进那个 agent 每次都会读的说明或系统提示，并确保它能运行 shell 命令、能调用 `rem`（多台机器时按[多台机器共用一份数据](multi-machine.md)配好 `remote`）。没有这些条件的 agent 用不了。

接入时让它知道三件事：入口是 `rem`；第一次先运行 `rem rules`，照它做；每次开工先运行 `rem index`。

## agent 实际会怎么用

这些行为都写在 `rem rules` 里。第一次接入先让它读：

```bash
rem rules
```

开工时先运行：

```bash
rem index
```

`index` 只展开“通用”和当前项目的条目，其他主体只列键名；末尾会列出别的环境和条数。

任务碰到某个主体或关键词时：

```bash
rem recall shop-web
```

它会读出这个主体下的全部条目。要去另一台机器或另一个项目操作时，加 `--host` 或 `--project`。带 `⚠` 的是为别的环境记的近似条目，只能参考。

用户说的话当场记。例如用户说“汇报先说结论”：

```bash
rem save --key report-conclusion-first --kind rule --subject 汇报 --summary '汇报开头先说结论' --body '当向用户汇报时，我先把结论放在最前面。' --by claude-code --quote '汇报的时候先说结论（2026-12-15）'
```

用户说的写入带 `--quote` 原话；agent 亲手核实的事实（地址、端口、路径、状态）用 `rem observe` 并附 `--evidence`；从用户的做法里学到的经验用 `rem learn` 并附 `--evidence`，立即生效但带“把握：不足”；合并、想改用户说过的条目和“你看着办”用 `rem propose`，进待审区；发现可疑但核实不了用 `rem flag`。核实的事实只能用 `observe` 写事实和背景，不能用它写规矩。写入类命令都要带 `--by`。

脚本列出字面很像的已有条目并停下时，是同一件事就换成那一条的键再运行，确实是新的就加 `--new`。待审区里的内容不算数，agent 不能照它办事，也不能自己批准；用户明确说批准或驳回后，才用 `approve` 或 `reject` 代他执行。

读到带“把握：不足”的条目，agent 照做前会先问你一句，比如“我打算像上次那样……，可以吗？”。你说可以，它用 `confirm` 定下来，以后不再问；你说不是，它用 `retire` 停用；你只说这次不用，画像不动。

收尾时它回头看一遍这次对话，把讲怎么干的指示和纠正补上，想一想有没有值得 `learn` 的经验，然后列出这次记了哪些、学到了哪些、提了哪些待审；一条都没有就写“这次没有要记的”。每次写入后，它用一句话告诉你记了什么。这些收尾和汇报的要求也都在 `rem rules` 里。

## 完整示例

下面是一串完整命令，从一份空数据开始按顺序运行。这样合并提议的编号会是 1；你自己的数据里，编号以 `rem pending` 显示的为准。

这些命令用户本人也能直接运行。写入类命令的 `--by` 填自己的名字即可；下面用户自己保存那条用 `--by user`，把 `user` 换成你的名字。

用户先自己记下一条旧规矩：

```bash
rem save --key shop-web-release-old --kind rule --subject shop-web --summary 'shop-web 发版前先跑测试' --body '当在 shop-web 发版时，我先运行 make test。' --by user --quote '发版前先跑测试（2026-12-01）'
```

agent 核实了一条关于 `devbox` 的事实，带上证据：

```bash
rem observe --key devbox-ssh --kind fact --subject devbox --summary 'devbox 的 SSH 端口' --body 'devbox 的 SSH 端口是 2202。' --by claude-code --evidence '查看 devbox 的 sshd 配置，并用 2202 端口连上过（2026-12-15）'
```

agent 把这条标成存疑：

```bash
rem flag devbox-ssh --reason 'SSH 端口可能已经换了，用户也不确定' --by claude-code
```

用户同意后，把它的适用范围改成只在 `devbox` 上：

```bash
rem scope devbox-ssh --applies 'host=devbox' --by claude-code
```

agent 看到用户发版前让它先停掉 `devbox` 上的旧容器，记下这条经验，附上看到了什么：


```bash
rem learn --key shop-web-stop-old-container --subject shop-web --summary 'shop-web 发版前先停 devbox 上的旧容器' --body '当给 shop-web 发版时，我先停掉 devbox 上的旧容器。' --new --by claude-code --evidence '12-14 发版前，用户让我先 docker stop 旧容器'
```

这里带了 `--new`：`shop-web` 下已经有一条讲发版的规矩，脚本会先把它列出来让 agent 对照，确认不是同一件事才加 `--new` 写入。

它立即生效，但读出来带“把握：不足”。agent 又猜了一条依据很弱的：

```bash
rem learn --key shop-web-release-wednesday --subject shop-web --summary 'shop-web 只在周三发版' --body '当给 shop-web 发版时，我先看今天是不是周三。' --new --by claude-code --evidence '这次发版在周三，上次好像也是，用户没有说过原因'
```

看学到的条目、各见过几次：

```bash
rem learned
```

下次发版时，agent 读到这两条，先问用户：“我打算像上次那样先停掉旧容器，可以吗？”用户说可以，agent 定下来：

```bash
rem confirm shop-web-stop-old-container --quote '对，以后都先停（2026-12-15）' --by claude-code
```

用户说周三那条不是规矩，只是碰巧，agent 停用它：

```bash
rem retire shop-web-release-wednesday --quote '不是非得周三，碰巧而已（2026-12-15）' --by claude-code
```

后来用户换了个说法又讲了一遍跑测试的事，agent 没认出是同一件事，另记了一条：

```bash
rem save --key shop-web-test-first --kind rule --subject shop-web --summary 'shop-web 上线前测试要过' --body '当准备把 shop-web 推上线时，我确认测试全部通过。' --new --by claude-code --quote '上线前测试得是过的（2026-12-15）'
```

现在有两条在说同一件事的规矩。agent 提出合并成一条：

```bash
rem propose --key shop-web-release-check --kind rule --subject shop-web --summary 'shop-web 发版前先跑测试' --body '当在 shop-web 发版时，我先运行 make test，通过了再发。' --merge shop-web-release-old,shop-web-test-first --by claude-code --reason '两条在说同一件事，合并成一条'
```

看待审区，会看到合并提议的编号是 1：

```bash
rem pending
```

用户批准后执行，再演示撤回合并：

```bash
rem approve 1 --quote '合在一起可以（2026-12-15）' --by claude-code
```

```bash
rem unmerge shop-web-release-check --by claude-code
```

撤回后，两条旧规矩恢复生效。

接着演示角色。用户说：“shop-web 和 shop-api 是公司的项目，/home/me/side 下面是我自己的。”agent 用他的原话定义两个角色：

```bash
rem role set 公司 --when 'project=shop-web,shop-api' --quote 'shop-web 和 shop-api 是公司的项目（2026-12-15）' --by claude-code
```

```bash
rem role set 个人 --when 'path=/home/me/side' --quote '/home/me/side 下面是我自己的（2026-12-15）' --by claude-code
```

用户又说“公司这边提交用公司的署名”。这句话明显只针对公司，所以带上 `role=公司`：

```bash
rem save --key company-commit-author --kind rule --subject 代码提交 --summary '公司项目提交用公司署名' --body '当在公司的项目里提交代码时，我用公司的署名。' --applies 'role=公司' --by claude-code --quote '公司这边提交用公司的署名（2026-12-15）'
```

在个人目录下开工（这里用 `REM_CWD` 假装当前目录在 `/home/me/side/notes-cli`）。`index` 写着当前角色是“个人”，公司那条做法列在“别的角色下的做法（参考）”一节里：看得到，但不当成这里该做的事：

```bash
REM_CWD=/home/me/side/notes-cli rem index
```

读出整条时，它会标明这是“公司”角色下的做法，只作参考。要在这里替公司办事时，指明角色再查，它就成了该照做的那一条：

```bash
REM_CWD=/home/me/side/notes-cli rem recall --key company-commit-author --role 公司
```

看定义了哪些角色、各挂了几条旁支：

```bash
rem role
```

## 补充：几个容易卡住的地方

**更新一条已有的条目**，只需要带上键和要改的那一项，其余沿用原来的：

```bash
rem save --key devbox-ssh --body 'ssh -p 2203 dev@devbox.example.test' --quote '端口换成 2203 了' --by claude-code
```

**用户自己批准提议**时，`--quote` 写自己当时的意思就行，它只是留个记录：

```bash
rem approve 1 --quote '可以，就这么办' --by me
```

**`propose` 不会被查重拦下**，但如果已有条目字面上很像，它会在输出里提醒一句，批准前对照一下。

**`rem index` 的输出怎么读**：

```
## 通用（2）
- [规矩] report-short — 汇报先说结论
- [规矩] no-send-without-yes — 发消息前先给我看原文

## devbox（1）：devbox-ssh

另有 3 条是为别的环境记的，没有列出。要去那个环境操作时，指明它再查：
  index --host devbox（3 条）
```

前两行是被展开的主体，一条一行，写着类型、键和摘要。`## devbox（1）：devbox-ssh` 是没展开的主体，只列了键名，用 `rem recall devbox` 读它的内容。最后一段是只适用于别的机器或项目的条目，加上给出的参数再查就能看到。
