// Запросы экрана «Уличные переходы» (/admin/outdoor-links*).
// Авторизация — как в api.ts: токен из localStorage, заголовок Bearer, при 401/403 токен сбрасывается.
import { clearToken, getToken } from '../api';

export type OutdoorZone = 'outside' | 'inside';
export type OutdoorSource = 'ors' | 'manual';

export interface OutdoorNode {
  node_id: number;
  node_name: string | null;
  plan_id: number;
  structure_id: number;
  structure_name: string;
  building_name: string;
  lat: number | null;
  lon: number | null;
  exit_zone: OutdoorZone;
}

export interface OutdoorPathPoint { lat: number; lon: number; }

export interface OutdoorLink {
  id: number;
  from_node: OutdoorNode;
  to_node: OutdoorNode;
  distance_m: number;
  duration_s: number | null;
  straight_distance_m: number | null;
  source: OutdoorSource;
  blocked: boolean;
  has_path: boolean;
  /** Точки пути. Админ-API отдаёт только has_path; поле учитывается, если сервер начнёт его возвращать. */
  path?: OutdoorPathPoint[] | null;
  updated_at: string | null;
  zone: OutdoorZone;
  needs_manual: boolean;
}

export interface OutdoorPair {
  from_node: OutdoorNode;
  to_node: OutdoorNode;
  zone: OutdoorZone;
  straight_distance_m: number | null;
  link_id: number | null;
  distance_m: number | null;
  duration_s: number | null;
  source: OutdoorSource | null;
  blocked: boolean | null;
  needs_manual: boolean;
}

export interface RecomputeSummary {
  computed: number;
  skipped: number;
  manual_only: number;
  errors: { from_node_id: number; to_node_id: number; error: string }[];
}

/** Ошибка запроса: status = 0 — сеть недоступна / соединение оборвано; detail — текст сервера, если был. */
export class OutdoorApiError extends Error {
  status: number;
  detail: string;
  constructor(status: number, detail: string) {
    super(detail || `Ошибка ${status}`);
    this.status = status;
    this.detail = detail;
  }
  /** Прокси/сервер не дождался ответа (долгий пересчёт) или связь оборвалась. */
  get isTimeout(): boolean {
    return this.status === 0 || this.status === 502 || this.status === 504 || this.status === 408;
  }
}

function detailOf(text: string): string {
  try {
    const d = (JSON.parse(text) as { detail?: unknown }).detail;
    if (typeof d === 'string') return d;
    if (Array.isArray(d)) return d.map((x) => (x as { msg?: string }).msg ?? '').filter(Boolean).join('; ');
  } catch { /* не JSON (например, HTML от прокси) */ }
  return '';
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers = new Headers(init?.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);
  if (init?.body) headers.set('Content-Type', 'application/json');

  let res: Response;
  try {
    res = await fetch(path, { ...init, headers });
  } catch {
    throw new OutdoorApiError(0, 'Нет связи с сервером');
  }
  if (res.status === 401 || res.status === 403) clearToken();
  if (!res.ok) {
    const text = await res.text().catch(() => '');
    throw new OutdoorApiError(res.status, detailOf(text));
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export const getOutdoorPairs = () => request<OutdoorPair[]>('/admin/outdoor-links/pairs');
export const getOutdoorLinks = () => request<OutdoorLink[]>('/admin/outdoor-links');

export const recomputeOutdoorLinks = (pairs?: [number, number][]) =>
  request<RecomputeSummary>('/admin/outdoor-links/recompute', {
    method: 'POST',
    body: JSON.stringify(pairs ? { force: false, pairs } : { force: false }),
  });

export const createManualOutdoorLink = (from_node_id: number, to_node_id: number, distance_m: number, duration_s?: number | null) =>
  request<OutdoorLink>('/admin/outdoor-links', {
    method: 'POST',
    body: JSON.stringify({ from_node_id, to_node_id, distance_m, ...(duration_s != null ? { duration_s } : {}) }),
  });

export const patchOutdoorLink = (id: number, body: { distance_m?: number; blocked?: boolean }) =>
  request<OutdoorLink>(`/admin/outdoor-links/${id}`, { method: 'PATCH', body: JSON.stringify(body) });

export const deleteOutdoorLink = (id: number) =>
  request<void>(`/admin/outdoor-links/${id}`, { method: 'DELETE' });
