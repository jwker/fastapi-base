/** 后端统一响应结构：{ code, message, data }，code=0 成功 */
export interface ApiResponse<T = unknown> {
  code: number
  message: string
  data: T
}

export interface TokenPair {
  access_token: string
  refresh_token: string
  token_type: string
}

export interface UserInfo {
  id: number
  username: string
  nickname: string
  email: string
  phone: string
  avatar: string
  is_superuser: boolean
  permissions: string[]
  roles: string[]
}

export interface LoginResult {
  tokens: TokenPair
  user: UserInfo
}

export interface MenuItem {
  id: number
  parent_id: number | null
  name: string
  path: string
  component: string
  icon: string
  sort_order: number
  is_visible: boolean
  permission_code: string | null
  children: MenuItem[]
}

export interface PageResult<T> {
  total: number
  items: T[]
}

export interface UserRecord {
  id: number
  username: string
  nickname: string
  email: string
  phone: string
  status: number
  avatar: string
  is_superuser: boolean
  last_login_at: string | null
  created_at: string
  role_ids: number[]
}

export interface RoleRecord {
  id: number
  name: string
  code: string
  description: string
  status: number
  created_at: string
  permission_ids: number[]
  menu_ids: number[]
}

export interface PermissionRecord {
  id: number
  name: string
  code: string
  resource: string
  action: string
  description: string
  created_at: string
}

export interface AuditLogRecord {
  id: number
  user_id: number | null
  username: string
  module: string
  action: string
  method: string
  path: string
  request_body: string
  response_status: number
  ip: string
  user_agent: string
  created_at: string
}

export interface FileRecord {
  id: number
  url: string
  name: string
  size: number
  mime_type: string
  /** 来源（程序自动打标）：avatar=头像 / manual=文件管理页手动传 */
  source: string
  remark: string
  created_by: number | null
  created_by_name: string
  created_at: string
}

// ---------- 数据字典 ----------
export interface DictTypeRecord {
  id: number
  name: string
  type: string
  remark: string
  created_at: string
  item_count: number
}

export interface DictItemRecord {
  id: number
  type_id: number
  label: string
  value: string
  sort: number
  is_default: boolean
  status: number
  remark: string
  created_at: string
}

// ---------- 系统参数 ----------
export interface ConfigRecord {
  id: number
  key: string
  value: string
  value_type: string
  remark: string
  created_at: string
  updated_at: string
}

/** 业务取用字典项（GET /dicts/type/{type}） */export interface DictOption {
  label: string
  value: string
}

// ---------- 通知公告 ----------
export interface AnnouncementRecord {
  id: number
  title: string
  content: string
  type: string
  status: number
  is_top: boolean
  expire_time: string | null
  publish_time: string | null
  created_by: number | null
  created_by_name: string
  created_at: string
  updated_at: string
}

/** 用户端公告列表项（不含正文） */
export interface AnnouncementSimple {
  id: number
  title: string
  type: string
  is_top: boolean
  publish_time: string | null
}

// ---------- LLM 网关 ----------
export type Money = string | number
export type GatewayProtocol = 'openai' | 'anthropic'
export type GatewayAuthType = 'bearer' | 'x-api-key' | 'api-key' | 'custom'
export type GatewayModality = 'text' | 'image' | 'audio'
export type GatewayCapability =
  | 'stream'
  | 'tools'
  | 'thinking'
  | 'prompt_cache'
  | 'structured_output'
  | 'multimodal'
export type GatewayHealthStatus = 'unknown' | 'healthy' | 'degraded' | 'unavailable'
export type GatewayEffectiveKeyStatus = 'enabled' | 'disabled' | 'expired' | 'revoked'

export interface GatewayChannelRecord {
  id: number
  name: string
  provider: string
  region: string | null
  proxy_url: string | null
  credential_hint: string | null
  default_weight: number
  default_priority: number
  account_rpm_limit: number | null
  account_tpm_limit: number | null
  account_concurrency_limit: number | null
  timeout_seconds: number | null
  status: number
  remark: string | null
  created_at: string
  updated_at: string
}

export interface GatewayChannelListItem extends GatewayChannelRecord {
  endpoint_count: number
  protocols: GatewayProtocol[]
}

export interface GatewayEndpointRecord {
  id: number
  channel_id: number
  protocol: GatewayProtocol
  base_url: string
  path_template: string | null
  auth_type: GatewayAuthType
  credential_hint: string | null
  has_credential: boolean
  extra_headers: Record<string, string> | null
  has_extra_headers: boolean
  capabilities: GatewayCapability[]
  health_status: GatewayHealthStatus
  enabled: boolean
  timeout_seconds: number | null
  last_checked_at: string | null
  last_error_at: string | null
  last_error_message: string | null
  created_at: string
  updated_at: string
}

export interface GatewayChannelDetail extends GatewayChannelRecord {
  endpoints: GatewayEndpointRecord[]
}

export interface GatewayChannelPayload {
  name: string
  provider: string
  region?: string | null
  proxy_url?: string | null
  credential?: string
  default_weight?: number
  default_priority?: number
  account_rpm_limit?: number | null
  account_tpm_limit?: number | null
  account_concurrency_limit?: number | null
  timeout_seconds?: number | null
  status?: number
  remark?: string | null
}

export interface GatewayEndpointPayload {
  protocol: GatewayProtocol
  base_url: string
  auth_type: GatewayAuthType
  extra_headers?: Record<string, string> | null
  credential?: string | null
  capabilities?: GatewayCapability[]
  enabled?: boolean
  timeout_seconds?: number | null
}

export interface GatewayPriceRange {
  input_min: Money
  input_max: Money
  output_min: Money
  output_max: Money
}

