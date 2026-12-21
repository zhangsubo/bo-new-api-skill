# 管理 / Root 端点参考

> **来源**：上游 `QuantumNous/new-api` 源码，commit `04dfcbb7128982d78b63a2ecb15f6d20c7305f44`
> （镜像标签 `v1.0.0-rc.52`）。提取自 `router/api-router.go`、`router/channel-router.go`、
> `middleware/auth.go`、`middleware/access_token_routes.go`。
>
> **本仓库不做任何接口臆造**：下面每条端点都来自上述源码。
> 此表用于核对上游行为，CLI 仅支持 SKILL.md 中列出的专用命令。

## 鉴权层级

| 中间件 | 最低 role | 含义 |
|---|---|---|
| `UserAuth()` | 1 (common) | 普通用户 |
| `AdminAuth()` | 10 (admin) | 管理员 |
| `RootAuth()` | 100 (root) | Root（实例所有者） |
| `Casbin` 权限 | 随 role | 在 AdminAuth 之上再按 `resource:action` 判权 |

role 常量来自 `common/constants.go`：`RoleCommonUser = 1`、`RoleAdminUser = 10`、`RoleRootUser = 100`。

---

## 一、用户管理（AdminAuth）— `/api/user/`

| 方法 | 路径 | 动作 | scope |
|---|---|---|---|
| GET | `/api/user/` | 用户列表（分页） | `user:read` |
| GET | `/api/user/search` | 按关键字/分组/role/status 搜用户 | `user:read` |
| GET | `/api/user/:id` | 单个用户详情 | `user:read` |
| GET | `/api/user/topup` | 充值记录 | `billing:read` |
| GET | `/api/user/2fa/stats` | 全站 2FA 统计 | `user:read` |
| GET | `/api/user/:id/oauth/bindings` | 用户的 OAuth 绑定 | `user:read` |
| POST | `/api/user/` | 创建用户 | `user:write` |
| POST | `/api/user/manage` | 管理用户（改密码/分组等） | `user:write` |
| PUT | `/api/user/` | 更新用户 | `user:write` |
| DELETE | `/api/user/:id` | 删除用户 | `user:write` |
| DELETE | `/api/user/:id/reset_passkey` | 重置用户 passkey | `user:write` |
| DELETE | `/api/user/:id/2fa` | 禁用用户 2FA | `user:write` |
| DELETE | `/api/user/:id/bindings/:binding_type` | 解绑用户 | `user:write` |
| DELETE | `/api/user/:id/oauth/bindings/:provider_id` | 解绑 OAuth | `user:write` |
| POST | `/api/user/topup/complete` | 人工完成充值 | `billing:write` |

**用户列表查询参数**：`p`（页码）、`page_size`、`sort_by`（如 `id`/`username`/`quota`）、
`sort_order`（`asc`/`desc`，非法值回落 `desc`）。搜索接口额外支持 `keyword`、`group`、
`role`、`status`。

---

## 二、渠道管理（AdminAuth + Casbin）— `/api/channel/`

渠道路由不走简单 role 判断，而是逐条声明 Casbin 权限（`service/authz/resources_channel.go`）：

| 权限 | scope | 动作集合 |
|---|---|---|
| `ChannelRead` | `channel:read` | 读列表/详情/模型/默认 base_url/ops/优先级顺序/tag 模型 |
| `ChannelOperate` | `channel:operate` | 测试渠道、刷新余额、启停渠道、批量状态、修复能力、刷新 codex 用量 |
| `ChannelWrite` | `channel:write` | 更新渠道、批量打 tag、优先级重排、上游模型更新应用 |
| `ChannelSensitiveWrite` | `channel:sensitive_write` | 新建/删除渠道、复制渠道、删禁用渠道、fetch_models、codex 凭据刷新、ollama 操作 |
| `ChannelSecretView` | `channel:secret_view` | **查看渠道 key 明文**（Root + 二次验证） |

### 查询端点

| 方法 | 路径 | scope |
|---|---|---|
| GET | `/api/channel/` | `channel:read` |
| GET | `/api/channel/search` | `channel:read` |
| GET | `/api/channel/:id` | `channel:read` |
| GET | `/api/channel/models` | `channel:read` |
| GET | `/api/channel/models_enabled` | `channel:read` |
| GET | `/api/channel/default_base_urls` | `channel:read` |
| GET | `/api/channel/ops` | `channel:read` |
| GET | `/api/channel/priority/order` | `channel:read` |
| GET | `/api/channel/tag/models` | `channel:read` |
| GET | `/api/channel/:id/vllm/status` | `channel:read` |
| GET | `/api/channel/:id/sglang/status` | `channel:read` |
| GET | `/api/channel/:id/plugin_credentials` | `channel:read` |
| GET | `/api/channel/:id/codex/usage` | `channel:read` |
| GET | `/api/channel/:id/codex/usage/reset-credits` | `channel:read` |
| GET | `/api/channel/update_balance/task/:task_id` | `channel:operate` |

### 操作类 GET，需人工确认

这些路径可能发起上游调用、创建系统任务或写回余额和渠道状态。CLI 不开放此类调用。
依据为 `controller/channel-test.go` 和 `controller/channel-billing.go`。

