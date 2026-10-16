import React, { useCallback, useEffect, useId, useRef, useState } from 'react';
import {
  buildRoutePreview,
  PreviewObject,
  RoutePreviewResponse,
  searchObjectsPreview,
} from '../api';
import {
  Alert, Badge, Button, IconBack, IconCheckCircle, IconChevronDown, IconChevronRight, IconChevronUp,
  IconInfo, IconRoute, Spinner, TextField,
} from '../ui';
import { FloatPanel } from './panelParts';
import './panels.css';

export interface RouteOverlay {
  polyline: Array<{ x: number; y: number }>;
  stepMarkers: Array<{ x: number; y: number; instruction: string }>;
}

interface Props {
  currentPlanId: number;
  onRouteChange: (overlay: RouteOverlay | null) => void;
  onClose: () => void;
}

interface SearchFieldProps {
  label: string;
  value: PreviewObject | null;
  onChange: (obj: PreviewObject | null) => void;
}

function SearchField({ label, value, onChange }: SearchFieldProps) {
  const [text, setText] = useState(value?.name ?? '');
  const [suggestions, setSuggestions] = useState<PreviewObject[]>([]);
  const [open, setOpen] = useState(false);
  const [searching, setSearching] = useState(false);
  const [searched, setSearched] = useState(false);
  const [active, setActive] = useState(-1);
  const timerRef = useRef<ReturnType<typeof setTimeout> | null>(null);
  const listId = useId();

  useEffect(() => {
    setText(value?.name ?? '');
  }, [value]);

  const handleChange = (e: React.ChangeEvent<HTMLInputElement>) => {
    const q = e.target.value;
    setText(q);
    onChange(null);
    setActive(-1);
    if (timerRef.current) clearTimeout(timerRef.current);
    if (!q.trim()) { setSuggestions([]); setOpen(false); setSearched(false); return; }
    setSearching(true);
    timerRef.current = setTimeout(async () => {
      try {
        const res = await searchObjectsPreview(q);
        setSuggestions(res.slice(0, 8));
        setSearched(true);
        setOpen(true);
      } catch { /* ignore */ } finally {
        setSearching(false);
      }
    }, 280);
  };

  const select = (obj: PreviewObject) => {
    onChange(obj);
    setText(obj.name);
    setSuggestions([]);
    setOpen(false);
    setSearched(false);
  };

  const onKeyDown = (e: React.KeyboardEvent) => {
    if (!open) return;
    if (e.key === 'ArrowDown') { e.preventDefault(); setActive(i => Math.min(i + 1, suggestions.length - 1)); }
    else if (e.key === 'ArrowUp') { e.preventDefault(); setActive(i => Math.max(i - 1, 0)); }
    else if (e.key === 'Enter' && active >= 0) { e.preventDefault(); select(suggestions[active]); }
    else if (e.key === 'Escape') { e.stopPropagation(); setOpen(false); }
  };

  return (
    <div className="pn-stack pn-stack--tight">
      <TextField
        label={label}
        type="search"
        role="combobox"
        aria-expanded={open}
        aria-controls={open ? listId : undefined}
        aria-activedescendant={active >= 0 ? `${listId}-${active}` : undefined}
        autoComplete="off"
        value={text}
        onChange={handleChange}
        onKeyDown={onKeyDown}
        onFocus={() => suggestions.length > 0 && setOpen(true)}
        placeholder="Название помещения или выхода"
        hint={value ? `${value.floor_name}, ${value.building_name}` : 'Начните вводить название и выберите из списка'}
      />
      {searching && <div className="pn-row pn-muted" role="status"><Spinner size={18} label="" /> Ищем…</div>}
      {open && !searching && (
        suggestions.length === 0 ? (
          searched && <div className="pn-suggest__note">Ничего не найдено. Проверьте написание.</div>
        ) : (
          <ul id={listId} role="listbox" aria-label={`Варианты: ${label}`} className="pn-suggest">
            {suggestions.map((s, i) => (
              <li key={`${s.kind}-${s.id}`} role="presentation">
                <button
                  type="button"
                  id={`${listId}-${i}`}
                  role="option"
                  aria-selected={i === active}
                  className={`pn-suggest__item${i === active ? ' is-active' : ''}`}
                  onClick={() => select(s)}
                >
                  <span className="pn-suggest__name">{s.name}</span>
                  <span className="pn-suggest__meta">{s.floor_name}</span>
                </button>
              </li>
            ))}
          </ul>
        )
      )}
    </div>
  );
}