export interface GatewayBindingRecord {
  id: number
  model_id: number
  endpoint_id: number
  channel_id: number
  channel_name: string
  endpoint_label: string
  protocol: GatewayProtocol
  upstream_model_id: string
  input_price: Money
  output_price: Money
  cache_read_price: Money | null
  cache_write_price: Money | null
  reasoning_price: Money | null
  weight: number
  priority: number
  status: number
  created_at: string
  updated_at: string
}

export interface GatewayBindingBrief {
  id: number
  endpoint_id: number
  channel_id: number
  channel_name: string
  endpoint_label: string
  protocol: GatewayProtocol
  upstream_model_id: string
  status: number
}

export interface GatewayModelBase {
  id: number
  name: string
  display_name: string | null
  context_window: number
  modality: GatewayModality[]
  capabilities: GatewayCapability[]
  default_input_price: Money | null
  default_output_price: Money | null
  description: string | null
  status: number
  created_at: string
  updated_at: string
}

export interface GatewayModelRecord extends GatewayModelBase {
  protocols: GatewayProtocol[]
  price_range: GatewayPriceRange | null
  bindings: GatewayBindingBrief[]
}

export interface GatewayModelDetail extends GatewayModelBase {
  bindings: GatewayBindingRecord[]
}

export interface GatewayModelPayload {
  name: string
  display_name?: string | null
  context_window: number
  modality?: GatewayModality[]
  capabilities?: GatewayCapability[]
  default_input_price?: Money | null
  default_output_price?: Money | null
  description?: string | null
  status?: number
}

export interface GatewayBindingPayload {
  endpoint_id: number
  upstream_model_id: string
  input_price: Money
  output_price: Money
  cache_read_price?: Money | null
  cache_write_price?: Money | null
  reasoning_price?: Money | null
  weight?: number
  priority?: number
  status?: number
}

export interface GatewayVirtualKeyRecord {
  id: number
  name: string
  key_prefix: string
  key_last4: string
  owner_user_id: number
  owner_username: string
  owner_nickname: string
  owner_enabled: boolean
  protocol_scope: GatewayProtocol[]
  model_scope: string[]
  rpm_limit: number | null
  status: number
  effective_status: GatewayEffectiveKeyStatus
  expires_at: string | null
  last_used_at: string | null
  created_by: number | null
  created_at: string
  updated_at: string
  revoked_at: string | null
}

export interface GatewayVirtualKeyCreateResult extends GatewayVirtualKeyRecord {
  full_key: string
}

export interface GatewayVirtualKeyPayload {
  name: string
  owner_user_id: number
  protocol_scope: GatewayProtocol[]
  model_scope?: string[]
  expires_at?: string | null
  rpm_limit?: number | null
  status?: number
}

export interface GatewayRequestLogRecord {
  id: number
  request_id: string
  created_at: string
  request_path: string
  protocol: GatewayProtocol
  model_name: string
  user_id: number | null
  username: string | null
  virtual_key_id: number | null
  key_prefix: string | null
  key_last4: string | null
  channel_id: number | null
  channel_name: string | null
  endpoint_id: number | null
  endpoint_label: string | null
  upstream_model_id: string | null
  stream: boolean
  status_code: number
  upstream_status_code: number | null
  error_code: string | null
  error_message: string | null
  latency_ms: number
  first_token_ms: number | null
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  reasoning_tokens: number
  total_tokens: number
  usage_missing: boolean
  price_missing: boolean
  cost_usd: Money
  cache_hit: boolean
  retry_count: number
  route_decision: Record<string, any> | null
  client_ip: string | null
  user_agent: string | null
}

export interface GatewayUsageSummary {
  request_count: number
  error_count: number
  input_tokens: number
  output_tokens: number
  cache_read_tokens: number
  cache_write_tokens: number
  reasoning_tokens: number
  total_tokens: number
  cost_usd: Money
}

export interface GatewayUsageByUser {
  user_id: number | null
  username: string | null
  nickname: string | null
  roles: string[]
  key_count: number
  request_count: number
  total_tokens: number
  cost_usd: Money
}

export interface GatewayUsageByModel {
  model_id: number | null
  model_name: string | null
  request_count: number
  total_tokens: number
  cost_usd: Money
}

export interface GatewayUsageByChannel {
  channel_id: number | null
  channel_name: string | null
  request_count: number
  total_tokens: number
  cost_usd: Money
}

export interface GatewayUsageByKey {
  virtual_key_id: number | null
  key_name: string | null
  key_prefix: string | null
  key_last4: string | null
  owner_user_id: number | null
  owner_username: string | null
  request_count: number
  total_tokens: number
  cost_usd: Money
}

export interface GatewaySettingItem {
  key: string
  value: any
  value_type: string
  description: string
  readonly: boolean
}

export interface GatewaySettingGroup {
  name: string
  title: string
  items: GatewaySettingItem[]
}

export interface GatewayChannelQuery {
  page: number
  page_size: number
  keyword?: string
}

export interface GatewayModelQuery {
  page: number
  page_size: number
  keyword?: string
}

export interface GatewayKeyQuery {
  page: number
  page_size: number
  keyword?: string
}

export interface GatewayLogQuery {
  page: number
  page_size: number
  start?: string
  end?: string
  protocol?: GatewayProtocol
  status_code?: number
  model_name?: string
  user_id?: number
  virtual_key_id?: number
  request_id?: string
  endpoint_id?: number
}

export interface GatewayUsageQuery {
  start_date?: string
  end_date?: string
  user_id?: number
  virtual_key_id?: number
  model_id?: number
  channel_id?: number
}
