# LLM 网关下游接入说明

本文说明业务应用、agent 或 SDK 如何调用 LLM 网关的数据面。网关只做同协议透传：OpenAI 入口转发到 OpenAI 协议端点，Anthropic 入口转发到 Anthropic 协议端点，不做跨协议翻译。

文中用 `GATEWAY_HOST` 表示网关地址。部署后替换成实际值，例如：

```text
https://llm-gateway.example.com        # 生产环境，TLS 由反向代理终止
http://localhost:8000                  # 本机开发
```

## 1. 入口协议与路径

入口协议只由请求路径决定，不使用请求头覆盖。

| 路径 | 方法 | 入口协议 | 说明 |
| --- | --- | --- | --- |
| `/v1/chat/completions` | POST | OpenAI | OpenAI Chat Completions |
| `/v1/messages` | POST | Anthropic | Anthropic Messages |
| `/v1/messages/count_tokens` | POST | Anthropic | Anthropic Token 计数 |
| `/v1/models` | GET | OpenAI | OpenAI Models API 兼容 |
| `/chat/completions` | POST | OpenAI | `/v1/chat/completions` 的兼容别名 |
| `/messages` | POST | Anthropic | `/v1/messages` 的兼容别名 |
| `/messages/count_tokens` | POST | Anthropic | `/v1/messages/count_tokens` 的兼容别名 |
| `/models` | GET | OpenAI | `/v1/models` 的兼容别名 |

兼容别名和 `/v1` 规范路径行为完全一致。新接入方应优先使用 `/v1` 规范路径；别名用于兼容 base URL 不带 `/v1` 的客户端。

## 2. 鉴权

数据面使用虚拟密钥，不使用后台登录的 JWT。密钥格式为 `lgw_sk_` 加随机串，只能在创建成功时查看一次。

支持两个请求头：

```http
Authorization: Bearer lgw_sk_...
```

```http
x-api-key: lgw_sk_...
```

两个头同时存在时，只要 `Authorization` 非空就只使用它；`Authorization` 无效会直接返回 401，不会回退到 `x-api-key`。

密钥会校验启用状态、过期时间、归属用户状态、入口协议范围和模型范围。任何一项不通过都立即生效，不依赖缓存。

## 3. 使用 OpenAI SDK

OpenAI SDK 的 `base_url` 应包含 `/v1`：

```python
from openai import OpenAI

client = OpenAI(
    base_url="https://llm-gateway.example.com/v1",
    api_key="lgw_sk_...",
)

resp = client.chat.completions.create(
    model="gpt-4o",                       # 网关的逻辑模型名
    messages=[{"role": "user", "content": "你好"}],
)
print(resp.choices[0].message.content)
```

如果客户端只会把 `/chat/completions` 拼到 base URL 后面，也可以使用兼容别名：

```python
client = OpenAI(
    base_url="https://llm-gateway.example.com",
    api_key="lgw_sk_...",
)
```

两种写法最终都请求到 Chat Completions。流式请求直接使用 `stream=True`；OpenAI 流式请求缺少 `stream_options.include_usage` 时，网关会自动补上 `true`，以便流末尾返回 usage。

## 4. 使用 Anthropic SDK

Anthropic SDK 会自己拼 `/v1/messages`，所以 `base_url` 不带 `/v1`：

```python
from anthropic import Anthropic

client = Anthropic(
    base_url="https://llm-gateway.example.com",
    api_key="lgw_sk_...",
)

resp = client.messages.create(
    model="claude-sonnet-4-5",            # 网关的逻辑模型名
    max_tokens=1024,
    messages=[{"role": "user", "content": "你好"}],
)
print(resp.content)
```

Anthropic 入口必须带 `anthropic-version` 请求头，例如 `2023-06-01`。缺失时返回 400。`max_tokens` 在 `/v1/messages` 上必填；`/v1/messages/count_tokens` 不要求。

## 5. 模型列表

`GET /v1/models` 按 OpenAI Models API 结构返回当前密钥可见、且至少有一个启用的 OpenAI 协议绑定的逻辑模型：

```bash
curl https://llm-gateway.example.com/v1/models \
  -H "Authorization: Bearer lgw_sk_..."
```

```json
{
  "object": "list",
  "data": [
    {
      "id": "gpt-4o",
      "object": "model",
      "created": 1735689600,
      "owned_by": "lime-gateway"
    }
  ]
}
```

返回的 `id` 是网关的逻辑模型名，不一定是上游模型 ID。该请求计入 RPM，但不写 LLM 请求日志，不产生 Token 和成本。Anthropic 结构的模型列表不在 P0 范围。

## 6. Token 计数

Anthropic 的 `count_tokens` 用来估算输入 Token，不生成回复：

```bash
curl https://llm-gateway.example.com/v1/messages/count_tokens \
  -H "x-api-key: lgw_sk_..." \
  -H "anthropic-version: 2023-06-01" \
  -H "Content-Type: application/json" \
  -d '{
    "model": "claude-sonnet-4-5",
    "messages": [{"role": "user", "content": "你好"}]
  }'
```

