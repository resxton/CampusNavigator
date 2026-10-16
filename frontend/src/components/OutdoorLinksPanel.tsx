import React, { useCallback, useEffect, useLayoutEffect, useMemo, useRef, useState } from 'react';
import {
  Alert, Badge, Button, Chip, Dialog, EmptyState, IconChevronDown, IconChevronRight, IconChevronUp,
  IconEdit, IconInfo, IconLink, IconRoute, IconSearch, IconTrash, IconWarning, Skeleton, TextField, NumberField,
} from '../ui';
import {
  OutdoorApiError, OutdoorLink, OutdoorNode, OutdoorPair, OutdoorPathPoint, OutdoorSource, RecomputeSummary,
  createManualOutdoorLink, deleteOutdoorLink, getOutdoorLinks, getOutdoorPairs, patchOutdoorLink, recomputeOutdoorLinks,
} from './apiOutdoor';
import './outdoor.css';

/** Во сколько раз пешеходный путь может превышать прямую, прежде чем попросить проверить. */
const DETOUR_WARN = 3;

// ── Модель строки ────────────────────────────────────────────────────────────

interface Row {
  key: string;
  zone: 'outside' | 'inside';
  from: OutdoorNode;
  to: OutdoorNode;
  linkId: number | null;
  distance: number | null;
  durationS: number | null;
  source: OutdoorSource | null;
  blocked: boolean;
  straight: number | null;
  needsManual: boolean;
  hasPath: boolean;
  path: OutdoorPathPoint[] | null;
  noGps: boolean;
}

const pairKey = (a: number, b: number) => `${a}-${b}`;

function buildRows(pairs: OutdoorPair[], links: OutdoorLink[]): Row[] {
  const byId = new Map(links.map((l) => [l.id, l]));
  return pairs.map((p) => {
    const link = p.link_id != null ? byId.get(p.link_id) : undefined;
    const gps = (n: OutdoorNode) => n.lat != null && n.lon != null;
    return {
      key: pairKey(p.from_node.node_id, p.to_node.node_id),
      zone: p.zone,
      from: p.from_node,
      to: p.to_node,
      linkId: p.link_id,
      distance: p.distance_m,
      durationS: p.duration_s,
      source: p.source,
      blocked: !!p.blocked,
      straight: p.straight_distance_m,
      needsManual: p.needs_manual,
      hasPath: !!link?.has_path,
      path: link?.path && link.path.length > 1 ? link.path : null,
      noGps: !gps(p.from_node) || !gps(p.to_node),
    };
  });
}

const nodeName = (n: OutdoorNode) => n.node_name?.trim() || `Выход №${n.node_id}`;
const nodeWhere = (n: OutdoorNode) =>
  n.building_name && n.building_name !== n.structure_name ? `${n.structure_name} · ${n.building_name}` : n.structure_name;
const rowTitle = (r: Row) => `${nodeName(r.from)} → ${nodeName(r.to)}`;

const fmtM = (m: number) => `${Math.round(m).toLocaleString('ru-RU')} м`;
const fmtMin = (s: number | null) => (s == null ? null : `${Math.max(1, Math.round(s / 60))} мин`);
const fmtRatio = (r: number) => `×${r.toFixed(1).replace('.', ',')}`;
const detourOf = (r: Row) => (r.distance != null && r.straight && r.straight > 0 ? r.distance / r.straight : null);

/** Текст ошибки сервера без возможных секретов (ключи в строках запросов и заголовках). */
function safeText(s: string): string {
  const cleaned = s.replace(/(api[_-]?key|key|authorization|token)\s*[=:]\s*\S+/gi, '$1=…');
  return cleaned.length > 200 ? `${cleaned.slice(0, 200)}…` : cleaned;
}

// ── Фильтры ──────────────────────────────────────────────────────────────────

type Filter = 'all' | 'need' | 'manual' | 'blocked';