/** Значок направления по тексту шага (текст приходит с сервера). */
function stepIcon(instruction: string) {
  const t = instruction.toLowerCase();
  if (/лев/.test(t)) return <IconBack size={22} />;
  if (/прав/.test(t)) return <IconChevronRight size={22} />;
  if (/вверх|подним|на\s+\d+\s+этаж/.test(t) && !/вниз|спуст/.test(t)) return <IconChevronUp size={22} />;
  if (/вниз|спуст/.test(t)) return <IconChevronDown size={22} />;
  return <IconRoute size={22} />;
}

export function RoutePreviewPanel({ currentPlanId, onRouteChange, onClose }: Props) {
  const [from, setFrom] = useState<PreviewObject | null>(null);
  const [to, setTo]     = useState<PreviewObject | null>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError]     = useState<string | null>(null);
  const [result, setResult]   = useState<RoutePreviewResponse | null>(null);

  const buildOverlay = (r: RoutePreviewResponse): RouteOverlay | null => {
    const seg = r.segments.find(s => s.plan_id === currentPlanId);
    if (!seg) return null;
    const stepsOnPlan = r.steps.filter(s => s.plan_id === currentPlanId);
    return {
      polyline: seg.polyline,
      stepMarkers: stepsOnPlan.map(s => ({ x: s.x, y: s.y, instruction: s.instruction })),
    };
  };

  const check = useCallback(async () => {
    if (!from || !to) return;
    setLoading(true);
    setError(null);
    try {
      const r = await buildRoutePreview(from, to);
      setResult(r);
      onRouteChange(buildOverlay(r));
    } catch (e) {
      setError(`Не удалось построить маршрут: ${(e as Error).message}`);
      onRouteChange(null);
    } finally {
      setLoading(false);
    }
  }, [from, to, currentPlanId, onRouteChange]);

  const clear = () => {
    setFrom(null);
    setTo(null);
    setResult(null);
    setError(null);
    onRouteChange(null);
  };

  const segForThisFloor = result?.segments.find(s => s.plan_id === currentPlanId);
  const otherFloors = result?.segments.filter(s => s.plan_id !== currentPlanId) ?? [];

  return (
    <FloatPanel
      title="Проверка маршрута"
      onClose={() => { clear(); onClose(); }}
      footer={
        <>
          <Button variant="primary" iconLeft={<IconRoute size={20} />} onClick={check} disabled={!from || !to} loading={loading}>
            {loading ? 'Строим…' : 'Построить маршрут'}
          </Button>
          {(result || from || to) && <Button variant="ghost" onClick={clear}>Очистить</Button>}
        </>
      }
    >
      <p className="pn-lead">Проверьте, как посетитель пройдёт от одного места к другому.</p>

      <SearchField label="Откуда" value={from} onChange={setFrom} />
      <SearchField label="Куда" value={to} onChange={setTo} />

      {error && <Alert tone="danger" onClose={() => setError(null)}>{error}</Alert>}

      {result && (
        <div className="pn-stack pn-stack--tight" aria-live="polite">
          <div className="pn-summary">
            <IconRoute size={24} />
            <div>
              <div className="pn-summary__big">{Math.round(result.total_distance)} м</div>
              <div>≈ {Math.max(1, Math.round(result.total_distance / 67))} мин пешком</div>
            </div>
          </div>

          {segForThisFloor ? (
            <Badge tone="success" icon={<IconCheckCircle size={14} />}>Маршрут проходит по этому этажу</Badge>
          ) : (
            <Badge icon={<IconInfo size={14} />}>На этом этаже маршрут не проходит</Badge>
          )}
          {otherFloors.length > 0 && (
            <p className="pn-muted">Также маршрут идёт по этажам: {otherFloors.map(s => s.floor_name).join(', ')}.</p>
          )}

          {result.steps.length > 0 && (
            <>
              <h3 className="pn-label">Пошаговый путь</h3>
              <ol className="pn-steps">
                {result.steps.map((s, i) => {
                  const newFloor = i === 0 || result.steps[i - 1].plan_id !== s.plan_id;
                  return (
                    <React.Fragment key={s.step}>
                      {newFloor && (
                        <li className="pn-floor-head" aria-hidden={false}>
                          {s.floor_name}
                          {s.plan_id === currentPlanId && <Badge tone="accent">Этот этаж</Badge>}
                        </li>
                      )}
                      <li className="pn-step">
                        <span className="pn-step__num" aria-label={`Шаг ${s.step}`}>{s.step}</span>
                        <span className="pn-step__icon">{stepIcon(s.instruction)}</span>
                        <span className="pn-step__text">{s.instruction}</span>
                      </li>
                    </React.Fragment>
                  );
                })}
              </ol>
            </>
          )}
        </div>
      )}
    </FloatPanel>
  );
}
