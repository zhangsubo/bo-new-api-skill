# bo-new-api-skill

**new-api-admin** 是面向 [new-api](https://github.com/QuantumNous/new-api) 的只读 [Agent Skill](https://agentskills.io/specification)。
可在 Hermes、Codex、OpenCode 等 Agent 中查询后台状态、用户、渠道、消费日志和权限，也可直接运行 Python CLI。
各端共用 [同一个技能目录](skills/new-api-admin/)。

## 核心定位

- **只读查询**。仅提供专用命令，拒绝 HTTP 跳转。渠道测试、刷新余额等操作即使用 GET 也需人工确认后另行处理。
- **事实可溯源**：文档里的每条端点、字段、scope 都来自上游 new-api 源码的
  **具体 commit**，不臆造接口。
- **凭据零落盘**：token 只从环境变量读；`.env` 与凭据文件被 `.gitignore` 挡住，
  仓库内只有 `.env.example` 占位。
- **零第三方依赖**：skill 的 CLI 是纯 Python 标准库实现，`python3` 即可跑。

## 目录结构

```
bo-new-api-skill/
├── README.md                     # 本文件
├── LICENSE                       # MIT 许可证全文
├── .gitignore                    # 挡 .env / 凭据 / 构建产物
├── .env.example                  # 凭据占位模板（唯一被跟踪的环境文件）
├── docs/                         # 本仓库的设计说明
│   ├── 01-设计目标与边界.md
│   ├── 02-目录结构与安装方式.md
│   └── 03-接口基线与刷新流程.md
├── scripts/                      # 仓库级可复用脚本
│   ├── install_skill.py          # 按 Agent 创建本地软链接
│   ├── refresh_api_baseline.sh   # 重新拉取上游源码并刷新接口基线
│   ├── validate_skill.sh         # 结构、凭据、离线回归和 Guard 校验
│   ├── guard_scan.py             # 调用 Hermes 社区安装策略
│   └── mock_newapi_server.py     # 本地假 new-api，用于离线验证 CLI（不碰任何真实实例）
├── tests/                        # 离线回归及可选的 Agent 加载测试
└── skills/
    └── new-api-admin/            # ← 可安装的 skill 本体
        ├── SKILL.md              # 通用入口（frontmatter + 指令）
        ├── scripts/
        │   └── newapi_admin.py   # 只读 CLI（标准库）
        └── references/
            ├── endpoints.md      # 管理/root 端点参考 + scope
            ├── authentication.md # 鉴权模型、角色、scope、错误码
            └── envelope.md       # 响应信封、分页、字段速查
```

## 安装

需要 Python 3.9+、命令执行权限和到目标实例的网络访问权限。将仓库放在长期保留的位置，在仓库根目录选择安装范围，按需保留 Agent 名称。

```bash
# 用户级安装。先预览，再执行
python3 scripts/install_skill.py --user codex opencode antigravity claude-code hermes --dry-run
python3 scripts/install_skill.py --user codex opencode antigravity claude-code hermes

# 或者只为指定项目安装。把路径换成实际项目目录
python3 scripts/install_skill.py --project "/path/to/project" codex opencode antigravity claude-code
```

| Agent | 用户级目录 | 项目级目录 | 验证范围 |
|---|---|---|---|
| Codex | `~/.agents/skills/` | `.agents/skills/` | 已实测发现和启用 |
| [OpenCode](https://opencode.ai/docs/skills/) | `~/.agents/skills/` | `.agents/skills/` | 已实测发现 |
| [Antigravity CLI](https://antigravity.google/docs/skills/) | `~/.agents/skills/` | `.agents/skills/` | 依据官方文档，未实测加载 |
| [Claude Code](https://code.claude.com/docs/en/skills) | `~/.claude/skills/` | `.claude/skills/` | 依据官方文档，未实测加载 |
| [Hermes](https://github.com/NousResearch/hermes-agent/blob/7911d1967194b2fa9bfb659c8576000d875231b2/apps/docs/content/en/user-guide/features/skills.md) | `~/.hermes/skills/` 或 `$HERMES_HOME/skills/` | 安装脚本仅支持用户级 | 已实测加载和读取参考文件 |

脚本创建指向当前仓库的软链接。使用同一目录的 Agent 都能发现它，重复安装会复用链接，遇到其他同名文件或目录会停止。安装后打开新会话。
临时 worktree、手工复制、Hermes GitHub tap 和卸载说明见[安装指南](docs/02-目录结构与安装方式.md)。

## 使用

将 `NEW_API_BASE_URL` 注入 Agent 实际执行命令的环境，按需注入 `NEW_API_TOKEN`。可在新会话中说「用 new-api-admin 查看实例状态，再查第一页渠道」。凭据不要发到对话里。

也可以直接在仓库根目录运行以下命令。安装后从其他目录调用时，请使用已安装技能下 `scripts/newapi_admin.py` 的绝对路径。

```bash
export NEW_API_BASE_URL="https://new-api.example.com"
python3 skills/new-api-admin/scripts/newapi_admin.py status

# 其余命令需要提前通过环境变量 NEW_API_TOKEN 注入只读 PAT 或短期 JWT
python3 skills/new-api-admin/scripts/newapi_admin.py channels --page 1 --page-size 20
python3 skills/new-api-admin/scripts/newapi_admin.py users --keyword alice
python3 skills/new-api-admin/scripts/newapi_admin.py logs --type 2 --page-size 10
```

默认输出筛选过的 data，`--table` 切换为表格。退出码 0 表示成功，1 表示 HTTP 或业务失败，
2 表示配置或用法错误，3 表示传输或响应格式异常。范围与权限见 [SKILL.md](skills/new-api-admin/SKILL.md)。

### 兼容性变化

- 已移除通用 `get`。请使用 `channels`、`channel-search`、`users` 等专用命令。重定向会被拒绝，请直接配置实例最终根地址。
- 输出不再包含原始日志正文、请求头覆盖等敏感字段。`options` 只展示部分系统项和数值价格、倍率。
- `log-stats` 仅支持消费统计。按类型筛选管理日志请用 `logs --type 3`。ID 和分页参数必须为正整数，参数名需写全。

## 维护与离线验证

查询 CLI 仅需 Python 3.9+ 标准库。仓库自检另需 Git 和 PyYAML。可选用 `PYTHON` 指定带 PyYAML 的解释器。

```bash
python3 -B -m unittest discover -s tests -p 'test_cli.py'
./scripts/validate_skill.sh
# 分发前在已安装依赖的 Hermes 源码环境中执行，HERMES_LIB 指向源码根目录
./scripts/validate_skill.sh --strict
```

自检涵盖 YAML、引用文件、Git 已跟踪文件的凭据模式、回环 Mock、维护脚本的成功与失败路径。
检测到 Hermes 时调用真实社区安装策略，扫描器异常会失败。未找到默认安装时普通模式只报告部分验证，
严格模式会失败。Mock 使用合成数据，区分登录失败、角色不足、缺 scope 和 HTTP 200 业务失败；
不校验真实签名，也不替代实例联调。

真实加载器测试单独运行。按本机已安装的工具选择测试名，可一次指定多个。

```bash
python3 -B tests/agent_discovery.py Codex OpenCode
# HERMES_LIB 指向已安装运行依赖的 Hermes 源码目录
python3 -B tests/agent_discovery.py Hermes
```

这些测试使用临时用户目录和临时 Git 项目，检查实际加载路径，不发起模型对话或查询真实实例。OpenCode 测试会短暂启动仅监听本机的服务。已验证的版本与注意事项见[安装指南](docs/02-目录结构与安装方式.md)。

需要手工调试时，在一个终端运行 `python3 scripts/mock_newapi_server.py 18899`，
在另一个终端运行以下匿名示例。不要将真实凭据提供给 Mock。

```bash
NEW_API_BASE_URL=http://127.0.0.1:18899 python3 skills/new-api-admin/scripts/newapi_admin.py status
```

升级 new-api 时，按 [接口基线刷新流程](docs/03-接口基线与刷新流程.md) 下载、比较和核对源码。

## 发布状态

远程仓库已创建并推送：**https://github.com/zhangsubo/bo-new-api-skill**
（PUBLIC，MIT，宿主账号 `zhangsubo`）。默认分支 `main`。

## 边界（当前不做）

- 不注册 OAuth 应用
- 不对生产 new-api 实例做任何写操作
- 不在仓库内提交真实 token / 密钥 / 内网地址
- 不创建 release / tag / CI workflow / 分支保护

## 开源协议

[MIT](LICENSE) — 全文见仓库根目录的 [LICENSE](LICENSE) 文件。
