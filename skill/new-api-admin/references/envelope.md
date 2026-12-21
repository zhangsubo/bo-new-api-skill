# 响应信封与字段速查

> 来源：上游 `common/gin.go`（`ApiSuccess` / `ApiError` / `ApiErrorStatus`）、
> `common/page_info.go`（`PageInfo` / `GetPageQuery`）、`model/*.go`。

## 统一信封

所有 `/api/*` 管理端点返回：

```json
{ "success": true, "message": "", "data": { } }
```

失败：

```json
{ "success": false, "message": "Unauthorized, insufficient privileges" }
```

鉴权失败还可能带 `code`：

```json
{ "success": false, "message": "...", "code": "AUTH_INSUFFICIENT_PRIVILEGE" }
```

**判定成功必须看 `success` 字段。** 业务失败路径用 HTTP 200 返回。

## HTTP 状态码

| 状态 | 含义 |
|---|---|
| 200 | 多数情况（含业务失败） |
| 400 | 请求格式错（如 `SECURITY_CONTEXT_INVALID`） |
| 401 | 未认证 / token 过期 / 用户被禁 |
| 403 | 权限不足 |
| 429 | 触发限流（`CriticalRateLimit` / `GlobalAPIRateLimit`） |
| 500 | 服务端异常 |

## 分页

请求参数（`common.GetPageQuery`）：

| 参数 | 别名 | 说明 |
|---|---|---|
| `p` | `page`（当 `p` 缺失时） | 页码，从 1 开始；`< 1` 回落为 1 |
| `page_size` | `ps`，再回落 `size` | 每页条数；0 回落服务端默认 |

偏移量 = `(page - 1) * page_size`。

分页列表的 `data` 结构（`common.PageInfo`）：

```json
{
  "page": 1,
  "page_size": 100,
  "total": 42,
  "items": [ ]
}
```

`items` 长度可能小于 `page_size`（最后一页）。**翻页请用 `total` 判断是否还有下一页，
不要用 `len(items) == page_size` 判断。**

### 例外：渠道列表的 `data` 不是 PageInfo

`controller.GetAllChannels` 直接返回 `gin.H`：

```json
{
  "items": [ ],
  "total": 42,
  "page": 1,
  "page_size": 100,
  "type_counts": { "1": 20, "8": 22 }
}
```

多一个 `type_counts`（按渠道 type 统计）。字段名其余一致。

## 关键实体字段

### Channel（`model/channel.go`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 渠道 id |
| `type` | int | 渠道类型（不同上游供应商不同编号） |
| `key` | string | 上游 key —— **列表接口不返回**（查询时 `.Omit("key")`） |
| `name` | string | 渠道名 |
| `status` | int | 1 启用 / 2 手动禁用 / 3 自动禁用 |
| `base_url` | *string | 上游 base url |
| `models` | string | 逗号分隔的模型列表 |
| `group` | string | 分组（逗号分隔） |
| `used_quota` | int64 | 已用额度 |
| `balance` | float64 | 余额（USD） |
| `balance_updated_time` | int64 | 余额更新时间（unix） |
| `priority` | *int64 | 优先级（越大越优先） |
| `weight` | *uint | 权重 |
| `auto_ban` | *int | 是否自动禁用 |
| `tag` | *string | 渠道 tag |
| `models` 之外的 `model_mapping` / `status_code_mapping` / `param_override` / `header_override` | | 高级映射配置 |
| `remark` | *string | 备注（≤255） |

### User（`model/user.go`）

| 字段 | 类型 | 说明 |
|---|---|---|
| `id` | int | 用户 id |
| `username` | string | 登录名（≤20） |
| `display_name` | string | 显示名（≤20） |
| `role` | int | 1 / 10 / 100 |
| `status` | int | 1 启用 / 2 禁用 |
| `email` | string | 邮箱 |
| `quota` | int | 剩余额度 |
| `used_quota` | int | 已用额度 |
| `request_count` | int | 请求数 |
| `group` | string | 分组 |
| `aff_code` / `aff_count` / `aff_quota` | | 推广相关 |
| `password` | string | 密码（写入用；列表接口通常不返回） |
| `access_token` | *string | 旧 token，JSON 里 `json:"-"` **永不返回** |

### Log（`model/log.go`）

| 字段 | 说明 |
|---|---|
| `id` | 日志 id |
| `type` | 0 unknown / 2 consume / 3 manage |
| `created_at` | unix 秒 |
| `username` | 用户名 |
| `token_name` | 令牌名 |
| `model_name` | 模型名 |
| `channel` | 渠道 id |
| `group` | 分组 |
| `prompt_tokens` / `completion_tokens` | token 数 |
| `quota` | 扣费额度 |
| `content` | 请求/响应内容 —— **管理员视角会被裁剪** |
| `request_id` | 请求 id（排障用） |
| `upstream_request_id` | 上游请求 id |

**管理员视角裁剪**：`controller.GetAllLogs` 在 `role < RoleRootUser` 时调用
`model.FormatAdminLogs(logs)`，Root 走 `FormatRootLogs`。字段完整度不同，
拿不到某些字段时先确认自己的 role。

## Log type 常量

```
0 = LogTypeUnknown（全部）
2 = LogTypeConsume（消费日志）
3 = LogTypeManage（管理日志）
```

## /api/status 响应

`GET /api/status` **无需鉴权**，适合做连通性探测。`data` 里常用字段：

`version`、`start_time`、`system_name`、`server_address`、`email_verification`、
`github_oauth`、`discord_oauth`、`linuxdo_oauth`、`telegram_oauth`、
`turnstile_check`、`theme`、`logo`、`footer_html` 等功能开关。

⚠️ 该端点会暴露实例版本与部分配置。**不要把它挂到公网可访问的地方，
也不要把完整输出贴进公开 issue。**
