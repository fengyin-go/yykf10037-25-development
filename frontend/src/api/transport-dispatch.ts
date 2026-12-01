/** 交通调度·时段用车联接口封装。
 *
 * 与后端 app/routers/transport_dispatch.py 一一对应。
 * 409 是领域规则冲突（如时段重叠、联已作废），消息面向值班员可直接展示。
 */
import { request } from './client'

export type TimeWindow = { start: string; end: string }

export type Vehicle = {
  id: number
  plate: string
  vehicle_type: string
  seats: number
  available: boolean
  note: string
  reason?: string
  conflicts?: Array<{
    plate: string
    owner_request_id: number
    owner_team: string
    occupied_window: TimeWindow
    conflict_window: TimeWindow
  }>
}

export type Voucher = {
  id: number
  request_id: number
  team: string
  vehicle_id: number
  plate: string
  seats_locked: number
  window: TimeWindow
  status: '持有中' | '已消费' | '已作废'
  void_reason: string
}

export type DispatchRequest = {
  id: number
  team: string
  people: number
  windows: TimeWindow[]
  status: string
  cancelled: boolean
  vouchers: Voucher[]
  dispatch_record_id: number | null
  last_search: { people: number; windows: TimeWindow[] } | null
}

export type SearchResult = {
  request_id: number
  team: string
  people: number
  windows: TimeWindow[]
  candidates: Vehicle[]
  rejected: Vehicle[]
}

async function post<T>(path: string, payload?: unknown): Promise<T> {
  const response = await request(path, {
    method: 'POST',
    body: JSON.stringify(payload ?? {}),
  })
  const body = await response.json()
  if (!response.ok) {
    throw new Error(body.detail ?? `接口返回 ${response.status}`)
  }
  return body as T
}

async function get<T>(path: string): Promise<T> {
  const response = await request(path)
  const body = await response.json()
  if (!response.ok) throw new Error(body.detail ?? `接口返回 ${response.status}`)
  return body as T
}

export function listVehicles(): Promise<{ items: Vehicle[] }> {
  return get('/api/transport-dispatch/vehicles')
}

export function createDispatchRequest(
  team: string,
  people: number,
  windows: TimeWindow[],
): Promise<{ ok: boolean; message: string; request: DispatchRequest }> {
  return post('/api/transport-dispatch/requests', { team, people, windows })
}

export function searchVehicles(
  requestId: number,
  people: number,
  windows: TimeWindow[],
): Promise<SearchResult> {
  return post('/api/transport-dispatch/search', {
    request_id: requestId,
    people,
    windows,
  })
}

export function issueVoucher(
  requestId: number,
  vehicleId: number,
  windows?: TimeWindow[],
): Promise<{ ok: boolean; message: string; voucher: Voucher }> {
  return post('/api/transport-dispatch/vouchers', {
    request_id: requestId,
    vehicle_id: vehicleId,
    windows,
  })
}

export function confirmDispatch(
  requestId: number,
  voucherId: number,
): Promise<{ ok: boolean; message: string; record: unknown }> {
  return post('/api/transport-dispatch/confirm', {
    request_id: requestId,
    voucher_id: voucherId,
  })
}

export function cancelWindow(
  requestId: number,
  windowIndex: number,
): Promise<{ ok: boolean; message: string; request: DispatchRequest }> {
  return post('/api/transport-dispatch/windows/cancel', {
    request_id: requestId,
    window_index: windowIndex,
  })
}

export function cancelRequest(
  requestId: number,
): Promise<{ ok: boolean; message: string; request: DispatchRequest }> {
  return post(`/api/transport-dispatch/requests/${requestId}/cancel`)
}

export function restoreRequest(
  requestId: number,
): Promise<{
  request: DispatchRequest
  retained_vouchers: Voucher[]
  message: string
  cancelled: boolean
}> {
  return get(`/api/transport-dispatch/requests/${requestId}/restore`)
}

export function adjustStart(
  requestId: number,
  vehicleId: number,
  newStart: string,
): Promise<{ ok: boolean; message: string; voucher: Voucher }> {
  return post('/api/transport-dispatch/adjust-start', {
    request_id: requestId,
    vehicle_id: vehicleId,
    new_start: newStart,
  })
}

/** 把 ISO 时刻截成 HH:MM 供 time 输入框与紧凑展示使用。 */
export function hhmm(value: string): string {
  return value.length >= 16 ? value.slice(11, 16) : value
}
