import React, { useCallback, useEffect, useMemo, useState } from 'react';
import {
  Alert, Badge, Button, Chip, Dialog, EmptyState, IconCheckCircle, IconError, IconInfo, IconSearch,
  IconWarning, Select, Skeleton, TextField, Tone,
} from '../ui';
import {
  getCampusValidation, plural, ServerIssue, ServerReport, ServerSeverity, severityWord,
} from './apiValidation';
import './datacheck.css';

type Filter = 'all' | ServerSeverity;

const FILTERS: { value: Filter; label: string }[] = [
  { value: 'all', label: 'Все' },
  { value: 'error', label: 'Ошибки' },
  { value: 'warning', label: 'Предупреждения' },
  { value: 'info', label: 'Замечания' },
];

const TONE: Record<ServerSeverity, Tone> = { error: 'danger', warning: 'warning', info: 'accent' };

function sevIcon(s: ServerSeverity, size = 14) {
  return s === 'error' ? <IconError size={size} /> : s === 'warning' ? <IconWarning size={size} /> : <IconInfo size={size} />;
}

interface FloorGroup { key: string; floorId: number | null; title: string; issues: ServerIssue[] }
interface BuildingGroup { key: string; title: string; floors: FloorGroup[]; count: number }

/** Строение → этаж; порядок групп — по первому появлению (сервер уже отсортировал по серьёзности). */
function groupIssues(issues: ServerIssue[]): BuildingGroup[] {
  const buildings = new Map<string, BuildingGroup>();
  for (const issue of issues) {
    const name = [issue.building_name, issue.structure_name && issue.structure_name !== issue.building_name ? issue.structure_name : null]
      .filter(Boolean).join(' · ');
    const bKey = name || '—';
    let b = buildings.get(bKey);
    if (!b) { b = { key: bKey, title: name || 'Без привязки к строению', floors: [], count: 0 }; buildings.set(bKey, b); }
    const fKey = issue.floor_id != null ? `f${issue.floor_id}` : issue.floor_name ? `n${issue.floor_name}` : '—';
    let f = b.floors.find(x => x.key === fKey);
    if (!f) {
      f = { key: fKey, floorId: issue.floor_id, title: issue.floor_name || 'Без привязки к этажу', issues: [] };
      b.floors.push(f);
    }
    f.issues.push(issue);
    b.count += 1;
  }
  return [...buildings.values()];
}

function affected(issue: ServerIssue): string | null {
  const parts: string[] = [];
  const n = issue.node_ids.length, o = issue.object_ids.length;
  if (n > 0) parts.push(`${n} ${plural(n, 'узел', 'узла', 'узлов')}`);
  if (o > 0) parts.push(`${o} ${plural(o, 'помещение', 'помещения', 'помещений')}`);
  return parts.length ? `Затронуто: ${parts.join(', ')}` : null;
}

interface Props {
  open: boolean;
  onClose: () => void;
  /** Есть несохранённые правки на текущем плане: переход на другой этаж нужно подтвердить. */
  dirty: boolean;
}

type State =
  | { kind: 'loading' }
  | { kind: 'error'; message: string }
  | { kind: 'ready'; report: ServerReport };