| 方法 | 路径 | scope |
|---|---|---|
| GET | `/api/channel/test` | `channel:operate` |
| GET | `/api/channel/test/:id` | `channel:operate` |
| GET | `/api/channel/update_balance` | `channel:operate` |
| GET | `/api/channel/update_balance/:id` | `channel:operate` |
| GET | `/api/channel/fetch_models/:id` | `channel:operate` |

### 其他变更与敏感端点，需人工确认

| 方法 | 路径 | scope |
|---|---|---|
| POST | `/api/channel/` | `channel:sensitive_write` |
| PUT | `/api/channel/` | `channel:write` |
| DELETE | `/api/channel/:id` | `channel:sensitive_write` |
| DELETE | `/api/channel/disabled` | `channel:sensitive_write` |
| POST | `/api/channel/batch` | `channel:sensitive_write` |
| POST | `/api/channel/copy/:id` | `channel:sensitive_write` |
| POST | `/api/channel/status/batch` | `channel:operate` |
| POST | `/api/channel/:id/status` | `channel:operate` |
| POST | `/api/channel/fix` | `channel:operate` |
| POST | `/api/channel/fetch_models` | `channel:sensitive_write` |
| POST | `/api/channel/batch/tag` | `channel:write` |
| PUT | `/api/channel/tag` | `channel:write` |
| POST | `/api/channel/priority/reorder` | `channel:write` |
| POST | `/api/channel/tag/disabled` | `channel:operate` |
| POST | `/api/channel/tag/enabled` | `channel:operate` |
| POST | `/api/channel/:id/codex/refresh` | `channel:sensitive_write` |
| POST | `/api/channel/:id/codex/usage/reset` | `channel:operate` |
| POST | `/api/channel/:id/plugin_login` | `channel:sensitive_write` |
| POST | `/api/channel/:id/plugin_login/continue` | `channel:sensitive_write` |
| POST | `/api/channel/plugin_login/callback` | `channel:sensitive_write` |
| POST | `/api/channel/multi_key/manage` | `channel:operate` |
| POST | `/api/channel/ollama/pull` | `channel:sensitive_write` |
| POST | `/api/channel/ollama/pull/stream` | `channel:sensitive_write` |
| DELETE | `/api/channel/ollama/delete` | `channel:sensitive_write` |
| GET | `/api/channel/ollama/version/:id` | `channel:sensitive_write` |
| POST | `/api/channel/upstream_updates/apply` | `channel:write` |
| POST | `/api/channel/upstream_updates/apply_all` | `channel:write` |
| POST | `/api/channel/upstream_updates/detect` | `channel:operate` |
| POST | `/api/channel/upstream_updates/detect_all` | `channel:operate` |

### ⚠️ 渠道 key 明文

`POST /api/channel/:id/key` 用于查看渠道密钥。此路径要求下列条件。

1. `RootAuth()`（role = 100）——管理员身份直接 403；
2. `middleware.SecureVerificationRequired()` —— 必须带 `X-Security-Proof` 头，
   且该 proof 的 scope 必须是 `channel_key_read`、context 必须绑定同一个 channel id；
3. `CriticalRateLimit()`。

使用 PAT 时还需要 `channel:secret_view`。审计事件 `channel.key_view` 传入渠道 ID 和名称。
返回密钥与记录审计是两个步骤，插件凭据只返回摘要。CLI 不调用该路径。

---

## 三、API 令牌（UserAuth）— `/api/token/`

| 方法 | 路径 | scope |
|---|---|---|
| GET | `/api/token/` | `api_key:read` |
| GET | `/api/token/search` | `api_key:read` |
| GET | `/api/token/auto-groups` | `api_key:read` |
| GET | `/api/token/:id` | `api_key:read` |
| POST | `/api/token/` | `api_key:write` |
| PUT | `/api/token/` | `api_key:write` |
| DELETE | `/api/token/:id` | `api_key:write` |
| POST | `/api/token/batch` | `api_key:write` |
| POST | `/api/token/:id/key` | `api_key:reveal` |
| POST | `/api/token/batch/keys` | `api_key:reveal` |

**注意**：这组路由用的是 `UserAuth()`（role ≥ 1），不是 AdminAuth。
列表、搜索、详情都按**当前用户 ID** 查询，管理员也只能查本人令牌。详见 `controller/token.go`。
`api_key:reveal` 属于敏感操作，CLI 不支持。

---

## 四、日志与用量（管理端按 AdminAuth 检查，本人视角按 UserAuth 检查）

| 方法 | 路径 | scope |
|---|---|---|
| GET | `/api/log/` | `log:read` |
| GET | `/api/log/stat` | `log:read` |
| GET | `/api/log/search` | `log:read` |
| GET | `/api/log/export` | `log:read` |
| GET | `/api/log/channel_affinity_usage_cache` | `log:read` |
| GET | `/api/log/self` | `usage:read` |
| GET | `/api/log/self/stat` | `usage:read` |
| GET | `/api/log/self/search` | `usage:read` |
| GET | `/api/log/self/export` | `usage:read` |
| GET | `/api/data/` | `log:read` |
| GET | `/api/data/users` | `log:read` |
| GET | `/api/data/flow` | `log:read` |
| GET | `/api/data/perf-metrics/summary` | `log:read` |
| GET | `/api/data/self` | `usage:read` |
| GET | `/api/data/flow/self` | `usage:read` |
| GET | `/api/audit/self` | `usage:read` |
| GET | `/api/audit` | `audit:read`（Casbin `AuditRead`） |

