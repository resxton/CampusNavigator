import { PlanGraphData, SavePayload } from './types';

const API_BASE = '';
const TOKEN_KEY = 'vkrb_admin_token';

// ── Auth ────────────────────────────────────────────────────────────────────
// /admin/* now requires a Bearer token from an is_admin user (see backend
// app/api/deps.py:get_current_admin). Token is kept in localStorage and
// attached to every request; a 401/403 clears it and asks the caller to
// show the login screen again (see LoginGate.tsx).

export function getToken(): string | null {
  return localStorage.getItem(TOKEN_KEY);
}

function setToken(token: string): void {
  localStorage.setItem(TOKEN_KEY, token);
}

export function clearToken(): void {
  localStorage.removeItem(TOKEN_KEY);
}

export async function login(email: string, password: string): Promise<void> {
  const res = await fetch(`${API_BASE}/auth/login`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ email, password }),
  });
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new Error(`Не удалось войти (${res.status}): ${text}`);
  }
  const data = await res.json() as { access_token: string };
  setToken(data.access_token);
}

/** Ошибка HTTP-запроса: status и разобранное поле detail из JSON-тела (если оно есть). */
export class ApiError extends Error {
  readonly status: number;
  readonly detail: unknown;
  constructor(message: string, status: number, detail: unknown) {
    super(message);
    this.name = 'ApiError';
    this.status = status;
    this.detail = detail;
  }
}

function parseDetail(text: string): unknown {
  try {
    const body = JSON.parse(text) as { detail?: unknown } | null;
    return body && typeof body === 'object' ? body.detail : undefined;
  } catch {
    return undefined;
  }
}

/** Тело 409 при сохранении графа поверх чужой версии. */
export interface GraphConflictInfo {
  code: 'graph_conflict';
  message: string;
  current_revision: number;
  updated_at: string | null;
  updated_by: string | null;
}

export function getGraphConflict(err: unknown): GraphConflictInfo | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const d = err.detail as Partial<GraphConflictInfo> | undefined;
  return d && typeof d === 'object' && d.code === 'graph_conflict' ? (d as GraphConflictInfo) : null;
}

async function request<T>(path: string, init?: RequestInit): Promise<T> {
  const token = getToken();
  const headers = new Headers(init?.headers);
  if (token) headers.set('Authorization', `Bearer ${token}`);

  const res = await fetch(`${API_BASE}${path}`, { ...init, headers });
  if (res.status === 401 || res.status === 403) {
    clearToken();
  }
  if (!res.ok) {
    const text = await res.text().catch(() => res.statusText);
    throw new ApiError(`${init?.method ?? 'GET'} ${path} → ${res.status}: ${text}`, res.status, parseDetail(text));
  }
  if (res.status === 204) return undefined as T;
  return res.json() as Promise<T>;
}

export interface FloorPlanMeta {
  id: number;        // plan_id
  floor_id: number;
  title: string;
  photo_url: string | null;
}

// GET /admin/floors/{floor_id}/plan — creates the plan if it doesn't exist yet
export async function getOrCreateFloorPlan(floorId: number): Promise<FloorPlanMeta> {
  return request<FloorPlanMeta>(`/admin/floors/${floorId}/plan`);
}

export async function loadPlanGraph(planId: number): Promise<PlanGraphData> {
  return request<PlanGraphData>(`/admin/plans/${planId}/graph`);
}

export interface SaveGraphOptions {
  /** Ревизия, на которой основаны правки; при расхождении с сервером придёт 409. */
  baseRevision?: number | null;
  /** Сохранить без проверки ревизии (перезаписать чужие правки). */
  force?: boolean;
}

export async function savePlanGraph(planId: number, payload: SavePayload, opts: SaveGraphOptions = {}): Promise<PlanGraphData> {
  const body: SavePayload = {
    ...payload,
    ...(opts.baseRevision != null ? { base_revision: opts.baseRevision } : {}),
    ...(opts.force ? { force: true } : {}),
  };
  const result = await request<PlanGraphData>(`/admin/plans/${planId}/graph`, {
    method: 'PUT',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(body),
  });
  window.dispatchEvent(new Event(GRAPH_SAVED_EVENT));
  return result;
}

// GET /admin/plans/tree
export interface TreeFloor     { id: number; name: string; sort_order?: number; }
export interface TreeStructure { id: number; name: string; floors: TreeFloor[]; }
export interface TreeBuilding  { id: number; name: string; structures: TreeStructure[]; }
export interface TreeCampus    { id: number; name: string; buildings: TreeBuilding[]; }

export async function createCampus(name: string): Promise<{ id: number; name: string }> {
  return request('/admin/campuses', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }) });
}
export async function createBuilding(campus_id: number, name: string): Promise<{ id: number; name: string }> {
  return request('/admin/buildings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ campus_id, name }) });
}
export async function createStructure(building_id: number, name: string): Promise<{ id: number; name: string }> {
  return request('/admin/structures', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ building_id, name }) });
}
export async function createFloor(structure_id: number, name: string, sort_order?: number, level?: number | null): Promise<{ id: number; name: string }> {
  return request('/admin/floors', {
    method: 'POST', headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      structure_id, name,
      ...(sort_order !== undefined ? { sort_order } : {}),
      ...(level != null ? { level } : {}),
    }),
  });
}