export const DataCheckPanel: React.FC<Props> = ({ open, onClose, dirty }) => {
  const [state, setState] = useState<State>({ kind: 'loading' });
  const [attempt, setAttempt] = useState(0);
  const [filter, setFilter] = useState<Filter>('all');
  const [structure, setStructure] = useState('');
  const [query, setQuery] = useState('');

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setState(prev => (prev.kind === 'ready' ? prev : { kind: 'loading' }));
    getCampusValidation().then(
      report => { if (alive) setState({ kind: 'ready', report }); },
      (err: Error) => { if (alive) setState({ kind: 'error', message: err.message }); },
    );
    return () => { alive = false; };
  }, [open, attempt]);

  const refresh = useCallback(() => { setState({ kind: 'loading' }); setAttempt(a => a + 1); }, []);

  const report = state.kind === 'ready' ? state.report : null;

  const structures = useMemo(() => {
    const m = new Map<number, string>();
    for (const i of report?.issues ?? []) {
      if (i.structure_id != null) {
        const label = [i.building_name, i.structure_name && i.structure_name !== i.building_name ? i.structure_name : null].filter(Boolean).join(' · ');
        m.set(i.structure_id, label || `Строение №${i.structure_id}`);
      }
    }
    return [...m.entries()];
  }, [report]);

  const visible = useMemo(() => {
    const q = query.trim().toLowerCase();
    return (report?.issues ?? []).filter(i =>
      (filter === 'all' || i.severity === filter)
      && (!structure || String(i.structure_id) === structure)
      && (!q || `${i.message} ${i.hint ?? ''} ${i.floor_name ?? ''}`.toLowerCase().includes(q)));
  }, [report, filter, structure, query]);

  const groups = useMemo(() => groupIssues(visible), [visible]);

  const counts = useMemo(() => {
    const c = { all: 0, error: 0, warning: 0, info: 0 };
    for (const i of report?.issues ?? []) {
      if (structure && String(i.structure_id) !== structure) continue;
      c.all += 1; c[i.severity] += 1;
    }
    return c;
  }, [report, structure]);

  const openFloor = (floorId: number) => {
    if (dirty && !window.confirm('На текущем плане есть несохранённые изменения. Если открыть другой этаж, они будут потеряны. Продолжить?')) return;
    window.location.href = `?floor_id=${floorId}`;
  };

  const tile = (s: ServerSeverity, title: string, n: number) => (
    <div className={`dc-tile dc-tile--${s}`}>
      <dt>{sevIcon(s, 18)}{title}</dt>
      <dd>{n}</dd>
    </div>
  );

  const generated = report?.generated_at ? new Date(report.generated_at) : null;
  const generatedText = generated && !isNaN(generated.getTime())
    ? `Отчёт от ${generated.toLocaleString('ru-RU', { day: 'numeric', month: 'long', hour: '2-digit', minute: '2-digit' })}`
    : null;

  return (
    <Dialog
      open={open}
      onClose={onClose}
      size="lg"
      title="Проверка данных кампуса"
      footer={(
        <>
          <Button variant="secondary" onClick={refresh} loading={state.kind === 'loading'}>Обновить</Button>
          <Button variant="primary" onClick={onClose}>Закрыть</Button>
        </>
      )}
    >
      {state.kind === 'loading' && (
        <div className="dc-skeleton" role="status" aria-label="Загружаем отчёт">
          <div className="dc-tiles">{[0, 1, 2].map(i => <Skeleton key={i} height={64} radius={8} />)}</div>
          {[0, 1, 2, 3].map(i => (
            <div key={i} className="dc-skeleton__row"><Skeleton width="80%" height={18} /><Skeleton width="55%" height={14} /></div>
          ))}
        </div>
      )}

      {state.kind === 'error' && (
        <Alert tone="danger" title="Не удалось получить отчёт" actions={<Button variant="secondary" onClick={refresh}>Повторить</Button>}>
          {state.message}. Редактор остаётся рабочим — отчёт можно запросить позже.
        </Alert>
      )}

      {report && (
        <>
          <dl className="dc-tiles" aria-label="Сводка по уровням">
            {tile('error', 'Ошибки', report.summary.error)}
            {tile('warning', 'Предупреждения', report.summary.warning)}
            {tile('info', 'Замечания', report.summary.info)}
          </dl>
          {generatedText && <p className="pn-muted">{generatedText}</p>}

          {report.issues.length === 0 ? (
            <EmptyState
              icon={<IconCheckCircle size={48} color="var(--color-success)" />}
              title="Проблем в данных не найдено"
              description="Сервер проверил весь кампус и не нашёл ошибок, предупреждений и замечаний."
            />
          ) : (
            <>
              <div className="dc-filters">
                <div className="dc-filters__chips" role="group" aria-label="Уровень проблем">
                  {FILTERS.map(f => (
                    <Chip key={f.value} selected={filter === f.value} onClick={() => setFilter(f.value)}>
                      {f.label} · {counts[f.value]}
                    </Chip>
                  ))}
                </div>
                <div className="dc-filters__fields">
                  <Select label="Строение" value={structure} onChange={e => setStructure(e.target.value)}>
                    <option value="">Все строения</option>
                    {structures.map(([id, name]) => <option key={id} value={id}>{name}</option>)}
                  </Select>
                  <TextField
                    label="Поиск по тексту"
                    type="search"
                    value={query}
                    placeholder="Например, лестница или 307"
                    onChange={e => setQuery(e.target.value)}
                  />
                </div>
              </div>

              <p className="pn-muted" role="status" aria-live="polite">
                Показано {visible.length} из {report.issues.length}
              </p>

              {visible.length === 0 ? (
                <EmptyState
                  icon={<IconSearch size={40} />}
                  title="Ничего не найдено"
                  description="Измените фильтры или строку поиска."
                  action={<Button variant="secondary" onClick={() => { setFilter('all'); setStructure(''); setQuery(''); }}>Сбросить фильтры</Button>}
                />
              ) : (
                <div className="dc-list">
                  {groups.map(b => (
                    <section key={b.key} className="dc-building" aria-label={b.title}>
                      <h3 className="dc-building__title">{b.title} <span className="dc-count">({b.count})</span></h3>
                      {b.floors.map(f => (
                        <div key={f.key} className="dc-floor">
                          <h4 className="dc-floor__title">{f.title}</h4>
                          <ul className="dc-issues">
                            {f.issues.map((issue, idx) => {
                              const aff = affected(issue);
                              return (
                                <li key={`${issue.code}-${idx}`} className="dc-issue">
                                  <div className="dc-issue__head">
                                    <Badge tone={TONE[issue.severity]} icon={sevIcon(issue.severity)}>{severityWord(issue.severity)}</Badge>
                                    {aff && <span className="dc-issue__aff">{aff}</span>}
                                  </div>
                                  <p className="dc-issue__msg">{issue.message}</p>
                                  {issue.hint && <p className="dc-issue__hint"><b>Как исправить.</b> {issue.hint}</p>}
                                  {issue.floor_id != null && (
                                    <div className="dc-issue__act">
                                      <Button variant="subtle" onClick={() => openFloor(issue.floor_id!)}>Открыть этаж</Button>
                                    </div>
                                  )}
                                </li>
                              );
                            })}
                          </ul>
                        </div>
                      ))}
                    </section>
                  ))}
                </div>
              )}
            </>
          )}
        </>
      )}
    </Dialog>
  );
};
