# Session 认证接口

后端使用不透明随机 Session Token。浏览器保存 HttpOnly Cookie，数据库仅保存 Token 的 SHA-256 摘要；密码使用带随机盐的 scrypt 哈希。

## 公开接口

### `POST /api/auth/register`

```json
{
  "name": "张三",
  "email": "zhangsan@example.com",
  "password": "至少八位密码"
}
```

注册成功返回 HTTP 201 和用户基本信息，并设置：

- `zhixue_session`：HttpOnly Session Cookie。
- `zhixue_csrf`：前端可读取的 CSRF Cookie。

重复邮箱返回 HTTP 409、业务码 `1005`。

### `POST /api/auth/login`

```json
{
  "email": "zhangsan@example.com",
  "password": "用户密码"
}
```

登录成功会创建新的服务端 Session 并更新以上两个 Cookie。凭证错误返回 HTTP 401、业务码 `2001`。

### `GET /api/health`

健康检查不要求登录。

## 需要登录的认证接口

- `GET /api/auth/session`：返回当前登录用户。
- `POST /api/auth/logout`：删除当前服务端 Session 并清除 Cookie。

其余业务接口同样需要有效 Session。未登录返回业务码 `2002`，会话过期返回 `2003`。

## 前端接入约定

前端统一请求层 `src/shared/api/client.js` 已接入认证。所有请求携带 Cookie；对 `POST`、`PUT`、`PATCH`、`DELETE` 请求，会读取 `zhixue_csrf` Cookie，并通过请求头发送：

```http
X-CSRF-Token: <zhixue_csrf cookie value>
```

缺失或不匹配返回 HTTP 403、业务码 `2004`。注册和登录是公开接口，不要求 CSRF 请求头。

## 部署配置

```env
SESSION_COOKIE_NAME=zhixue_session
CSRF_COOKIE_NAME=zhixue_csrf
SESSION_TTL_SECONDS=604800
SESSION_COOKIE_SECURE=true
```

生产环境必须使用 HTTPS 并设置 `SESSION_COOKIE_SECURE=true`。PostgreSQL 已提供迁移 `migrations/002_session_auth.sql`；生产环境应在启动新版服务前执行迁移。
