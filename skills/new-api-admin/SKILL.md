---
name: new-api-admin
description: "Use when administering a new-api (QuantumNous/new-api) instance through its dashboard/Admin API — listing users, channels, tokens, logs, options, and groups, or diagnosing admin auth failures. Covers PAT/scoped-token auth, the {success,message,data} envelope, pagination, and read-only-by-default safe calls."
version: 0.1.0
author: bo
license: MIT
metadata:
  hermes:
    tags: [new-api, admin, api, gateway, llm, dashboard]
    related_skills: []
---

# new-api Admin 管理

## Overview

`new-api`（[QuantumNous/new-api](https://github.com/QuantumNous/new-api)）是一个开源 LLM 网关：它把上游渠道（channel）统一成 OpenAI / Claude / Gemini 兼容接口，并提供用户、令牌、额度、日志、定价等管理面。

本 skill 封装它的 **dashboard/Admin API**，让 agent 能安全地做"查状态、列用户、看渠道、翻日志"这类只读运维动作。

**核心原则：只读优先。** 任何写操作（创建用户、改渠道配置、删令牌）都必须由人显式确认后单独执行，且默认走"先预览、再提交"两步。

## When to Use

- 用户要求"看看 new-api 上有哪些用户 / 渠道 / 令牌 / 日志"
- 需要排查"为什么请求没进来 / 额度没扣 / 渠道报错"
- 需要查看当前实例版本、定价配置、模型倍率
- 需要做 new-api 后台管理 API 的健康检查

**不要用于：**
- 转发推理请求（那是 `/v1/chat/completions` 等 relay 端点，不是管理 API）
- 代替用户在生产上执行写操作（必须人工确认）
- 处理旧的 32 位 user access token（上游已退役，见 `references/authentication.md`）

## 快速开始

所有脚本只从**环境变量**读凭据，不接受命令行传 token：

```bash
export NEW_API_BASE_URL="https://new-api.example.com"
export NEW_API_TOKEN="nap_<paste-your-PAT-here>"

python3 scripts/newapi_admin.py status
python3 scripts/newapi_admin.py channels --page 1 --page-size 20
python3 scripts/newapi_admin.py users --keyword alice
python3 scripts/newapi_admin.py logs --type 2 --page-size 10
```

## 前置：拿到能用的凭据

管理面鉴权是 `Authorization: Bearer <token>`。两种可用形态：

| 形态 | 来源 | 适用 |
|------|------|------|
| **PAT**（推荐） | 控制台「安全设置 → 访问令牌」创建，前缀 `nap_` | 脚本化、长期；**可限定 scope** |
| **Dashboard JWT** | `POST /api/user/login` 返回的 `access_token`，15 分钟过期 | 临时排查；过期即 401 |

角色决定能做什么：`role=1` 普通用户、`role=10` 管理员、`role=100` Root。
Root 专属的写接口（如 `POST /api/channel/:id/key`）用管理员身份会直接 403。

细节见 `references/authentication.md`。

## 响应信封

**所有** `/api/*` 管理端点都返回同一层信封（HTTP 状态码常常仍是 200）：

```json
{ "success": true, "message": "", "data": { } }
```

失败时：

```json
{ "success": false, "message": "Unauthorized, insufficient privileges", "code": "AUTH_INSUFFICIENT_PRIVILEGE" }
```

**所以永远先看 `success` 字段，不要只看 HTTP 状态码。** 脚本已封装这一点。

分页列表的 `data` 结构：

```json
{ "page": 1, "page_size": 100, "total": 42, "items": [ ] }
```

分页参数用 `p`（页码，从 1 开始）和 `page_size`（每页条数）。渠道列表用的是另一套字段名，但分页参数一致。

## 常用只读命令

| 命令 | 端点 | 说明 |
|------|------|------|
| `status` | `GET /api/status` | 版本、启动时间、功能开关；**无需鉴权**，适合做连通性探测 |
| `channels` | `GET /api/channel/` | 渠道列表（不含 key 明文） |
| `channels --id N` | `GET /api/channel/:id` | 单个渠道详情 |
| `channels --tag-mode` | `GET /api/channel/` | 按 tag 分组统计 |
| `users` | `GET /api/user/` | 用户列表 |
| `users --keyword K` | `GET /api/user/search` | 按关键字搜用户 |
| `users --id N` | `GET /api/user/:id` | 单个用户详情 |
| `tokens` | `GET /api/token/` | 令牌列表（**不含** key 明文） |
| `logs` | `GET /api/log/` | 调用日志；`--type 2`=消费日志、`--type 3`=管理日志 |
| `log-stats` | `GET /api/log/stat` | 日志聚合统计 |
| `options` | `GET /api/option/` | 系统配置项（Root 权限） |
| `groups` | `GET /api/group/` | 分组列表 |
| `models` | `GET /api/models/` | 模型元数据 |
| `vendors` | `GET /api/vendors/` | 供应商元数据 |
| `audit` | `GET /api/audit/self` | 自己的审计日志 |
| `permissions` | `GET /api/authz/catalog` | 当前账号可授予的 scope 目录 |

## 写操作（默认不执行）

本 skill **不提供**写操作子命令。确需变更时：

1. 先用只读命令确认当前状态；
2. 把打算发的请求（方法、路径、body）写给用户确认；
3. 由用户自己执行，或由用户显式要求后再用 `curl` 发。

`POST /api/channel/:id/key`（查看渠道 key）即使对 Root 也需要额外的二次验证证明
（`X-Security-Proof` 头），并且会把明文 key 写进审计日志 —— 默认不要碰。

## 常见陷阱

1. **只查 `success` 字段。** 鉴权失败往往也返回 HTTP 200 + `success:false`。
   脚本已处理；手写 curl 时务必检查。
2. **`New-Api-User` 头已废弃。** 新版 new-api 不再要求该头，也不再用 Gin session；
   仅靠 `Authorization: Bearer` 即可。脚本仍会发这个头（若设置了 `NEW_API_USER_ID`），
   只是为了兼容旧部署。
3. **旧 32 位 access token 已退役。** 传上去会得到
   `ACCESS_TOKEN_LEGACY_RETIRED`。改用 `nap_` 前缀的 PAT。
4. **PAT 需要 scope。** 用 PAT 调 `/api/channel/` 之外的接口时，缺 scope 会 403
   (`AUTH_INSUFFICIENT_PRIVILEGE`)。建 PAT 时按需勾选；
   `permissions` 命令可以列出当前角色可授予的 scope。
5. **渠道列表不返回 key 明文。** 想要 key 只能用 `POST /api/channel/:id/key`，
   那需要 Root + 二次验证。
6. **分页参数是 `p` / `page_size`**，不是 `page` / `limit`。
7. **管理员和 Root 看到的数据不同。** 例如日志详情：管理员视角会做字段裁剪
   （`FormatAdminLogs`），Root 视角才会给完整字段。
8. **别把 `.env` 提交上去。** 本仓库 `.gitignore` 已挡 `.env` / `.env.*`，
   只有 `.env.example` 被跟踪。

## 验证清单

执行任何只读调用后确认：

- [ ] 输出里 `success` 为 `true`
- [ ] HTTP 状态码与 `success` 一致（401/403 说明是鉴权问题，不是业务问题）
- [ ] 分页结果的 `total` 与 `items` 长度自洽（`items` 可能少于 `page_size`）
- [ ] 输出里**没有**明文 key / token / 密码
- [ ] 没有对生产实例做写操作

## 参考

- `references/endpoints.md` —— 管理/root 端点全表（按资源域分组，含所需 scope）
- `references/authentication.md` —— 鉴权模型、角色、scope、常见错误码
- `references/envelope.md` —— 响应信封、分页、字段速查
- `scripts/newapi_admin.py` —— CLI 实现（纯标准库，无第三方依赖）