const FILTERS: { value: Filter; label: string; test: (r: Row) => boolean }[] = [
  { value: 'all',     label: 'Все',            test: () => true },
  { value: 'need',    label: 'Нужно задать',   test: (r) => r.needsManual || r.distance == null },
  { value: 'manual',  label: 'Ручные',         test: (r) => r.source === 'manual' },
  { value: 'blocked', label: 'Закрытые',       test: (r) => r.blocked },
];

// ── Схема пути ───────────────────────────────────────────────────────────────

/** Ширина элемента в пикселях (чтобы подписи в SVG не сжимались вместе с масштабом). */
function useWidth<T extends HTMLElement>(): [React.RefObject<T | null>, number] {
  const ref = useRef<T>(null);
  const [w, setW] = useState(0);
  useLayoutEffect(() => {
    const el = ref.current;
    if (!el) return;
    setW(el.clientWidth);
    if (typeof ResizeObserver === 'undefined') return;
    const ro = new ResizeObserver(() => setW(el.clientWidth));
    ro.observe(el);
    return () => ro.disconnect();
  }, []);
  return [ref, w];
}

function PathPreview({ row }: { row: Row }) {
  const [boxRef, width] = useWidth<HTMLDivElement>();
  const a = row.from, b = row.to;
  const hasEnds = a.lat != null && a.lon != null && b.lat != null && b.lon != null;
  const pts: OutdoorPathPoint[] | null = row.path ?? (row.hasPath && hasEnds
    ? [{ lat: a.lat as number, lon: a.lon as number }, { lat: b.lat as number, lon: b.lon as number }]
    : null);

  if (!pts) {
    return (
      <div className="ol-path">
        <p className="ol-path__none"><IconInfo size={18} />Путь не задан</p>
        <p className="pn-muted">
          {row.source === 'manual'
            ? 'Расстояние введено вручную, линии пути на карте у такой пары нет.'
            : 'Для этой пары путь ещё не построен. Нажмите «Пересчитать наружные».'}
        </p>
      </div>
    );
  }

  const lat0 = pts.reduce((s, p) => s + p.lat, 0) / pts.length;
  const kx = 111320 * Math.cos((lat0 * Math.PI) / 180), ky = 110540;
  const xy = pts.map((p) => ({ x: p.lon * kx, y: -p.lat * ky }));
  const xs = xy.map((p) => p.x), ys = xy.map((p) => p.y);
  const minX = Math.min(...xs), maxX = Math.max(...xs), minY = Math.min(...ys), maxY = Math.max(...ys);
  const spanX = Math.max(maxX - minX, 1), spanY = Math.max(maxY - minY, 1);

  const W = Math.max(width, 240);
  const pad = 28;
  const H = Math.round(Math.min(Math.max(W * 0.5, 160), 240));
  const k = Math.min((W - pad * 2) / spanX, (H - pad * 2) / spanY);
  const offX = (W - spanX * k) / 2, offY = (H - spanY * k) / 2;
  const sc = xy.map((p) => ({ x: offX + (p.x - minX) * k, y: offY + (p.y - minY) * k }));
  const d = sc.map((p, i) => `${i ? 'L' : 'M'}${p.x.toFixed(1)} ${p.y.toFixed(1)}`).join(' ');
  const s = sc[0], e = sc[sc.length - 1];
  const exact = !!row.path;

  return (
    <div className="ol-path">
      <div ref={boxRef} className="ol-path__box">
        <svg width={W} height={H} viewBox={`0 0 ${W} ${H}`} role="img"
          aria-label={`Схема пути: от «${nodeName(a)}» до «${nodeName(b)}»${row.distance != null ? `, ${fmtM(row.distance)}` : ''}`}>
          <line className="ol-path__straight" x1={s.x} y1={s.y} x2={e.x} y2={e.y} />
          {exact && <path className="ol-path__line" d={d} fill="none" />}
          <circle className="ol-path__dot" cx={s.x} cy={s.y} r="11" />
          <circle className="ol-path__dot" cx={e.x} cy={e.y} r="11" />
          <text className="ol-path__tag" x={s.x} y={s.y} dy="5" textAnchor="middle">А</text>
          <text className="ol-path__tag" x={e.x} y={e.y} dy="5" textAnchor="middle">Б</text>
        </svg>
      </div>
      <dl className="ol-path__legend">
        <div><dt>А</dt><dd>{nodeName(a)}, {nodeWhere(a)}</dd></div>
        <div><dt>Б</dt><dd>{nodeName(b)}, {nodeWhere(b)}</dd></div>
      </dl>
      <p className="ol-path__facts">
        <span>{exact && <span className="ol-path__key ol-path__key--walk" aria-hidden="true" />}<span>Пешком: <b>{row.distance != null ? fmtM(row.distance) : '—'}</b>{fmtMin(row.durationS) ? `, ${fmtMin(row.durationS)}` : ''}</span></span>
        {row.straight != null && <span><span className="ol-path__key ol-path__key--straight" aria-hidden="true" /><span>Напрямик: <b>{fmtM(row.straight)}</b></span></span>}
      </p>
      {!exact && (
        <p className="pn-muted">Точки маршрута сервер пока не передаёт, поэтому показана только прямая между выходами. Расстояние пешком при этом настоящее.</p>
      )}
      <p className="pn-muted">Схема без карты, масштаб подобран по ширине.</p>
    </div>
  );
}

