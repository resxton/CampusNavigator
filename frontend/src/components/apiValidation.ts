// Запросы серверной проверки данных (/admin/validation, /admin/plans/{id}/validation).
// Авторизация — как в api.ts: токен из localStorage, заголовок Bearer, при 401/403 токен сбрасывается.
import { clearToken, getToken } from '../api';

export type ServerSeverity = 'error' | 'warning' | 'info';

export interface ServerIssue {
  /** Стабильный код (snake_case). Список кодов может расти — UI не должен на него опираться. */
  code: string;
  severity: ServerSeverity;
  message: string;
  hint: string | null;
  structure_id: number | null;
  structure_name: string | null;
  building_name: string | null;
  plan_id: number | null;
  floor_id: number | null;
  floor_name: string | null;
  node_ids: number[];
  object_ids: number[];
  /** Пиксельные координаты точки фокуса на плане. */
  x: number | null;
  y: number | null;
}

export interface ServerReport {
  generated_at: string;
  summary: { error: number; warning: number; info: number };
  issues: ServerIssue[];
}

export interface ValidationFilters {
  structure_id?: number | null;
  severity?: ServerSeverity | null;
  code?: string | null;
}

export class ValidationApiError extends Error {
  status: number;
  constructor(status: number, detail: string) {
    super(detail || (status === 0 ? 'Нет связи с сервером' : `Ошибка ${status}`));
    this.status = status;
  }
}

function detailOf(text: string): string {
  try {
    const d = (JSON.parse(text) as { detail?: unknown }).detail;
    if (typeof d === 'string') return d;
  } catch { /* не JSON */ }
  return '';
}

async function request<T>(path: string): Promise<T> {
  const token = getToken();
  const headers = new Headers();
  if (token) headers.set('Authorization', `Bearer ${token}`);
  let res: Response;
  try {
    res = await fetch(path, { headers });
  } catch {
    throw new ValidationApiError(0, '');
  }
  if (res.status === 401 || res.status === 403) clearToken();
  if (!res.ok) throw new ValidationApiError(res.status, detailOf(await res.text().catch(() => '')));
  return res.json() as Promise<T>;
}

/** Защита от неполного ответа: недостающие поля получают безопасные значения. */
function normalize(r: Partial<ServerReport> | null | undefined): ServerReport {
  const issues = (r?.issues ?? []).map((i) => ({
    ...i,
    hint: i.hint ?? null,
    node_ids: i.node_ids ?? [],
    object_ids: i.object_ids ?? [],
    x: i.x ?? null,
    y: i.y ?? null,
  }));
  const count = (s: ServerSeverity) => issues.filter((i) => i.severity === s).length;
  return {
    generated_at: r?.generated_at ?? '',
    summary: r?.summary ?? { error: count('error'), warning: count('warning'), info: count('info') },
    issues,
  };
}

export async function getCampusValidation(f: ValidationFilters = {}): Promise<ServerReport> {
  const q = new URLSearchParams();
  if (f.structure_id != null) q.set('structure_id', String(f.structure_id));
  if (f.severity) q.set('severity', f.severity);
  if (f.code) q.set('code', f.code);
  const qs = q.toString();
  return normalize(await request<ServerReport>(`/admin/validation${qs ? `?${qs}` : ''}`));
}

export async function getPlanValidation(planId: number): Promise<ServerReport> {
  return normalize(await request<ServerReport>(`/admin/plans/${planId}/validation`));
}

export function severityWord(s: ServerSeverity): string {
  return s === 'error' ? 'Ошибка' : s === 'warning' ? 'Предупреждение' : 'Замечание';
}

/** Склонение: plural(1, 'ошибка','ошибки','ошибок'). */
export function plural(n: number, one: string, few: string, many: string): string {
  const m10 = n % 10, m100 = n % 100;
  if (m10 === 1 && m100 !== 11) return one;
  if (m10 >= 2 && m10 <= 4 && (m100 < 12 || m100 > 14)) return few;
  return many;
}

export function summaryText(s: ServerReport['summary']): string {
  return `${s.error} ${plural(s.error, 'ошибка', 'ошибки', 'ошибок')} · ${s.warning} ${plural(s.warning, 'предупреждение', 'предупреждения', 'предупреждений')} · ${s.info} ${plural(s.info, 'замечание', 'замечания', 'замечаний')}`;
}