```json
{"input_tokens": 42}
```

该请求转发给同协议端点，无同协议端点时返回错误。网关按零 Token、零成本记录请求日志。

## 7. 流式响应

OpenAI 和 Anthropic 的流式请求都由请求体里的 `stream: true` 触发。网关按上游 SSE 事件顺序转发，不重排、不改写、不合并，收到数据后尽快 flush。

客户端断开后，网关会取消上游请求。已经开始返回响应字节的请求不会再重试。

## 8. 错误结构

OpenAI 入口：

```json
{
  "error": {
    "message": "模型 claude-sonnet-4-5 仅支持 Anthropic 协议，请使用 /v1/messages",
    "type": "invalid_request_error",
    "param": null,
    "code": "protocol_mismatch"
  }
}
```

Anthropic 入口：

```json
{
  "type": "error",
  "error": {
    "type": "invalid_request_error",
    "message": "模型 claude-sonnet-4-5 仅支持 Anthropic 协议，请使用 /v1/messages"
  }
}
```

常见状态码和错误码：

| HTTP | 错误码 | 含义 |
| --- | --- | --- |
| 400 | `invalid_request_error` | 请求体不符合入口协议 |
| 400 | `protocol_mismatch` | 模型没有当前入口协议的绑定 |
| 400 | `capability_not_supported` | 同协议端点缺少请求所需能力 |
| 401 | `invalid_api_key` | 密钥缺失、格式错误或不存在 |
| 403 | `key_disabled` / `key_expired` / `owner_disabled` | 密钥停用、过期或归属用户停用 |
| 403 | `protocol_not_allowed` / `model_not_allowed` | 密钥不允许当前协议或模型 |
| 404 | `model_not_found` | 逻辑模型不存在或停用 |
| 404 | `path_not_found` | 路径不支持 |
| 405 | `method_not_allowed` | 路径存在但方法不支持，响应带 `Allow` 头 |
| 429 | `rate_limit_exceeded` | 超过密钥 RPM，响应带 `Retry-After` |
| 503 | `upstream_unavailable` | 同协议候选端点全部不可用 |
| 504 | `upstream_timeout` | 上游超时且没有可用候选 |
| 500 | `internal_error` | 网关内部错误 |

上游返回的 4xx/5xx 状态码和错误体原样透传，只是额外补 `X-Request-ID`。网关自身产生的错误按入口协议渲染。所有响应都带 `X-Request-ID`，可以用它到管理后台的请求日志里查完整记录。

## 9. 限流与超时

P0 只做每个虚拟密钥的 RPM 限流，使用固定一分钟窗口。超过限额返回 429 `rate_limit_exceeded`，并带 `Retry-After` 头。

超时默认值：

| 配置 | 默认 |
| --- | --- |
| 连接超时 | 10 秒 |
| 首 Token 超时 | 30 秒 |
| 总超时 | 60 秒 |
| 重试次数 | 2 次 |

连接失败、连接超时、首 Token 超时、429、500、502、503、504 和 Anthropic 529 会触发重试或切换同协议候选端点。400、401、403、404、422 不会重试。429 优先立即切换候选端点。

## 10. P0 限制

- 不兼容 OpenAI Responses API 和 Gemini 原生协议。
- 不做跨协议翻译；OpenAI 入口不能调用只有 Anthropic 绑定的模型，反之亦然。
- 不记录请求体和响应体。
- 不提供日志导出。
- 不支持按用户、角色或密钥差异化路由。
- 支持的模型、端点和密钥由管理员在管理后台配置；调用方只需要改 `base_url` 和 API Key。

## 11. 常见排查

| 现象 | 排查 |
| --- | --- |
| 404 `path_not_found` | 检查路径和 base URL。OpenAI SDK 的 base URL 通常要带 `/v1`；Anthropic SDK 的 base URL 通常不带 `/v1` |
| 401 `invalid_api_key` | 检查虚拟密钥是否完整、是否被截断；`Authorization` 非空时不会回退 `x-api-key` |
| 403 `protocol_not_allowed` | 检查密钥的入口协议范围是否包含当前路径的协议 |
| 403 `model_not_allowed` | 检查密钥的模型范围是否匹配请求里的 `model` |
| 404 `model_not_found` | 请求的 `model` 必须是管理后台里的逻辑模型名，且模型处于启用状态 |
| 400 `protocol_mismatch` | 该模型没有当前入口协议的绑定，确认应该使用 `/v1/chat/completions` 还是 `/v1/messages` |
| 400 `capability_not_supported` | 请求使用了流式、工具调用、扩展思考等能力，但同协议端点没有声明对应能力标签 |
| 503 `upstream_unavailable` | 同协议候选端点全部不可用或处于被动健康冷却 |
| 429 `rate_limit_exceeded` | 按 `Retry-After` 等待，或由管理员调整密钥 RPM |
