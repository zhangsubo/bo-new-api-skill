# 鉴权模型

> 来源：上游 `QuantumNous/new-api` commit `04dfcbb7128982d78b63a2ecb15f6d20c7305f44`，
> 文件 `middleware/auth.go`、`service/auth_token.go`、`service/access_token_scope.go`、
> `model/user_access_token.go`、`common/session_cookie.go`、`docs/authentication.md`。

## 请求头

```
Authorization: Bearer <token>
```

`middleware.authorizationToken()` 解析规则：去掉首尾空白；若恰好两段且第一段
大小写不敏感地等于 `Bearer`，取第二段；否则必须只有一段（裸 token）。
**多段且不以 Bearer 开头 → 解析失败 → 视为未认证。**

### `New-Api-User` 头已废弃

上游明确说明："面板请求不再依赖 Gin session，也不再要求 `New-Api-User` 请求头。"
OpenAPI 里该 securityScheme 标注为"已废弃且不再参与鉴权"。

本 skill 仍会在设置了 `NEW_API_USER_ID` 时发送该头，**仅为兼容旧部署**。
公开的 `status` 始终省略身份头。

---

## 凭据类型

### 1. Dashboard JWT（短期）

`POST /api/user/login` 返回：

```json
{ "success": true, "data": {
    "access_token": "<JWT>",
    "token_type": "Bearer",
    "access_expires_at": 1730000000,
    "user": { },
    "session": { "sid": "...", "current": true, "login_method": "password" }
} }
```

- Access Token 是 **15 分钟**有效的 JWT，只存浏览器内存；
- Refresh Token 是随机不透明值，浏览器只通过 `HttpOnly` + `SameSite=Strict` Cookie
  持有，服务端只存 HMAC 摘要，每次刷新都轮换；
- 刷新走 `POST /api/user/auth/refresh`（Cookie 鉴权，Secure 模式追加 Origin 校验）。

**用途**：临时排查。CLI 不保存或刷新会话。过期后由用户在控制台获取可用凭据。

### 2. PAT（推荐给脚本用）

控制台「安全设置 → 访问令牌」创建。形态：

- 前缀 **`nap_`**（`model.AccessTokenPrefix`）；
- 存库时只存 `token_ref`（哈希）与 `token_hint`（末 4 位提示，列宽为 8），
  字段 `Scopes`（JSON 数组字符串）、`ExpiresAt`、`LastUsedAt`、`LastUsedIp`；
- 绑定到 `pat:<id>` 形式的 session id。

**PAT 是 scope 化的**：调用某端点时，token 必须携带该端点声明的 scope，否则 403。

### 3. 旧 32 位 access token（不支持）

`model.EnsureLegacyAccessTokenRetireAt` 首次初始化时持久化 30 天过渡期限，各节点共享同一截止时间。
过渡期结束后才会拒绝旧令牌并返回 401 `ACCESS_TOKEN_LEGACY_RETIRED`。
不要根据版本号判断某个部署的截止日期。脚本化访问请使用 PAT。

---

## 角色

`common/constants.go`：

```go
RoleCommonUser = 1
RoleAdminUser  = 10
RoleRootUser   = 100
```

鉴权中间件做的是 `user.Role < minRole → 403`：

| 中间件 | minRole |
|---|---|
| `UserAuth()` | 1 |
| `AdminAuth()` | 10 |
| `RootAuth()` | 100 |

另外 `user.Status != common.UserStatusEnabled` → 401 `AUTH_USER_DISABLED`（用户被封禁）。

---

## Scope

scope 命名规则是 `resource:action`（`service.AccessTokenScopeOf`）：

```go
func AccessTokenScopeOf(permission authz.Permission) string {
    return permission.Resource + ":" + permission.Action
}
```

资源域来自 `service/access_token_scope.go` 和 `service/authz/resources_*.go`，包括 `channel`、`user`、`api_key`、`log`、
`option`、`group`、`model`、`redemption`、`billing`、`usage`、`profile`、`wallet`、
`ops`、`plugin`、`deployment`、`account_security`、`audit`。

动作：`read`、`operate`、`write`、`sensitive_write`、`secret_view`、`reveal`。

### 常见 scope 与路由

