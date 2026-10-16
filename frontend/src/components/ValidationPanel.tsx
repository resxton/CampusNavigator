import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { Point, Polygon } from '../types';
import { Shaft } from '../api';
import { Alert, Badge, Button, IconCheckCircle, IconError, IconEye, IconInfo, IconWarning, NODE_TYPE_LABEL, NodeTypeKey, Skeleton } from '../ui';
import { getPlanValidation, ServerIssue, ServerReport, ServerSeverity, severityWord, summaryText } from './apiValidation';
import { FloatPanel } from './panelParts';
import './panels.css';

type Severity = 'error' | 'warn';

interface Issue {
  id: string;                       // stable key for React
  severity: Severity;
  message: string;
  hint?: string;                    // how to fix it
  target?: { x: number; y: number }; // canvas focus point
}

function polygonCentroid(p: Polygon): { x: number; y: number } | undefined {
  if (p.points.length === 0) return undefined;
  const x = p.points.reduce((s, pt) => s + pt.x, 0) / p.points.length;
  const y = p.points.reduce((s, pt) => s + pt.y, 0) / p.points.length;
  return { x, y };
}

function runValidation(
  points: Point[],
  connections: { from_id: string; to_id: string }[],
  polygons: Polygon[],
  shafts: Shaft[] | null = null,
  planId: number | null = null,
): Issue[] {
  const issues: Issue[] = [];

  // 1. Polygons with no entry node
  polygons.forEach((poly, idx) => {
    if (poly.points.length === 0) return; // virtual passage polygon — skip
    if (!poly.nav_node_client_ids || poly.nav_node_client_ids.length === 0) {
      issues.push({
        id: `poly-no-entry-${idx}`,
        severity: 'warn',
        message: `Помещение «${poly.name || `№${idx + 1}`}» без входа`,
        hint: 'Без входа маршрут до этого помещения построить нельзя. Откройте помещение и укажите точку входа.',
        target: polygonCentroid(poly),
      });
    }
  });

  // 2. Polygons referencing non-existent entry node id
  polygons.forEach((poly, idx) => {
    const missing = (poly.nav_node_client_ids ?? []).filter(
      id => !points.some(p => p.id === id),
    );
    if (missing.length) {
      issues.push({
        id: `poly-broken-entry-${idx}`,
        severity: 'error',
        message: `Помещение «${poly.name || `№${idx + 1}`}» ссылается на удалённые точки (${missing.length})`,
        hint: 'Точки входа были удалены. Откройте помещение и выберите вход заново.',
        target: polygonCentroid(poly),
      });
    }
  });

  // 3. nav-nodes that don't participate in any edge
  const connectedIds = new Set<string>();
  for (const c of connections) {
    connectedIds.add(c.from_id);
    connectedIds.add(c.to_id);
  }
  points.forEach(pt => {
    if (pt.node_type === 'passage') return; // passage uses virtual cross-floor edges
    if (!connectedIds.has(pt.id)) {
      issues.push({
        id: `node-isolated-${pt.id}`,
        severity: 'warn',
        message: `Точка «${pt.name || NODE_TYPE_LABEL[pt.node_type as NodeTypeKey] || pt.node_type}» ни с чем не соединена`,
        hint: 'Соедините её линией с соседней точкой или удалите, если она не нужна.',
        target: { x: pt.x, y: pt.y },
      });
    }
  });

  // 4. exit nodes without GPS coordinates
  points.forEach(pt => {
    if (pt.node_type !== 'exit') return;
    if (pt.lat == null || pt.lon == null) {
      issues.push({
        id: `exit-no-gps-${pt.id}`,
        severity: 'warn',
        message: `У выхода «${pt.name || 'без названия'}» нет координат GPS`,
        hint: 'Откройте точку выхода и укажите широту и долготу — они нужны для уличной навигации.',
        target: { x: pt.x, y: pt.y },
      });
    }
  });

  // 5. duplicate node names within same type on this plan
  // Skip if all duplicates are entry nodes of the same polygon (multi-entrance room).
  const nodeIdToPolygons = new Map<string, Set<number>>();
  polygons.forEach((poly, idx) => {
    for (const nid of poly.nav_node_client_ids ?? []) {
      const set = nodeIdToPolygons.get(nid) ?? new Set();
      set.add(idx);
      nodeIdToPolygons.set(nid, set);
    }
  });

  const nameKey = (p: Point) => `${p.node_type}::${(p.name || '').trim().toLowerCase()}`;
  const nameCounts = new Map<string, Point[]>();
  for (const pt of points) {
    if (!pt.name?.trim()) continue;
    const k = nameKey(pt);
    const arr = nameCounts.get(k) ?? [];
    arr.push(pt);
    nameCounts.set(k, arr);
  }
  nameCounts.forEach((pts, key) => {
    if (pts.length <= 1) return;
    // All bound to the same polygon? Then it's an expected multi-entrance setup.
    const polySetsPerNode = pts.map(p => nodeIdToPolygons.get(p.id) ?? new Set<number>());
    const shared = polySetsPerNode.reduce<Set<number> | null>(
      (acc, s) => acc === null ? new Set(s) : new Set([...acc].filter(x => s.has(x))),
      null,
    );
    if (shared && shared.size > 0) return;

    const [type] = key.split('::');
    issues.push({
      id: `dup-name-${key}`,
      severity: 'warn',
      message: `Название «${pts[0].name}» повторяется ${pts.length} раз (${(NODE_TYPE_LABEL[type as NodeTypeKey] ?? type).toLowerCase()})`,
        hint: 'Одинаковые названия мешают поиску. Дайте точкам разные имена.',
      target: { x: pts[0].x, y: pts[0].y },
    });
  });

  // 6. stairs/elevator without a shaft; shaft with a single node (only when shafts are loaded)
  if (shafts) {
    points.forEach(pt => {
      if ((pt.node_type !== 'stairs' && pt.node_type !== 'elevator') || pt.shaft_id != null) return;
      const label = NODE_TYPE_LABEL[pt.node_type as NodeTypeKey];
      issues.push({
        id: `no-shaft-${pt.id}`,
        severity: 'warn',
        message: `${label} «${pt.name || 'без названия'}» без шахты`,
        hint: 'Без шахты маршрут не сможет перейти по ней на другой этаж. Откройте точку и выберите или создайте шахту.',
        target: { x: pt.x, y: pt.y },
      });
    });

    const localByShaft = new Map<number, Point[]>();
    points.forEach(pt => {
      if (pt.shaft_id == null) return;
      localByShaft.set(pt.shaft_id, [...(localByShaft.get(pt.shaft_id) ?? []), pt]);
    });
    localByShaft.forEach((pts, shaftId) => {
      const shaft = shafts.find(sh => sh.id === shaftId);
      if (!shaft) return;
      // Узлы шахты на других планах берём с сервера; на этом плане — из редактора.
      const elsewhere = shaft.nodes.filter(n => n.plan_id !== planId).length;
      if (pts.length + elsewhere > 1) return;
      issues.push({
        id: `shaft-single-${shaftId}`,
        severity: 'warn',
        message: `У шахты «${shaft.name}» только одна точка — нет пары на другом этаже`,
        hint: 'Отметьте эту шахту у лестницы или лифта на соседнем этаже, иначе по ней нельзя перейти между этажами.',
        target: { x: pts[0].x, y: pts[0].y },
      });
    });
  }

  return issues;
}

