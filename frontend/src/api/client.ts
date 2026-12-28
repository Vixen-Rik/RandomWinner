/* API-клиент Aroma Shopping. Авторизация через заголовок X-Session-Token. */

const TOKEN_KEY = 'aroma_session_token' // только токен сессии, не бизнес-данные

export class ApiError extends Error {
  status: number
  detail: unknown
  constructor(status: number, detail: unknown, fallbackMsg: string) {
    super(typeof detail === 'string' ? detail : fallbackMsg)
    this.status = status
    this.detail = detail
  }
}

export function getToken(): string {
  return sessionStorage.getItem(TOKEN_KEY) || localStorage.getItem(TOKEN_KEY) || ''
}
export function setToken(t: string, persist = false) {
  clearToken()
  if (persist) localStorage.setItem(TOKEN_KEY, t)
  else sessionStorage.setItem(TOKEN_KEY, t)
}
export function clearToken() {
  sessionStorage.removeItem(TOKEN_KEY)
  localStorage.removeItem(TOKEN_KEY)
}

let onUnauthorized: (() => void) | null = null
export function setUnauthorizedHandler(fn: () => void) { onUnauthorized = fn }

async function request<T>(path: string, opts: RequestInit = {}, raw = false): Promise<any> {
  const headers: Record<string, string> = {
    'X-Session-Token': getToken(),
    ...(opts.headers as Record<string, string> || {}),
  }
  if (opts.body && typeof opts.body === 'string') headers['Content-Type'] = 'application/json'
  let resp: Response
  try {
    resp = await fetch(path, { ...opts, headers })
  } catch {
    throw new ApiError(0, 'Сервер недоступен. Проверьте, что backend запущен.', 'Ошибка сети')
  }
  if (resp.status === 401) {
    clearToken()
    if (onUnauthorized) onUnauthorized()
    let msg = 'Требуется авторизация.'
    try { msg = (await resp.json()).detail || msg } catch { /* ignore */ }
    throw new ApiError(401, msg, msg)
  }
  if (raw) {
    if (!resp.ok) {
      let msg = 'Ошибка сервера'
      try { msg = JSON.stringify((await resp.json()).detail) } catch { /* ignore */ }
      throw new ApiError(resp.status, msg, msg)
    }
    return resp
  }
  let data: any = null
  try { data = await resp.json() } catch { /* пустой ответ */ }
  if (!resp.ok) {
    const detail = data?.detail ?? `HTTP ${resp.status}`
    throw new ApiError(resp.status, detail, 'Произошла ошибка сервера.')
  }
  return data as T
}

const qs = (p: Record<string, string | number | boolean | undefined>) => {
  const parts: string[] = []
  for (const [k, v] of Object.entries(p))
    if (v !== undefined && v !== '') parts.push(`${encodeURIComponent(k)}=${encodeURIComponent(String(v))}`)
  return parts.length ? '?' + parts.join('&') : ''
}

