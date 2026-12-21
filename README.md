# bo-new-api-skill

面向 [new-api](https://github.com/QuantumNous/new-api)（自托管 LLM 网关）的 **Hermes Skill**：
让 agent 通过 new-api 的 dashboard/Admin API 做后台运维。

**这是一个 skill 仓库，不是一个后端应用。** 产出物是可分发/可安装的 skill 目录
（`skills/new-api-admin/`），外加本仓库自身的文档与脚本。

## 核心定位

- **只读优先**：所有默认能力都是查询类操作；写操作必须人工确认后单独发起。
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
│   ├── refresh_api_baseline.sh   # 重新拉取上游源码并刷新接口基线
│   ├── validate_skill.sh         # 校验 skill 结构与 frontmatter
│   └── mock_newapi_server.py     # 本地假 new-api，用于离线验证 CLI（不碰任何真实实例）
└── skills/
    └── new-api-admin/            # ← 可安装的 skill 本体
        ├── SKILL.md              # Hermes skill 正文（frontmatter + 指令）
        ├── scripts/
        │   └── newapi_admin.py   # 只读 CLI（标准库）
        └── references/
            ├── endpoints.md      # 管理/root 端点全表 + scope
            ├── authentication.md # 鉴权模型、角色、scope、错误码
            └── envelope.md       # 响应信封、分页、字段速查
```

## 安装

把 `skills/new-api-admin/` 整个目录放到 Hermes skills 目录下即可：

```bash
cp -r skills/new-api-admin ~/.hermes/skills/new-api-admin
# 或软链，方便本地迭代
ln -s "$PWD/skills/new-api-admin" ~/.hermes/skills/new-api-admin
```

然后在会话里 `/skill new-api-admin`，或 `hermes skills list` 确认已识别。

也可以直接从 GitHub 远程安装（Hermes tap 会扫描仓库的 `skills/` 目录）：

```bash
hermes skills tap add zhangsubo/bo-new-api-skill
```

## 使用

```bash
export NEW_API_BASE_URL="https://new-api.example.com"
export NEW_API_TOKEN="nap_<paste-your-PAT-here>"      # PAT，推荐

python3 skills/new-api-admin/scripts/newapi_admin.py status
python3 skills/new-api-admin/scripts/newapi_admin.py channels --page 1 --page-size 20
python3 skills/new-api-admin/scripts/newapi_admin.py users --keyword alice
python3 skills/new-api-admin/scripts/newapi_admin.py logs --type 2 --page-size 10
```

`--table` 切换为紧凑表格输出。完整命令见 `skills/new-api-admin/SKILL.md`。

## 维护

- 升级 new-api 后，先跑 `scripts/refresh_api_baseline.sh` 拉取新 commit，
  再按 `docs/03-接口基线与刷新流程.md` 核对 references 里的端点表是否需要更新。
- 改完 skill 后跑 `scripts/validate_skill.sh` 做结构自检。

### 离线验证 CLI（不碰任何真实实例）

`scripts/mock_newapi_server.py` 在回环地址上模拟 new-api 的信封、鉴权与 scope 行为：

```bash
python3 scripts/mock_newapi_server.py 18899 &
export NEW_API_BASE_URL="http://127.0.0.1:18899"
export NEW_API_TOKEN="nap_<any-token-the-mock-accepts>"
python3 skills/new-api-admin/scripts/newapi_admin.py channels
```

覆盖到的行为：成功信封、`success:false` 的业务失败、旧 token 退役、scope 不足、
缺环境变量、网络不可达、`--table` 输出、分页/筛选参数确实发到了服务端。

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