interface Props {
  onClose: () => void;
  onFocus?: (target: { x: number; y: number }) => void;
}

function IssueGroup({ severity, issues, onFocus }: { severity: Severity; issues: Issue[]; onFocus?: Props['onFocus'] }) {
  if (issues.length === 0) return null;
  const isError = severity === 'error';
  const title = isError ? 'Ошибки — нужно исправить' : 'Предупреждения — стоит проверить';
  return (
    <section className="pn-group" aria-label={title}>
      <h3 className="pn-group-title">{title} ({issues.length})</h3>
      <ul className="pn-issues">
        {issues.map(issue => (
          <li key={issue.id} className={`pn-issue pn-issue--${severity}`}>
            <span className="pn-issue__icon" aria-hidden="true">{isError ? <IconError size={20} /> : <IconWarning size={20} />}</span>
            <div className="pn-issue__body">
              <span className="pn-issue__msg"><span className="pn-vh">{isError ? 'Ошибка: ' : 'Предупреждение: '}</span>{issue.message}</span>
              {issue.hint && <p className="pn-issue__hint">{issue.hint}</p>}
              {issue.target && onFocus && (
                <Button variant="subtle" iconLeft={<IconEye size={18} />} onClick={() => onFocus(issue.target!)}>Показать на плане</Button>
              )}
            </div>
          </li>
        ))}
      </ul>
    </section>
  );
}

const SERVER_GROUPS: { severity: ServerSeverity; title: string }[] = [
  { severity: 'error', title: 'Ошибки — нужно исправить' },
  { severity: 'warning', title: 'Предупреждения — стоит проверить' },
  { severity: 'info', title: 'Замечания — для сведения' },
];

function severityIcon(s: ServerSeverity) {
  return s === 'error' ? <IconError size={20} /> : s === 'warning' ? <IconWarning size={20} /> : <IconInfo size={20} />;
}

/** Точка фокуса серверной проблемы: свои x/y, иначе первый узел из `node_ids`, найденный среди точек плана. */
function serverTarget(issue: ServerIssue, points: Point[]): { x: number; y: number } | undefined {
  if (issue.x != null && issue.y != null) return { x: issue.x, y: issue.y };
  for (const nid of issue.node_ids) {
    const pt = points.find(p => p.id === String(nid));
    if (pt) return { x: pt.x, y: pt.y };
  }
  return undefined;
}

type ServerState =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; report: ServerReport };