| scope | 覆盖端点 |
|---|---|
| `user:read` / `user:write` | `/api/user/*`（管理视角） |
| `api_key:read` / `api_key:write` / `api_key:reveal` | `/api/token/*` |
| `audit:read` | `/api/audit`，由 Casbin `AuditRead` 动态声明 |
| `log:read` / `usage:read` | `/api/log/*`、`/api/data/*`、`/api/audit/self` |
| `option:read` / `option:write` | `/api/option/*` |
| `group:read` / `group:write` | `/api/group/`、`/api/prefill_group/` |
| `model:read` / `model:write` | `/api/models/*`、`/api/vendors/*` |
| `redemption:read` / `redemption:write` | `/api/redemption/*` |
| `billing:read` / `billing:write` | `/api/user/topup*`、`/api/subscription/admin/*` |
| `profile:read` / `profile:write` | `/api/user/self*`、`/api/user/setting` |
| `wallet:read` / `wallet:write` | 充值、推广、签到 |
| `ops:read` / `ops:write` | `/api/performance/*`、`/api/system-*` |
| `plugin:read` / `plugin:write` | `/api/plugin/task/*` |
| `account_security:read` / `account_security:write` | 2FA、passkey、OAuth 绑定 |
| `deployment:read` / `deployment:write` | `/api/deployments/*` |

**渠道路由的 scope 是动态算出来的**（`authz.ChannelRead` → `channel:read` 等），
见 `references/endpoints.md` 第二节。

### 区分角色目录、可授予权限和已授予权限

- CLI 的 `permissions` 读取 `GET /api/authz/catalog`，要求管理员身份，PAT 还需要 `user:read`。该接口返回资源定义与角色默认授权矩阵。
- 当前账号可授予的 PAT 权限由 `GET /api/user/access_tokens/catalog` 返回，按用户与角色过滤，需要登录会话。使用控制台的令牌创建页查看。
- 排查某个 PAT 的权限时，请用户在控制台确认这枚 PAT 的实际授权范围。不要将角色基线当作该令牌的授权清单。

依据为 `controller/authz.go`、`controller/access_token.go` 和 `service/access_token_scope.go`。

---

## 二次验证（Security Proof）

部分敏感操作需要 `X-Security-Proof` 头——一个绑定「用户 + 登录会话 + scope + context」
的短期证明。

触发点（`middleware/secure_verification.go` + 各 controller）：

- `POST /api/channel/:id/key` —— **强制**（`SecureVerificationRequired()` 中间件）；
  scope 必须是 `channel_key_read`，context 必须含被访问的 channel id；
- 其他敏感操作在各自 controller 里校验更窄的 proof scope。

失败时返回 `success:false` 并带 code：
`SECURITY_PROOF_REQUIRED` / `SECURITY_PROOF_INVALID` / `SECURITY_PROOF_EXPIRED` /
`SECURITY_PROOF_SCOPE_MISMATCH` / `SECURITY_CONTEXT_INVALID`。

Proof 与登录会话或特定 scoped PAT 的 `pat:<id>` 身份绑定，不能在不同身份间复用。
本 CLI 不提供二次验证或密钥查看功能。

---

## 错误码速查

| code | 含义 | 常见原因 |
|---|---|---|
| `AUTH_TOKEN_EXPIRED` | 未登录且没带 token | 没带 `Authorization`，或 JWT 过期 |
| `ACCESS_TOKEN_EXPIRED` | access token 过期 | PAT 到了 `expires_at` |
| `ACCESS_TOKEN_LEGACY_RETIRED` | 旧 access token 已退役 | 用了 32 位旧 token |
| `AUTH_USER_DISABLED` | 用户被封禁 | `user.Status != enabled` |
| `AUTH_INSUFFICIENT_PRIVILEGE` | 账号权限不足 | 先检查角色或资源权限 |
| `ACCESS_TOKEN_SCOPE_DENIED` | PAT 缺少所需 scope | 核对实际授权和端点所需的 scope |
| `AUTH_USER_INVALID` | 用户信息非法 | 账号数据异常 |
| `AUTH_SESSION_REQUIRED` | 需要浏览器会话 | 该端点是 session-only |

以上鉴权中间件错误通常为 HTTP 401 或 403。另有业务错误使用 HTTP 200 和 `success: false`。
CLI 对两者均返回退出码 1，stderr 只保留 HTTP 状态、通用摘要和格式合法的错误码。