`GET /api/log/stat` 仅统计消费记录。起止时间仅约束 quota，RPM 和 TPM 为最近 60 秒。
`/api/log/search` 与 `/api/log/self/search` 已废弃。两个 export 路由使用 NDJSON 流，CLI 不提供导出。

**日志查询参数**（`controller/log.go` → `logFilterFromQuery`）：

`type`（0=全部, 2=消费, 3=管理）、`username`、`channel`（channel id）、
`model_name`、`token_name`、`group`、`request_id`、`upstream_request_id`、
`start_timestamp`、`end_timestamp`（unix 秒）。

其中 `username` / `channel` 仅管理员视角生效（`admin=true` 分支）。

**视角差异**：`controller.GetAllLogs` 对 `role < RoleRootUser` 调用
`model.FormatAdminLogs(logs)` 做字段裁剪，Root 才走 `FormatRootLogs`。
裁剪针对 `other` 中的诊断信息。CLI 仅展示必要字段，隐藏 `content` 和 `other`。

---

## 五、系统配置（RootAuth）— `/api/option/`

| 方法 | 路径 | scope |
|---|---|---|
| GET | `/api/option/` | `option:read` |
| GET | `/api/option/request_policy` | `option:read` |
| GET | `/api/option/model_pricing` | `option:read` |
| GET | `/api/option/model_pricing/issues` | `option:read` |
| POST | `/api/option/model_pricing/convert` | `option:read` |
| POST | `/api/option/model_pricing/preview` | `option:read` |
| GET | `/api/option/channel_affinity_cache` | `option:read` |
| GET | `/api/option/waffo-pancake/catalog` | `option:read` |
| GET | `/api/option/waffo-pancake/subscription-product-options` | `option:read` |
| PATCH | `/api/option/request_policy` | `option:write` |
| PUT | `/api/option/` | `option:write` |
| PUT | `/api/option/passkey/domains` | `option:write` |
| PATCH | `/api/option/model_pricing` | `option:write` |
| DELETE | `/api/option/channel_affinity_cache` | `option:write` |
| POST | `/api/option/rest_model_ratio` | `option:write` |
| POST | `/api/option/waffo-pancake/pair` | `option:write` |
| POST | `/api/option/waffo-pancake/save` | `option:write` |
| POST | `/api/option/waffo-pancake/subscription-product` | `option:write` |
| POST | `/api/option/payment_compliance` | **仅 session**（不可用 PAT） |

另有 RootAuth 的：`/api/custom-oauth-provider/*`（`option:read`/`option:write`）、
`/api/ratio_sync/channels`（`option:read`）、`/api/ratio_sync/fetch`（`option:write`）。

---

## 六、其它资源域

| 资源 | 端点前缀 | scope |
|---|---|---|
| 兑换码 | `/api/redemption/` | `redemption:read` / `redemption:write` |
| 分组 | `/api/group/` | `group:read` |
| 预填分组 | `/api/prefill_group/` | `group:read` / `group:write` |
| 模型元数据 | `/api/models/` | `model:read` / `model:write` |
| 供应商元数据 | `/api/vendors/` | `model:read` / `model:write` |
| 订阅计划 | `/api/subscription/admin/*` | `billing:read` / `billing:write` |
| 运行状态 | `/api/performance/*`、`/api/system-task/*`、`/api/system-info/*` | `ops:read` / `ops:write` |
| 任务插件 | `/api/plugin/task/*` | `plugin:read` / `plugin:write` |
| 部署（io.net） | `/api/deployments/*` | `deployment:read` / `deployment:write` |
| 中间件任务 | `/api/mj/` | `log:read` |
| 异步任务 | `/api/task` | `log:read` |
| 权限目录 | `/api/authz/catalog` | `user:read` |
| 实例状态 | `/api/status` | **无需鉴权** |
| 实例连通性测试 | `/api/status/test` | `log:read` |

---

## 七、仅 session 可用的端点（PAT 无效）

以下端点在 `access_token_routes.go` 中标记为 `accessTokenSessionRule`，
需要浏览器登录会话，面板使用该会话的短期 JWT。刷新 Cookie 不用于普通面板 API，PAT 被拒。

```
GET|DELETE|POST  /api/user/sessions*          登录会话管理
GET|POST|PATCH|DELETE  /api/user/access_tokens*   PAT 自身的增删改查
POST  /api/option/payment_compliance
POST  /api/oauth/state
POST  /api/oauth/telegram/bind/start
GET   /api/oauth/:provider
```

**实际影响**：用 PAT 脚本**无法创建新的 PAT**。首次创建 PAT 必须人工在控制台做一次。