function ServerSection({ planId, points, onFocus }: { planId: number | null; points: Point[]; onFocus?: Props['onFocus'] }) {
  const dbObjects = useEditorStore(s => s.dbObjects);   // новая ссылка после каждой загрузки/сохранения графа
  const [state, setState] = useState<ServerState>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    if (planId == null) return;
    let alive = true;
    setState(prev => (prev.kind === 'ready' ? prev : { kind: 'loading' }));
    getPlanValidation(planId).then(
      report => { if (alive) setState({ kind: 'ready', report }); },
      (err: Error) => { if (alive) setState({ kind: 'error', message: err.message }); },
    );
    return () => { alive = false; };
  }, [planId, dbObjects, attempt]);

  const retry = useCallback(() => { setState({ kind: 'loading' }); setAttempt(a => a + 1); }, []);

  return (
    <section className="pn-server" aria-labelledby="pn-server-title" aria-busy={state.kind === 'loading'}>
      <h3 id="pn-server-title" className="pn-server__title">Проверка на сервере</h3>
      {state.kind === 'loading' && (
        <div className="pn-server__skeleton" role="status" aria-label="Загружаем проверку на сервере">
          <Skeleton width="70%" height={18} />
          {[0, 1, 2].map(i => (
            <div key={i} className="pn-server__skeleton-row"><Skeleton width="90%" height={16} /><Skeleton width="60%" height={14} /></div>
          ))}
        </div>
      )}
      {state.kind === 'error' && (
        <Alert tone="danger" title="Не удалось получить проверку с сервера" actions={<Button variant="secondary" onClick={retry}>Повторить</Button>}>
          {state.message}. Проверки на этой странице работают, редактор можно использовать как обычно.
        </Alert>
      )}
      {state.kind === 'ready' && (
        state.report.issues.length === 0 ? (
          <p className="pn-ok" role="status"><IconCheckCircle size={22} />Серверных проблем не найдено</p>
        ) : (
          <>
            <p className="pn-server__sum" aria-live="polite">{summaryText(state.report.summary)}</p>
            {SERVER_GROUPS.map(g => {
              const list = state.report.issues.filter(i => i.severity === g.severity);
              if (list.length === 0) return null;
              return (
                <section key={g.severity} className="pn-group" aria-label={g.title}>
                  <h4 className="pn-group-title">{g.title} ({list.length})</h4>
                  <ul className="pn-issues">
                    {list.map((issue, idx) => {
                      const target = serverTarget(issue, points);
                      return (
                        <li key={`${issue.code}-${idx}`} className={`pn-issue pn-issue--${g.severity === 'warning' ? 'warn' : g.severity}`}>
                          <span className="pn-issue__icon" aria-hidden="true">{severityIcon(g.severity)}</span>
                          <div className="pn-issue__body">
                            <span className="pn-issue__msg"><span className="pn-vh">{severityWord(g.severity)}: </span>{issue.message}</span>
                            {issue.hint && <p className="pn-issue__hint"><b>Как исправить.</b> {issue.hint}</p>}
                            {target && onFocus && (
                              <Button variant="subtle" iconLeft={<IconEye size={18} />} onClick={() => onFocus(target)}>Показать на плане</Button>
                            )}
                          </div>
                        </li>
                      );
                    })}
                  </ul>
                </section>
              );
            })}
          </>
        )
      )}
    </section>
  );
}

export const ValidationPanel: React.FC<Props> = ({ onClose, onFocus }) => {
  const { points, connections, polygons, shafts, planId } = useEditorStore();

  const issues = useMemo(
    () => runValidation(points, connections, polygons, shafts, planId),
    [points, connections, polygons, shafts, planId],
  );

  const errorIssues = issues.filter(i => i.severity === 'error');
  const warnIssues  = issues.filter(i => i.severity === 'warn');

  return (
    <FloatPanel title="Проверка плана" onClose={onClose}>
      <section className="pn-server" aria-label="Проверка редактора">
        <h3 className="pn-server__title">Проверка в редакторе</h3>
        {issues.length === 0 ? (
          <p className="pn-ok" role="status"><IconCheckCircle size={22} />Проблем не найдено: у помещений есть входы, а все точки соединены.</p>
        ) : (
          <>
            <div className="pn-row" aria-live="polite">
              <Badge tone={errorIssues.length ? 'danger' : 'neutral'} icon={<IconError size={14} />}>Ошибок: {errorIssues.length}</Badge>
              <Badge tone={warnIssues.length ? 'warning' : 'neutral'} icon={<IconWarning size={14} />}>Предупреждений: {warnIssues.length}</Badge>
            </div>
            <IssueGroup severity="error" issues={errorIssues} onFocus={onFocus} />
            <IssueGroup severity="warn" issues={warnIssues} onFocus={onFocus} />
          </>
        )}
      </section>
      <ServerSection planId={planId} points={points} onFocus={onFocus} />
    </FloatPanel>
  );
};

export function countValidationIssues(
  points: Point[],
  connections: { from_id: string; to_id: string }[],
  polygons: Polygon[],
  shafts?: Shaft[] | null,
): number {
  const { shafts: loaded, planId } = useEditorStore.getState();
  return runValidation(points, connections, polygons, shafts ?? loaded, planId).length;
}