// ---------- Типы ----------
export interface Raffle {
  id: number; name: string; description: string; prize_info: string
  extra_info: string; status: 'active' | 'archived'; created_at: string
  participants_count: number; tickets_total: number; tickets_active: number; draws_count: number
}
export interface TicketInfo { id: number; number: string; is_active: boolean; created_at: string }
export interface ParticipantRow {
  id: number; full_name: string; phone: string; comment: string
  registered_at: string; is_active: boolean; tickets: TicketInfo[]
  ticket_numbers: string[]; primary_ticket: string; active_count: number
}
export interface ParticipantsPage {
  rows: ParticipantRow[]; total: number; page: number; pages: number
  per_page: number
  stats: { participants_total: number; tickets_total: number; tickets_active: number; tickets_cancelled: number }
}
export interface DrawWinner { place: number; ticket_number: string; full_name: string; phone_masked: string; phone?: string }
export interface Draw {
  id: number; raffle_id: number; raffle_name: string; conducted_at: string
  winners_count_requested: number; unique_winner_per_person: boolean
  participants_count: number; tickets_count: number; rng_method: string
  seed_hash: string; summary?: string; winners: DrawWinner[]
}
export interface Dashboard {
  raffles_total: number; raffles_active: number; participants_total: number
  tickets_total: number; tickets_active: number
  recent_draws: { id: number; raffle_id: number; raffle_name: string; conducted_at: string; winners_count: number; summary: string }[]
}
export interface AuditEntry {
  id: number; created_at: string; admin_username: string; action: string
  entity_type: string; entity_id: number | null; raffle_id: number | null; details: string
}
export interface BackupRecord {
  id: number; filename: string; created_at: string; size_bytes: number
  checksum_sha256: string; kind: string; note: string
}
export interface UploadedBackup {
  id: number; filename: string
  raffles: number; participants: number; tickets: number; draws: number
}
export interface ImportPreviewItem {
  row: number; ticket: string; name: string; phone: string
  status: 'ok' | 'duplicate_ticket' | 'duplicate_phone' | 'invalid'; messages: string[]
}
export interface ImportPreview {
  items: ImportPreviewItem[]; total: number; ok: number
  duplicate_ticket: number; duplicate_phone: number; invalid: number
}
/** Дубликаты из HTTP 409 */
export interface ConflictTicket {
  code: 'DUPLICATE_TICKET'
  message: string
  existing?: { ticket_number: string; ticket_active: boolean; participant: { id: number; full_name: string; phone: string; tickets: string[]; registered_at: string } }
}
export interface ConflictPhone {
  code: 'DUPLICATE_PHONE'; message: string
  matches: { id: number; full_name: string; phone: string; tickets: string[]; registered_at: string }[]
}

