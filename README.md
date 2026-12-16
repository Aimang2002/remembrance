<div align="center">

# Remembrance

**为 AI 智能体提供可共享、可追溯的个人工作画像，让每一个智能体都按你的方式协作。**

[![test](https://github.com/Aimang2002/remembrance/actions/workflows/test.yml/badge.svg)](https://github.com/Aimang2002/remembrance/actions/workflows/test.yml)
[![license](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![python](https://img.shields.io/badge/python-3.10%2B-blue.svg)](pyproject.toml)

</div>

Remembrance 把你的工作方式、环境信息和协作约定沉淀为一份结构化的画像，供 Claude Code、Codex 等智能体共同使用。智能体通过统一的命令行接口 `rem` 按需读取、即时更新，并遵循同一套协作纪律，从而在不同会话、不同机器、不同智能体之间保持一致的协作体验。

- **按需加载**：只取当前机器、项目和角色用得上的内容，不占用多余的上下文。
- **持续学习**：记录你明确提出的要求，也从你的做法中总结经验，并在把握不足时主动确认。
- **本地优先**：数据保存在你自己的机器上，程序与数据分离，每一次改动都有记录、可回退。

## 目录

- [特性](#特性)
- [它长什么样](#它长什么样)
- [环境要求](#环境要求)
- [安装](#安装)
- [快速开始](#快速开始)
- [常用命令](#常用命令)
- [数据在哪](#数据在哪)
- [卸载](#卸载)
- [文档](#文档)
- [开发](#开发)
- [参与贡献](#参与贡献)
- [许可证](#许可证)

## 特性

- **按环境取用**：开工只展开当前机器、当前项目用得上的条目；其他主体只列键名，其他环境只给提示，用到再取。不把整份记忆塞进上下文。
- **分得清角色**：既做公司的事又做自己的事时，大部分条目两边共用；只有账号、署名、汇报对象这类因身份而不同的做法挂在各自角色下。开工时 agent 就知道现在是哪个角色，不用猜。
- **记得快**：用户说一句，一条命令当场记下；同一件事不会记两遍。
- **分得清来源**：用户说的立即生效；agent 核实的事实带证据、可退回；导入的旧记忆原样保留。
- **学到的先问再做**：agent 从你的做法里总结的经验立即可用，但照做前会先问你一句。你说可以才算定下，没人再提就慢慢淡出。
- **有历史**：每条旧值都留着，记错了能退回。
- **多台机器一份数据**：别的机器用同一个命令经 SSH 读写同一份；连不上时读本机副本，写入暂存后补记。
- **程序和数据分开**：仓库里只有通用的程序，不含任何人的数据。数据在本机的数据目录里，不进任何仓库。

## 它长什么样

下面的输出来自测试用的假数据，人、机器、项目都是编的；为了短一点，删掉了几行。

agent 开工时运行 `rem index`，拿到一份很短的目录。当前项目和“通用”的条目展开，其余只列键名，用到再取：

```text
办公画像：当前环境适用 15 条，0 条待审（待审的不算数），0 条被标记 ⚑
当前环境：机器 laptop，系统 mac，目录 me/shop-web
下面只展开“通用”和当前项目的条目；其余主体只列键名，用到时 recall <主体> 读整张卡。

## 通用（3）
- [规矩] no-send-without-yes — 代我给别人发消息前：先给我看原文，等我说“发”
- [规矩] report-short — 向我汇报时：先结论，再分两三小段，一次只给一个要定的事
- [规矩] small-blast-radius — 做接口和架构设计时：用标准做法，让以后的改动范围小

## devbox（2）：deploy-token-location、devbox-ssh

## shop-web（2）
- [规矩] shop-web-stop-old-container — shop-web 发版前先停 devbox 上的旧容器 〔还没问过他〕
- [事实] shop-web-release — shop-web 怎么发到 dev 环境  〔project=shop-web〕

另有 2 条是为别的环境记的，没有列出。要去那个环境操作时，指明它再查：
  index --host devbox（2 条）
```

带 `〔还没问过他〕` 的那条是 agent 自己从用户的做法里总结的。读出整条时，它带着依据和原因：

```text
### shop-web-stop-old-container  [规矩｜shop-web｜更新 2026-12-15]
摘要：shop-web 发版前先停 devbox 上的旧容器

当给 shop-web 发版时，我先停掉 devbox 上的旧容器。

把握：不足。只见过他这么做 1 次，很可能只是那次的安排；照着做之前问他一句，比做错了让他来纠正省事。
依据：12-14 发版前，用户让我先 docker stop 旧容器
```

所以下次发版时，agent 会先问一句“我打算像上次那样先停掉旧容器，可以吗？”。你说可以，它就定下来，以后不再问；你说不是，它就停用这一条。

## 环境要求

- Python 3.10 及以上，只用标准库，没有第三方依赖。
- macOS 或 Linux。
- 多台机器共用一份数据时，需要能用 SSH 连到存数据的那台机器。

## 安装

### 让 agent 帮你装

把下面这句话交给你的 agent（Claude Code、Codex 等能运行命令的都行）：

```text
请阅读 https://github.com/Aimang2002/remembrance/blob/main/docs/agent-install.md ，按里面的步骤为我安装并接入 Remembrance。
```

它会装好程序、把自己接上去、读一遍协作纪律并自检。改任何文件前会先给你看要改什么。那份说明写了它会做的每一步：[给 agent 的安装说明](docs/agent-install.md)。

### 手动安装

从仓库直接用：

```bash
git clone https://github.com/Aimang2002/remembrance.git
```

```bash
cd remembrance
```

用 pip 或 pipx 安装、卸载的办法见[安装与卸载](docs/install.md)。

## 快速开始

### 1. 接入 agent

Claude Code：

```bash
./rem setup
```

其他 agent，把 `<路径>` 换成它每次都会读的指令文件：

```bash
./rem setup --agent generic --file <路径>
```

后一条会打印一段指令，把它放进那个 agent 每次都会读的文件里（例如它的 `AGENTS.md`）。新开的会话生效。

### 2. 对 agent 说一句话

例如：

> 以后汇报先说结论。

agent 会当场记下，并用一句话告诉你记了什么。平时不用说“记住”，也不用说“以后”。

### 3. 确认装好了

```bash
./rem doctor
```

## 常用命令

这些命令主要由 agent 运行，你自己也可以直接用。

| 命令 | 作用 |
| --- | --- |
| `rem index` | 列出当前环境用得上的条目，开工先跑 |
| `rem recall <主体或关键词>` | 读一个主体的整张卡，或按关键词搜索 |
| `rem save` | 记下用户说的话，附原话，立即生效 |
| `rem observe` | 记下 agent 亲手核实的事实，附证据 |
| `rem learn` | 记下 agent 从用户做法里总结的经验，照做前会先问 |
| `rem confirm <键>` | 用户认可一条学到的经验，以后直接照做 |
| `rem propose` | 提出合并或修改，进待审区，用户批准后才生效 |
| `rem retire <键>` | 停用一条，历史保留 |
| `rem revert <键>` | 把一条退回上一个版本 |
| `rem role` | 查看当前角色和已定义的角色；`role set` / `role drop` 定义或删除角色 |
| `rem rules` | 查看协作纪律全文 |
| `rem where` | 查看数据目录在哪 |

完整的命令和参数用 `rem --help` 和 `rem <命令> --help` 查看。

## 数据在哪

数据在本机的数据目录里，默认是 `~/.remembrance`，用 `rem where` 可以查。里面是一个 SQLite 文件和它的文本备份。多台机器共用时，数据只放在一台机器上，办法见[多台机器共用一份数据](docs/multi-machine.md)。

## 卸载

撤掉接入（Skill、指令文件里的那一段、可选的启动钩子），数据不动：

```bash
./rem uninstall
```

连程序一起卸掉的办法见[安装与卸载](docs/install.md)。

## 文档

- [给 agent 的安装说明](docs/agent-install.md)：交给 agent，让它自己装好并接入。
- [安装与卸载](docs/install.md)：从仓库直接用、pip/pipx 安装，接入和卸掉，`rem doctor` 自检，确认 agent 在用，数据目录。
- [基本概念](docs/concepts.md)：条目的类型、主体、“通用”和当前项目、适用环境、来源、把握和淡出、标记、历史、退回、合并和待审区。
- [接入 agent](docs/agents.md)：Claude Code、读 `AGENTS.md` 的 agent 和其他 agent；agent 实际怎么读写和完整命令示例。
- [多台机器共用一份数据](docs/multi-machine.md)：`remote` 文件、调用方环境、断线时的读副本和暂存写入。
- [从 Claude Code 导入记忆](docs/import.md)：预览、写入、类型对应、主体和会跳过或拒绝的情况。
- [常见问题](docs/faq.md)：空画像、退回、agent 为什么先问、学错了怎么办、自己运行命令、加自己的纪律、密钥、数据去向、退出码。

## 开发

运行全部测试：

```bash
python3 -m unittest discover -s tests -p "test_*.py"
```

测试只用假数据（`tests/fixture.py`）。`tests/agent-cases.md` 是行为测试题，检查只拿到纪律和入口的 agent 会不会按规矩用画像。

改这个仓库的办法见 [AGENTS.md](AGENTS.md)：发现问题 → 加一道题 → 改规矩或代码 → 重测。

## 参与贡献

欢迎提问题和改动。动手之前：

- 先读 [AGENTS.md](AGENTS.md)，里面是改这个仓库要守的几条。
- 新功能带测试；改了 agent 该怎么用 `rem`，同时改 `remembrance/rules.md`、`remembrance/templates/`，并在 `tests/agent-cases.md` 里加题。
- 例子和测试数据只用 `tests/fixture.py` 里编的那一套，不要放任何人的真实数据。
- 提交前跑一遍全部测试。

## 许可证

[MIT](LICENSE)