export interface FloorOut {
  id: number;
  structure_id: number;
  name: string;
  sort_order: number;
  level: number | null;
  plan_id: number | null;
}

// GET /admin/floors?structure_id= — этажи структуры вместе с level
export async function getFloors(structureId: number): Promise<FloorOut[]> {
  return request<FloorOut[]>(`/admin/floors?structure_id=${structureId}`);
}

// PATCH /admin/floors/{id} — level: null сбрасывает уровень (берётся из названия)
export async function patchFloorLevel(floorId: number, level: number | null): Promise<FloorOut> {
  return request<FloorOut>(`/admin/floors/${floorId}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ level }),
  });
}

// ── Шахты лестниц и лифтов ────────────────────────────────────────────────────

export type ShaftKind = 'stairs' | 'elevator';

export interface ShaftNode {
  node_id: number;
  plan_id: number;
  floor_id: number;
  floor_name: string;
  level: number | null;
  node_name: string | null;
}

export interface Shaft {
  id: number;
  structure_id: number;
  kind: ShaftKind;
  name: string;
  nodes: ShaftNode[];
}

export async function getShafts(structureId: number): Promise<Shaft[]> {
  return request<Shaft[]>(`/admin/shafts?structure_id=${structureId}`);
}

export async function createShaft(data: { structure_id: number; kind: ShaftKind; name: string; node_ids?: number[] }): Promise<Shaft> {
  return request<Shaft>('/admin/shafts', {
    method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(data),
  });
}

export async function renameShaft(id: number, name: string): Promise<Shaft> {
  return request<Shaft>(`/admin/shafts/${id}`, {
    method: 'PATCH', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ name }),
  });
}

// 204 без тела; узлы шахты остаются, но отвязываются
export async function deleteShaft(id: number): Promise<void> {
  const token = getToken();
  const res = await fetch(`${API_BASE}/admin/shafts/${id}`, {
    method: 'DELETE', headers: token ? { Authorization: `Bearer ${token}` } : undefined,
  });
  if (res.status === 401 || res.status === 403) clearToken();
  if (!res.ok) throw new Error(`DELETE /admin/shafts/${id} → ${res.status}: ${await res.text().catch(() => res.statusText)}`);
}

/** Событие после успешного сохранения графа: шахты на сервере могли измениться. */
export const GRAPH_SAVED_EVENT = 'vkrb-graph-saved';

/** Шахта переименована на сервере (detail: { id, name }): сервер переименовал и её узлы, открытый план должен подхватить имена. */
export const SHAFT_RENAMED_EVENT = 'vkrb-shaft-renamed';

export type BreadcrumbLevel = 'campus' | 'building' | 'structure' | 'floor';
export interface Breadcrumb { id: number; name: string; level: BreadcrumbLevel; }

export async function getPlansTree(): Promise<TreeCampus[]> {
  return request<TreeCampus[]>('/admin/plans/tree');
}

/** Returns breadcrumbs with entity ids for a given floor_id, or null if not found */
export function findBreadcrumb(tree: TreeCampus[], floorId: number): Breadcrumb[] | null {
  for (const campus of tree) {
    for (const building of campus.buildings) {
      for (const structure of building.structures) {
        for (const floor of structure.floors) {
          if (floor.id === floorId) {
            return [
              { id: campus.id,    name: campus.name,    level: 'campus' },
              { id: building.id,  name: building.name,  level: 'building' },
              { id: structure.id, name: structure.name, level: 'structure' },
              { id: floor.id,     name: floor.name,     level: 'floor' },
            ];
          }
        }
      }
    }
  }
  return null;
}

const LEVEL_PATH: Record<BreadcrumbLevel, string> = {
  campus:    'campuses',
  building:  'buildings',
  structure: 'structures',
  floor:     'floors',
};

export const LOCATION_DELETED_EVENT = 'vkrb-location-deleted';

export interface LocationDeletionPreview {
  kind: BreadcrumbLevel;
  id: number;
  name: string;
  counts: Record<'buildings' | 'structures' | 'floors' | 'plans' | 'objects' | 'nodes' | 'edges' | 'outdoor_links' | 'shafts', number>;
  external_objects: number;
  external_nodes: number;
  confirmation_token: string;
}

export function previewLocationDeletion(level: BreadcrumbLevel, id: number): Promise<LocationDeletionPreview> {
  return request(`/admin/locations/${level}/${id}/deletion-preview`);
}

export function deleteLocation(level: BreadcrumbLevel, id: number, confirmationToken: string): Promise<void> {
  return request(`/admin/locations/${level}/${id}`, {
    method: 'DELETE',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ confirmation_token: confirmationToken }),
  });
}

export async function renameBreadcrumb(level: BreadcrumbLevel, id: number, name: string): Promise<void> {
  await request(`/admin/${LEVEL_PATH[level]}/${id}`, {
    method: 'PATCH',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ name }),
  });
}

export interface ObjectTypeOut {
  id: number;
  name: string;
}

export interface ObjectOut {
  id: number;
  plan_id: number;
  name: string;
  description: string | null;
  object_type: ObjectTypeOut;
}

export async function getObjectTypes(): Promise<ObjectTypeOut[]> {
  return request<ObjectTypeOut[]>('/admin/object-types');
}

export async function createObjectType(data: { name: string }): Promise<ObjectTypeOut> {
  return request<ObjectTypeOut>('/admin/object-types', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
}

/** Тело 409, если помещение с таким названием уже есть в структуре (на любом этаже). */
export interface ObjectNameTakenInfo {
  code: 'object_name_taken';
  message: string;
  existing: { id: number; floor_name: string; structure_name: string }[];
}

export function getObjectNameTaken(err: unknown): ObjectNameTakenInfo | null {
  if (!(err instanceof ApiError) || err.status !== 409) return null;
  const d = err.detail as Partial<ObjectNameTakenInfo> | undefined;
  return d && typeof d === 'object' && d.code === 'object_name_taken' ? (d as ObjectNameTakenInfo) : null;
}

export async function createObject(data: {
  plan_id: number;
  object_type_id: number;
  name: string;
  description?: string | null;
  /** true — создать, даже если название уже занято в структуре (после подтверждения пользователем). */
  allow_duplicate?: boolean;
}): Promise<ObjectOut> {
  return request<ObjectOut>('/admin/objects', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
  });
}

// ── Cross-floor edges ─────────────────────────────────────────────────────────

export interface CrossFloorNodeInfo {
  node_id: number;
  node_name: string | null;
  node_type: string;
  plan_id: number;
  floor_id: number;
  floor_name: string;
  x: number;
  y: number;
}

export interface CrossFloorEdge {
  id: number;
  cost: number;
  from_node: CrossFloorNodeInfo;
  to_node: CrossFloorNodeInfo;
  is_virtual: boolean;
}

export interface TransitionNode {
  id: number;
  x: number;
  y: number;
  name: string | null;
  node_type: string;
}

export interface PlanWithTransitions {
  plan_id: number;
  floor_id: number;
  floor_name: string;
  transition_nodes: TransitionNode[];
}

export async function getCrossFloorEdges(): Promise<CrossFloorEdge[]> {
  return request<CrossFloorEdge[]>('/admin/cross-floor-edges');
}

export async function createCrossFloorEdge(
  from_node_id: number,
  to_node_id: number,
  distance = 15.0,
  weight = 1.0,
): Promise<CrossFloorEdge> {
  return request<CrossFloorEdge>('/admin/cross-floor-edges', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({ from_node_id, to_node_id, distance, weight }),
  });
}

export async function deleteCrossFloorEdge(id: number): Promise<void> {
  await request(`/admin/cross-floor-edges/${id}`, { method: 'DELETE' });
}

export async function getPlansWithTransitions(): Promise<PlanWithTransitions[]> {
  return request<PlanWithTransitions[]>('/admin/transition-plans');
}

export async function uploadPlanImage(
  planId: number,
  file: File
): Promise<{ photo_url: string }> {
  const form = new FormData();
  form.append('file', file);
  await request<{ photo_url: string }>(`/admin/plans/${planId}/image`, {
    method: 'PUT',
    body: form,
  });
  return { photo_url: `/mobile/plans/${planId}/image?v=${Date.now()}` };
}

// ── Route preview (no auth required) ─────────────────────────────────────────

export interface PreviewObject {
  id: number;
  kind: 'object' | 'node';
  name: string;
  floor_name: string;
  floor_id: number;
  building_name: string;
}

export interface RoutePreviewResponse {
  total_distance: number;
  segments: Array<{
    plan_id: number;
    floor_name: string;
    polyline: Array<{ x: number; y: number }>;
  }>;
  steps: Array<{
    step: number;
    instruction: string;
    plan_id: number;
    floor_name: string;
    x: number;
    y: number;
  }>;
}

export async function searchObjectsPreview(q: string): Promise<PreviewObject[]> {
  return request<PreviewObject[]>(`/mobile/objects/search?q=${encodeURIComponent(q)}`);
}

export async function buildRoutePreview(
  from: PreviewObject,
  to: PreviewObject,
): Promise<RoutePreviewResponse> {
  return request<RoutePreviewResponse>('/mobile/route', {
    method: 'POST',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify({
      // "node"-kind results (exits/entrances) have no Object row — their id is a
      // NavNode id and must go through *_node_id, not *_object_id (see mobile.py
      // /objects/search: kind:"node" ids come from nav_node, not object).
      from_object_id: from.kind === 'object' ? from.id : undefined,
      from_node_id: from.kind === 'node' ? from.id : undefined,
      to_object_id: to.kind === 'object' ? to.id : undefined,
      to_node_id: to.kind === 'node' ? to.id : undefined,
    }),
  });
}