// ---------- API ----------
export const api = {
  login: (username: string, password: string) =>
    request<{ token: string; username: string; must_change_password: boolean }>('/api/auth/login', {
      method: 'POST', body: JSON.stringify({ username, password }),
    }),
  logout: () => request('/api/auth/logout', { method: 'POST' }),
  me: () => request<{ username: string }>('/api/auth/me'),
  changePassword: (old_password: string, new_password: string) =>
    request('/api/auth/change-password', { method: 'POST', body: JSON.stringify({ old_password, new_password }) }),

  dashboard: () => request<Dashboard>('/api/raffles/stats/dashboard'),
  listRaffles: (status = 'all') => request<Raffle[]>(`/api/raffles${qs({ status })}`),
  getRaffle: (id: number) => request<Raffle>(`/api/raffles/${id}`),
  createRaffle: (b: { name: string; description: string; prize_info: string; extra_info: string }) =>
    request<Raffle>('/api/raffles', { method: 'POST', body: JSON.stringify(b) }),
  updateRaffle: (id: number, b: { name: string; description: string; prize_info: string; extra_info: string }) =>
    request<Raffle>(`/api/raffles/${id}`, { method: 'PUT', body: JSON.stringify(b) }),
  archiveRaffle: (id: number) => request<Raffle>(`/api/raffles/${id}/archive`, { method: 'POST' }),
  unarchiveRaffle: (id: number) => request<Raffle>(`/api/raffles/${id}/unarchive`, { method: 'POST' }),
  deleteRaffle: (id: number, confirmName: string) =>
    request(`/api/raffles/${id}${qs({ confirm_name: confirmName })}`, { method: 'DELETE' }),

  participants: (rid: number, p: { search?: string; sort?: string; page?: number; per_page?: number }) =>
    request<ParticipantsPage>(`/api/raffles/${rid}/participants${qs(p)}`),
  participantDetail: (rid: number, pid: number) =>
    request<{ id: number; full_name: string; phone: string; tickets: TicketInfo[]; wins: { draw_id: number; place: number; ticket_number: string; conducted_at: string }[]; comment: string; is_active: boolean } & ParticipantRow>(`/api/raffles/${rid}/participants/${pid}`),
  addParticipant: (rid: number, b: { ticket_number: string; full_name: string; phone: string; comment: string; allow_duplicate_phone: boolean }) =>
    request(`/api/raffles/${rid}/participants`, { method: 'POST', body: JSON.stringify(b) }),
  editParticipant: (rid: number, pid: number, b: { full_name?: string; phone?: string; comment?: string; allow_duplicate_phone?: boolean }) =>
    request(`/api/raffles/${rid}/participants/${pid}`, { method: 'PUT', body: JSON.stringify(b) }),
  updateTicket: (rid: number, pid: number, tid: number, cancel: boolean) =>
    request(`/api/raffles/${rid}/participants/${pid}/tickets/${tid}`, { method: 'PATCH', body: JSON.stringify({ cancel }) }),
  setParticipantActive: (rid: number, pid: number, active: boolean) =>
    request(`/api/raffles/${rid}/participants/${pid}/active${qs({ active })}`, { method: 'PATCH' }),
  deleteParticipant: (rid: number, pid: number) =>
    request(`/api/raffles/${rid}/participants/${pid}`, { method: 'DELETE' }),

  runDraw: (rid: number, winners_count: number, unique_winner_per_person: boolean) =>
    request<Draw>(`/api/raffles/${rid}/draw`, { method: 'POST', body: JSON.stringify({ winners_count, unique_winner_per_person }) }),
  drawHistory: (rid: number) => request<Draw[]>(`/api/raffles/${rid}/draws`),
  drawDetail: (id: number) => request<Draw>(`/api/draws/${id}`),
  downloadProtocol: (id: number) => downloadFile(`/api/draws/${id}/protocol`),
  downloadResultsCsv: (id: number) => downloadFile(`/api/draws/${id}/results.csv`),

  importPreview: (rid: number, file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return request<ImportPreview>(`/api/raffles/${rid}/import/preview`, { method: 'POST', body: fd })
  },
  importApply: (rid: number, file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return request<{ added: number; skipped: number; errors: string[] }>(`/api/raffles/${rid}/import/apply`, { method: 'POST', body: fd })
  },
  exportParticipantsCsv: (rid: number) => downloadFile(`/api/raffles/${rid}/export/participants.csv`),
  exportParticipantsXlsx: (rid: number) => downloadFile(`/api/raffles/${rid}/export/participants.xlsx`),

  listBackups: () => request<BackupRecord[]>('/api/backups'),
  createBackup: (note: string) => request('/api/backups', { method: 'POST', body: JSON.stringify({ note }) }),
  uploadBackup: (file: File) => {
    const fd = new FormData(); fd.append('file', file)
    return request<UploadedBackup>('/api/backups/upload', { method: 'POST', body: fd })
  },
  verifyBackup: (id: number) => request<{ ok: boolean; message: string }>(`/api/backups/${id}/verify`, { method: 'POST' }),
  restoreBackup: (id: number, confirmName: string) =>
    request<{ ok: boolean; message: string }>(`/api/backups/${id}/restore${qs({ confirm_name: confirmName })}`, { method: 'POST' }),
  downloadBackup: (id: number) => downloadFile(`/api/backups/${id}/download`),

  audit: (limit = 200, action = '') => request<AuditEntry[]>(`/api/audit${qs({ limit, action })}`),
  settings: () => request<Record<string, string | number>>('/api/settings'),
}

async function downloadFile(path: string) {
  const resp = await request(path, {}, true)
  const blob = await resp.blob()
  const cd = resp.headers.get('Content-Disposition') || ''
  const m = cd.match(/filename="?([^";]+)"?/)
  const a = document.createElement('a')
  a.href = URL.createObjectURL(blob)
  a.download = m ? m[1] : path.split('/').pop() || 'download'
  document.body.appendChild(a); a.click(); a.remove()
  setTimeout(() => URL.revokeObjectURL(a.href), 5000)
}
