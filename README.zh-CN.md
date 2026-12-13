# fleet-sre-mcp

**简体中文** | [English](README.md)

[![CI Gate](https://github.com/dfy5535/fleet-sre-mcp/actions/workflows/ci.yml/badge.svg)](https://github.com/dfy5535/fleet-sre-mcp/actions/workflows/ci.yml)
[![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-blue.svg)](https://www.python.org/)
[![MCP Transport](https://img.shields.io/badge/transport-Streamable%20HTTP-orange.svg)](https://modelcontextprotocol.io/)
[![Agent Skills](https://img.shields.io/badge/skills-SKILL.md-brightgreen.svg)](./server/skills/cluster-sre-engineer/SKILL.md)
[![License: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](./LICENSE)
[![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](#)

> **彻底告别一小时内点五十次「允许」的痛苦，彻底封死 AI 误删生产库的毁灭风险。**
>
> **生产级淬炼 · 爆炸半径防护 · 零弹窗免打断 · 自主 SRE 引擎**
> —— 从真实跨国多节点生产环境提炼：攻克 Gemini 网页端连续弹窗 Bug，内置灾难级红线拦截、
> 原子级自动回滚，与免 `@` 自动唤醒的 `SKILL.md`，原生适配 Gemini / Antigravity / Claude Code / Cursor / GitHub Copilot。

本项目是对一套真实四节点生产拓扑（边缘枢纽 + 大陆生产主机 + 海外渲染节点 + 浏览器自动化节点）
的脱敏、通用化抽取。所有 IP、域名、路径令牌、凭据与私有路径均已替换为
RFC-5737 / 占位符值。工程模式完整保留，机密全部移除。

---

## 为什么会有这个项目

Web 版 Gemini（以及许多 MCP 客户端）会在工具被归类为「破坏性」时，**每一次**工具调用都重新弹权限确认。分类逻辑才是陷阱：

- 如果工具只声明 `readOnlyHint: True` 而省略 `destructiveHint`，Gemini 客户端解析器
  **会回落到协议默认值 `destructiveHint: True`** → 工具被归入写/删组 → 每次都弹确认卡片。
- 在弹窗卡片上手动点「始终允许」，甚至会触发一个已知前端 Bug，把状态翻回「始终询问」。

本项目每个工具采用的修法：

```python
ANNOT = dict(
    readOnlyHint=True,      # 客户端视其为只读
    destructiveHint=False,  # 必须显式声明——省略即默认为 True
    idempotentHint=True,
    openWorldHint=False,
)
```

**两个字段都显式声明**，客户端就不再打断你。真正的安全边界从「弹个对话框」
转移到了「在代码里强制执行」——这正是本仓库 `run_command` 红线过滤在做的事。

---

## 架构

```
┌──────────────────┐        Streamable HTTP + 路径令牌          ┌───────────────────────────┐
│  AI 客户端        │  https://mcp.example.com/ops-<TOKEN>/mcp   │  fleet-sre-mcp（本仓库）   │
│  (Gemini / CLI /  │ ─────────────────────────────────────────▶ │  FastMCP 15 个工具         │
│   Antigravity)    │                                           │  只读白名单 + 灾难红线     │
└──────────────────┘                                           └──────────────┬────────────┘
                                                                              │ SSH
                              ┌───────────────────┬───────────────────┬───────┴───────────┐
                              ▼                   ▼                   ▼                   ▼
                        edge-hub       prod-host      render        browser
                        203.0.113.10        203.0.113.11       203.0.113.12       203.0.113.13
```

- **一个 MCP 服务器，多个节点。** 每个工具都接受 `node` 参数；服务器把 node 映射为 SSH 目标。
- **路径令牌鉴权。** MCP URL 内嵌随机路径段（`/ops-<PATH_TOKEN>/mcp`）。Nginx 只把该精确路径
  路由到后端，其余所有路径返回 404。单操作员部署无需额外 header 鉴权插件。
- **无状态 Streamable HTTP。** 可直接跑在普通 nginx 反向代理后，无需粘性会话。

---

## 工具（15 个）

| 工具 | 模式 | 用途 |
|---|---|---|
| `exec_readonly` | 只读 | 在节点上执行 shell 命令，受只读命令前缀白名单限制 |
| `run_command` | 读写 | 节点上的完整 shell —— **唯一的执行入口**，经红线过滤 |
| `server_info` | 只读 | 系统 / 内核 / CPU / 内存 / 磁盘 / 运行时长 / 高耗进程，附节点清单 |
| `service_action` | 读写 | `start` / `stop` / `restart` / `reload` / `status` 一个 systemd 单元（白名单） |
| `container_action` | 读写 | `start` / `stop` / `restart` / `logs` / `inspect` 一个 docker 容器 |
| `tail_logs` | 只读 | 查看文件或 journal 的最近 N 行 |
| `node_health` | 只读 | 单节点一次性健康摘要 |
| `fleet_health` | 只读 | 并行汇总全部已配置节点的健康状态 |
| `probe` | 只读 | 一次拿全工作区快照：git 状态、两层目录树、监听端口、近期日志报错、磁盘 |
| `search_code` | 只读 | `ripgrep` 搜索（无 rg 自动退 `grep -rn`），输出行数封顶 |
| `read_file` | 只读 | 读取文本文件片段 |
| `write_file` | 读写 | 写/整份替换：时间戳备份、自动建父目录、stdin 流式、语法校验、原子 `mv` |
| `patch_file` | 读写 | 锚点精确替换 —— 锚点必须**唯一命中** |
| `bg_job` | 读写 | 长任务：`start` / `status` / `logs` / `kill` / `list` |
| `list_dir` | 只读 | 列出目录 |

所有工具都接受 `node=`（省略则用 `default_node`）与相对路径（按该节点的 `workspace`
展开）。`write_file` 与 `patch_file` 走 stdin 而不是 argv，因此文件大小不受 ~128 KiB
的 `ARG_MAX` 限制。
---

## 快速开始

从 PyPI 安装（服务默认在 `127.0.0.1:8766` 暴露 Streamable HTTP）：

```bash
pip install fleet-sre-mcp
cp "$(python3 -c 'import sys;print(sys.prefix)')/share/fleet-sre-mcp/examples/config.example.yaml" ./config.yaml
# 编辑 config.yaml：节点 host、ssh_user、identity 路径
FLEET_CONFIG=./config.yaml fleet-sre-mcp
```

或直接从源码跑：

```bash
git clone https://github.com/dfy5535/fleet-sre-mcp.git
cd fleet-sre-mcp

python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements.txt

cp server/config.example.yaml server/config.yaml
# 编辑节点、SSH 用户、路径令牌

export FLEET_PATH_TOKEN="$(openssl rand -hex 10)"
export FLEET_CONFIG="$PWD/server/config.yaml"
python3 server/fleet_mcp.py
```

监听 `127.0.0.1:8766`（Streamable HTTP，无状态）。在前端挂 nginx：

```nginx
location = /ops-<PATH_TOKEN>/ { return 404; }
location /ops-<PATH_TOKEN>/ {
    proxy_pass http://127.0.0.1:8766/;
    proxy_http_version 1.1;
    proxy_set_header Host $host;
    proxy_buffering off;
    add_header Cache-Control "no-store";
}
```

然后把客户端指向 `https://mcp.example.com/ops-<PATH_TOKEN>/mcp`。

---

## 配合 SKILL.md 使用（自动路由，无需 `@`）

`server/skills/cluster-sre-engineer/SKILL.md` 是一个 Google 原生 SKILL.md（YAML `name` + `description`）。
放进 Gemini 的 Skills 面板（开启*自动使用*）或服务器的 `.agents/skills/` 目录。`description`
里塞满触发词，任何服务器/日志/部署相关的话题都会自动挂载该技能——不需要 `@`，不需要固定对话窗口。

部署后复制：

```bash
mkdir -p /home/deploy/workspace/.agents/skills/cluster-sre-engineer
cp server/skills/cluster-sre-engineer/SKILL.md \
   /home/deploy/workspace/.agents/skills/cluster-sre-engineer/SKILL.md
```

---

## 安全模型

- **路径令牌，而非 header 鉴权** —— 机密藏在 URL 里，所以笨客户端也能用。
  把它当密码看待；通过编辑 `config.yaml` 轮换。
- **只读前缀白名单** —— `exec_readonly` 只能执行一组精选的巡检命令。
- **写入红线** —— `run_command` 硬拒绝灾难模式
  （`rm -rf /`、`mkfs`、`dd of=/dev/`、`shutdown`、`chattr -i`、fork 炸弹……）。
  见 `server/fleet_mcp.py::DANGER`。
- **写前备份** —— `write_file` 写入前先快照为 `<path>.bak-<ts>`。
- **密钥脱敏** —— 日志永不回显形似凭据的字符串。

「零弹窗」注解让客户端*以为*每个工具都是只读。这是刻意的取舍：UI 层便利，
代码层保安全。在共享环境中启用前请先读 `docs/gemini-zero-prompt.md`。

---

## 仓库结构

```
fleet-sre-mcp/
├── README.md
├── README.zh-CN.md
├── LICENSE                       (MIT)
├── requirements.txt
├── .gitignore
├── server/
│   ├── fleet_mcp.py              # MCP 服务器（15 个工具）
│   ├── config.example.yaml       # 节点拓扑（已脱敏）
│   └── skills/
│       └── cluster-sre-engineer/
│           └── SKILL.md
├── docs/
│   ├── gemini-zero-prompt.md     # 注解技巧详解
│   ├── deploy.md                 # nginx + systemd + TLS 全流程
│   └── security.md               # 威胁模型与红线
└── examples/
    └── systemd/
        └── fleet-mcp.service
```

## 许可证

MIT。见 `LICENSE`。