// ── Строка пары ──────────────────────────────────────────────────────────────

interface RowProps {
  row: Row;
  busy: boolean;
  error: string | null;
  editing: boolean;
  expanded: boolean;
  onEdit: () => void;
  onCancelEdit: () => void;
  onSave: (distance: number, durationMin: number | null) => void;
  onToggleBlocked: () => void;
  onRevert: () => void;
  onTogglePath: () => void;
}

function SourceBadge({ source }: { source: OutdoorSource | null }) {
  if (source === 'ors') return <Badge tone="accent" icon={<IconRoute />}>Карты (ORS)</Badge>;
  if (source === 'manual') return <Badge tone="neutral" icon={<IconEdit />}>Вручную</Badge>;
  return <Badge tone="warning" icon={<IconWarning />}>Не задано</Badge>;
}

function End({ node }: { node: OutdoorNode }) {
  return (
    <div className="ol-end">
      <span className="ol-end__name">{nodeName(node)}</span>
      <span className="ol-end__where">{nodeWhere(node)}</span>
    </div>
  );
}

function PairRow({ row, busy, error, editing, expanded, onEdit, onCancelEdit, onSave, onToggleBlocked, onRevert, onTogglePath }: RowProps) {
  const [dist, setDist] = useState('');
  const [mins, setMins] = useState('');
  const [fieldError, setFieldError] = useState<string | undefined>();
  const distRef = useRef<HTMLInputElement>(null);
  const formRef = useRef<HTMLFormElement>(null);

  useEffect(() => {
    if (!editing) return;
    setDist(row.distance != null ? String(Math.round(row.distance)) : '');
    setMins(row.durationS != null ? String(Math.max(1, Math.round(row.durationS / 60))) : '');
    setFieldError(undefined);
    distRef.current?.focus({ preventScroll: true });
    formRef.current?.scrollIntoView({ block: 'nearest' });
  }, [editing]); // eslint-disable-line react-hooks/exhaustive-deps

  const submit = (ev: React.FormEvent) => {
    ev.preventDefault();
    const m = parseFloat(dist.replace(',', '.'));
    if (!(m > 0)) { setFieldError('Введите расстояние больше нуля, например 450'); return; }
    let t: number | null = null;
    if (mins.trim() !== '') {
      t = parseFloat(mins.replace(',', '.'));
      if (!(t >= 0)) { setFieldError('Время — число минут, не меньше нуля'); return; }
    }
    setFieldError(undefined);
    onSave(m, t);
  };

  const ratio = detourOf(row);
  const detour = ratio != null && ratio > DETOUR_WARN;
  const time = fmtMin(row.durationS);
  const canRevert = row.zone === 'outside' && row.source === 'manual' && row.linkId != null;

  return (
    <li className={`ol-row${row.blocked ? ' is-blocked' : ''}`} aria-label={rowTitle(row)}>
      <div className="ol-ends">
        <End node={row.from} />
        <span className="ol-ends__arrow" aria-hidden="true"><IconChevronRight size={20} /></span>
        <End node={row.to} />
      </div>

      <div className="ol-meta">
        {row.distance != null ? (
          <span className="ol-meta__dist">{fmtM(row.distance)}<span className="ol-meta__time">{time ? ` · ${time}` : ' · время не задано'}</span></span>
        ) : (
          <span className="ol-meta__dist ol-meta__dist--none">{row.needsManual ? 'Расстояние нужно задать' : 'Расстояние не посчитано'}</span>
        )}
        <SourceBadge source={row.source} />
        {row.blocked && <Badge tone="danger" icon={<IconWarning />}>Закрыто</Badge>}
        {ratio != null && !detour && <span className="ol-meta__detour">Обход {fmtRatio(ratio)} к прямой</span>}
      </div>

      {detour && ratio != null && (
        <p className="ol-warn" role="note">
          <IconWarning size={18} />
          <span><b>Большой обход — проверьте.</b> Пешком {fmtM(row.distance as number)} при {fmtM(row.straight as number)} напрямик ({fmtRatio(ratio)}). Возможно, путь построен неверно или проход закрыт.</span>
        </p>
      )}
      {row.noGps && row.zone === 'outside' && (
        <p className="pn-muted ol-note">У одного из выходов нет GPS, поэтому карты эту пару не посчитают. Задайте расстояние вручную или укажите координаты выхода.</p>
      )}
      {error && <Alert tone="danger">{error}</Alert>}

      {editing ? (
        <form ref={formRef} className="ol-edit" onSubmit={submit} noValidate>
          <div className="ol-edit__fields">
            <NumberField ref={distRef} label="Расстояние" unit="м" min={1} step="any" value={dist}
              onChange={(e) => setDist(e.target.value)} error={fieldError} required />
            <NumberField label="Время пешком (необязательно)" unit="мин" min={0} step="any" value={mins}
              onChange={(e) => setMins(e.target.value)} />
          </div>
          <p className="pn-muted">Значение станет ручным: пересчёт через карты его не заменит.</p>
          <div className="ol-actions">
            <Button type="submit" variant="primary" loading={busy}>Сохранить расстояние</Button>
            <Button variant="ghost" onClick={onCancelEdit} disabled={busy}>Отмена</Button>
          </div>
        </form>
      ) : (
        <div className="ol-actions">
          <Button variant="secondary" iconLeft={<IconEdit />} onClick={onEdit} disabled={busy}>
            {row.distance == null ? 'Задать расстояние' : 'Изменить расстояние'}
          </Button>
          {row.linkId != null && (
            <Button variant="ghost" onClick={onToggleBlocked} loading={busy} disabled={busy}>
              {row.blocked ? 'Открыть проход' : 'Закрыть проход'}
            </Button>
          )}
          {canRevert && (
            <Button variant="ghost" iconLeft={<IconTrash />} onClick={onRevert} disabled={busy}>Вернуть автоматический расчёт</Button>
          )}
          {row.linkId != null && (
            <Button variant="ghost" iconLeft={expanded ? <IconChevronUp /> : <IconChevronDown />} aria-expanded={expanded} onClick={onTogglePath}>
              {expanded ? 'Скрыть путь' : 'Показать путь'}
            </Button>
          )}
        </div>
      )}

      {expanded && <PathPreview row={row} />}
    </li>
  );
}

// ── Панель ───────────────────────────────────────────────────────────────────

type Notice =
  | { kind: 'summary'; summary: RecomputeSummary }
  | { kind: 'timeout' }
  | { kind: 'error'; title: string; text: string; retry?: boolean }
  | { kind: 'reverted'; row: Row };

type Confirm = { kind: 'recompute' } | { kind: 'revert'; row: Row } | null;

export const OutdoorLinksPanel: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [pairs, setPairs] = useState<OutdoorPair[]>([]);
  const [links, setLinks] = useState<OutdoorLink[]>([]);
  const [loading, setLoading] = useState(true);
  const [loadError, setLoadError] = useState<string | null>(null);

  const [filter, setFilter] = useState<Filter>('all');
  const [query, setQuery] = useState('');
  const [editing, setEditing] = useState<string | null>(null);
  const [expanded, setExpanded] = useState<string | null>(null);
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [rowErrors, setRowErrors] = useState<Record<string, string>>({});

  const [confirm, setConfirm] = useState<Confirm>(null);
  const [confirmBusy, setConfirmBusy] = useState(false);
  const [recomputing, setRecomputing] = useState(false);
  const [notice, setNotice] = useState<Notice | null>(null);

  const load = useCallback(async (silent = false) => {
    if (!silent) setLoading(true);
    setLoadError(null);
    try {
      const [p, l] = await Promise.all([getOutdoorPairs(), getOutdoorLinks()]);
      setPairs(p);
      setLinks(l);
    } catch (ex) {
      setLoadError(describe(ex, 'Не удалось загрузить список'));
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => { load(); }, [load]);

  const rows = useMemo(() => buildRows(pairs, links), [pairs, links]);

  const stats = useMemo(() => ({
    total: rows.length,
    done: rows.filter((r) => r.distance != null).length,
    needManual: rows.filter((r) => r.needsManual).length,
    pending: rows.filter((r) => r.zone === 'outside' && r.distance == null).length,
  }), [rows]);

  const counts = useMemo(() => Object.fromEntries(FILTERS.map((f) => [f.value, rows.filter(f.test).length])) as Record<Filter, number>, [rows]);

  const visible = useMemo(() => {
    const test = FILTERS.find((f) => f.value === filter)!.test;
    const q = query.trim().toLowerCase();
    return rows.filter((r) => {
      if (!test(r)) return false;
      if (!q) return true;
      return [r.from, r.to].some((n) => `${nodeName(n)} ${n.structure_name} ${n.building_name}`.toLowerCase().includes(q));
    });
  }, [rows, filter, query]);

  const groups = [
    { zone: 'outside' as const, title: 'Наружные выходы', note: 'Расстояние считают карты (OpenRouteService), его можно поправить вручную.' },
    { zone: 'inside' as const, title: 'Внутренние выходы (вручную)', note: 'Выходы во двор: карты тут не помогут, расстояние вводится вручную.' },
  ].map((g) => ({ ...g, rows: visible.filter((r) => r.zone === g.zone) }));

  const nameOfNode = (id: number) => {
    for (const r of rows) {
      if (r.from.node_id === id) return nodeName(r.from);
      if (r.to.node_id === id) return nodeName(r.to);
    }
    return `выход №${id}`;
  };

  const setRowError = (key: string, msg: string | null) =>
    setRowErrors((prev) => {
      const next = { ...prev };
      if (msg) next[key] = msg; else delete next[key];
      return next;
    });

  // ── Действия ──
  const saveManual = async (row: Row, distance: number, durationMin: number | null) => {
    setBusyKey(row.key);
    setRowError(row.key, null);
    try {
      if (row.linkId != null && durationMin == null) {
        await patchOutdoorLink(row.linkId, { distance_m: distance });
      } else {
        await createManualOutdoorLink(row.from.node_id, row.to.node_id, distance, durationMin != null ? durationMin * 60 : null);
      }
      setEditing(null);
      await load(true);
    } catch (ex) {
      setRowError(row.key, describe(ex, 'Не удалось сохранить расстояние'));
    } finally {
      setBusyKey(null);
    }
  };

  const toggleBlocked = async (row: Row) => {
    if (row.linkId == null) return;
    setBusyKey(row.key);
    setRowError(row.key, null);
    try {
      await patchOutdoorLink(row.linkId, { blocked: !row.blocked });
      await load(true);
    } catch (ex) {
      setRowError(row.key, describe(ex, row.blocked ? 'Не удалось открыть проход' : 'Не удалось закрыть проход'));
    } finally {
      setBusyKey(null);
    }
  };

  const revert = async (row: Row) => {
    if (row.linkId == null) return;
    setConfirmBusy(true);
    try {
      await deleteOutdoorLink(row.linkId);
      setConfirm(null);
      setExpanded((k) => (k === row.key ? null : k));
      setNotice({ kind: 'reverted', row });
      await load(true);
    } catch (ex) {
      setConfirm(null);
      setRowError(row.key, describe(ex, 'Не удалось вернуть автоматический расчёт'));
    } finally {
      setConfirmBusy(false);
    }
  };

  const recompute = async (only?: Row) => {
    setConfirm(null);
    setNotice(null);
    setRecomputing(true);
    try {
      const summary = await recomputeOutdoorLinks(only ? [[only.from.node_id, only.to.node_id]] : undefined);
      setNotice({ kind: 'summary', summary });
      await load(true);
    } catch (ex) {
      if (ex instanceof OutdoorApiError && ex.status === 503) {
        setNotice({
          kind: 'error', title: 'Автоматический расчёт недоступен',
          text: 'На сервере не задан ключ OpenRouteService (ORS_API_KEY). Обратитесь к администратору сервера. Расстояния можно вводить вручную.',
        });
      } else if (ex instanceof OutdoorApiError && ex.isTimeout) {
        setNotice({ kind: 'timeout' });
      } else {
        setNotice({ kind: 'error', title: 'Не удалось пересчитать', text: describe(ex, 'Попробуйте ещё раз'), retry: true });
      }
    } finally {
      setRecomputing(false);
    }
  };

  // ── Подтверждения (как в CrossFloorPanel: заменяют основной диалог) ──
  if (confirm?.kind === 'recompute') {
    return (
      <Dialog
        key="confirm-recompute" open onClose={() => setConfirm(null)} title="Пересчитать наружные расстояния?" size="sm"
        footer={
          <>
            <Button variant="ghost" data-autofocus onClick={() => setConfirm(null)}>Не пересчитывать</Button>
            <Button variant="primary" iconLeft={<IconRoute size={18} />} onClick={() => recompute()}>Да, пересчитать</Button>
          </>
        }
      >
        <p>Расстояния между наружными выходами будут запрошены у карт OpenStreetMap. Это может занять около двух секунд на каждую пару.</p>
        <p><b>Ручные значения не затираются.</b> Уже посчитанные пары остаются как есть.</p>
      </Dialog>
    );
  }
  if (confirm?.kind === 'revert') {
    const r = confirm.row;
    return (
      <Dialog
        key="confirm-revert" open onClose={() => !confirmBusy && setConfirm(null)} title="Вернуть автоматический расчёт?" size="sm"
        footer={
          <>
            <Button variant="ghost" data-autofocus onClick={() => setConfirm(null)} disabled={confirmBusy}>Оставить ручное</Button>
            <Button variant="danger" solid iconLeft={<IconTrash size={18} />} onClick={() => revert(r)} loading={confirmBusy}>Да, вернуть</Button>
          </>
        }
      >
        <p>Ручное значение{r.distance != null ? ` (${fmtM(r.distance)})` : ''} для пары <b>{rowTitle(r)}</b> будет удалено.</p>
        <p className="pn-muted">Расстояние от карт появится после пересчёта: потом нажмите «Пересчитать наружные» или «Пересчитать эту пару».</p>
      </Dialog>
    );
  }

  const failedPairs = (s: RecomputeSummary) => s.errors.map((e) => `${nameOfNode(e.from_node_id)} → ${nameOfNode(e.to_node_id)}: ${safeText(e.error)}`);

  return (
    <Dialog
      key="main" open onClose={onClose} title="Уличные переходы" size="lg"
      footer={<Button variant="subtle" onClick={onClose}>Закрыть</Button>}
    >
      <p className="pn-lead">
        Расстояния между выходами для маршрутов по улице. Наружные считаются автоматически по картам OpenStreetMap,
        внутренние (во дворе) задаются вручную.
      </p>

      {!loading && !loadError && rows.length > 0 && (
        <dl className="ol-stats">
          <div><dd>{stats.total}</dd><dt>Всего пар</dt></div>
          <div><dd>{stats.done}</dd><dt>Расстояние есть</dt></div>
          <div className={stats.pending ? 'is-attn' : ''}><dd>{stats.pending}</dd><dt>Ждут расчёта</dt></div>
          <div className={stats.needManual ? 'is-attn' : ''}><dd>{stats.needManual}</dd><dt>Нужно задать вручную</dt></div>
        </dl>
      )}

      <div className="ol-recompute">
        <Button variant="subtle" iconLeft={<IconRoute />} loading={recomputing} disabled={recomputing || loading || !!loadError}
          onClick={() => setConfirm({ kind: 'recompute' })}>
          Пересчитать наружные (ORS)
        </Button>
        <span className="pn-muted" role="status">
          {recomputing ? 'Идёт расчёт через карты, это может занять минуту. Окно не закрывайте.' : 'Ручные значения не затираются.'}
        </span>
      </div>

      {notice?.kind === 'summary' && (
        <Alert tone={notice.summary.errors.length ? 'warning' : 'success'} title="Пересчёт завершён" onClose={() => setNotice(null)}>
          <ul className="ol-summary">
            <li>Посчитано: <b>{notice.summary.computed}</b></li>
            <li>Пропущено (уже есть или введено вручную): <b>{notice.summary.skipped}</b></li>
            {notice.summary.manual_only > 0 && <li>Внутренние пары — только вручную: <b>{notice.summary.manual_only}</b></li>}
            <li>Ошибок: <b>{notice.summary.errors.length}</b></li>
          </ul>
          {notice.summary.errors.length > 0 && (
            <p className="ol-summary__title">Не удалось посчитать:</p>
          )}
          {notice.summary.errors.length > 0 && (
            <ul className="ol-summary ol-summary--errors">{failedPairs(notice.summary).map((t) => <li key={t}>{t}</li>)}</ul>
          )}
        </Alert>
      )}
      {notice?.kind === 'timeout' && (
        <Alert tone="warning" title="Не удалось дождаться ответа" onClose={() => setNotice(null)}
          actions={
            <>
              <Button variant="secondary" onClick={() => { setNotice(null); load(); }}>Обновить список</Button>
              <Button variant="ghost" onClick={() => recompute()}>Повторить пересчёт</Button>
            </>
          }>
          Часть пар могла посчитаться — обновите список. Уже посчитанные пары при повторе пропускаются.
        </Alert>
      )}
      {notice?.kind === 'error' && (
        <Alert tone="danger" title={notice.title} onClose={() => setNotice(null)}
          actions={notice.retry ? <Button variant="secondary" onClick={() => recompute()}>Повторить</Button> : undefined}>
          {notice.text}
        </Alert>
      )}
      {notice?.kind === 'reverted' && (
        <Alert tone="info" title="Ручное значение удалено" onClose={() => setNotice(null)}
          actions={<Button variant="secondary" iconLeft={<IconRoute size={18} />} onClick={() => recompute(notice.row)}>Пересчитать эту пару</Button>}>
          Пара «{rowTitle(notice.row)}» снова без расстояния. Пересчитайте её, чтобы получить расстояние от карт.
        </Alert>
      )}

      <p className="ol-hint"><IconInfo size={18} /><span>Выходы без GPS не участвуют в автоматическом расчёте; внутренним выходам GPS не нужен.</span></p>

      {loading && (
        <div className="ol-skeleton" role="status" aria-label="Загружаем пары выходов">
          {[0, 1, 2, 3].map((i) => (
            <div key={i} className="ol-skeleton__row">
              <Skeleton height={18} width="70%" />
              <Skeleton height={16} width="40%" />
              <Skeleton height={36} width={180} radius="var(--radius-sm)" />
            </div>
          ))}
        </div>
      )}

      {!loading && loadError && (
        <Alert tone="danger" title="Не удалось загрузить уличные переходы" actions={<Button variant="primary" onClick={() => load()}>Повторить</Button>}>
          {loadError}
        </Alert>
      )}

      {!loading && !loadError && rows.length === 0 && (
        <EmptyState
          icon={<IconLink size={24} />}
          title="Пар выходов с GPS пока нет"
          description="Пары появляются, когда на планах разных строений есть выходы одного класса. Добавьте выходы и, для наружных, их GPS-координаты."
        />
      )}

      {!loading && !loadError && rows.length > 0 && (
        <>
          <div className="ol-filters">
            <TextField label="Поиск по названию" type="search" placeholder="Строение, выход, здание" value={query}
              onChange={(e) => setQuery(e.target.value)} wrapperClassName="ol-filters__search" autoComplete="off" />
            <div className="ol-filters__chips" role="group" aria-label="Фильтр пар">
              {FILTERS.map((f) => (
                <Chip key={f.value} selected={filter === f.value} onClick={() => setFilter(f.value)}>
                  {f.label} · {counts[f.value]}
                </Chip>
              ))}
            </div>
          </div>

          {visible.length === 0 ? (
            <EmptyState
              icon={<IconSearch size={24} />}
              title="Ничего не найдено"
              description="Измените запрос или покажите все пары."
              action={<Button variant="secondary" onClick={() => { setQuery(''); setFilter('all'); }}>Показать все пары</Button>}
            />
          ) : (
            groups.filter((g) => g.rows.length > 0).map((g) => (
              <section key={g.zone} className="ol-group" aria-labelledby={`ol-g-${g.zone}`}>
                <header className="ol-group__head">
                  <h3 id={`ol-g-${g.zone}`} className="ol-group__title">{g.title}</h3>
                  <Badge>{g.rows.length}</Badge>
                </header>
                <p className="pn-muted">{g.note}</p>
                <ul className="ol-list">
                  {g.rows.map((r) => (
                    <PairRow
                      key={r.key}
                      row={r}
                      busy={busyKey === r.key}
                      error={rowErrors[r.key] ?? null}
                      editing={editing === r.key}
                      expanded={expanded === r.key}
                      onEdit={() => { setEditing(r.key); setRowError(r.key, null); }}
                      onCancelEdit={() => setEditing(null)}
                      onSave={(d, t) => saveManual(r, d, t)}
                      onToggleBlocked={() => toggleBlocked(r)}
                      onRevert={() => setConfirm({ kind: 'revert', row: r })}
                      onTogglePath={() => setExpanded((k) => (k === r.key ? null : r.key))}
                    />
                  ))}
                </ul>
              </section>
            ))
          )}
        </>
      )}
    </Dialog>
  );
};

/** Понятный текст ошибки запроса. */
function describe(ex: unknown, fallback: string): string {
  if (ex instanceof OutdoorApiError) {
    if (ex.status === 0) return `${fallback}: нет связи с сервером. Проверьте подключение и повторите.`;
    if (ex.status === 401 || ex.status === 403) return `${fallback}: нет доступа. Войдите заново.`;
    return ex.detail ? `${fallback}: ${safeText(ex.detail)}` : `${fallback} (код ${ex.status}).`;
  }
  return fallback;
}

export default OutdoorLinksPanel;
