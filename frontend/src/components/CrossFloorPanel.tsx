import React, { useEffect, useState } from 'react';
import {
  getCrossFloorEdges,
  createCrossFloorEdge,
  deleteCrossFloorEdge,
  getPlansWithTransitions,
  CrossFloorEdge,
  PlanWithTransitions,
} from '../api';
import {
  Alert, Badge, Button, Dialog, EmptyState, IconLayers, IconPlus, IconTrash, IconChevronRight, IconLink,
  NODE_TYPE_LABEL, NodeTypeIcon, NodeTypeKey, NumberField, Select, Skeleton,
} from '../ui';
import { nodeTitle } from './panelParts';
import './panels.css';

type CostPreset = 'stairs' | 'elevator' | 'mezzanine' | 'custom';

// distance — физическая дистанция (м), weight — множитель предпочтения
// cost в Дейкстре = distance × weight
const COST_PRESETS: { value: CostPreset; label: string; hint: string; distance: number; weight: number }[] = [
  { value: 'stairs',    label: 'Лестница',  hint: '15 м · ×1.0 = 15',   distance: 15, weight: 1.0 },
  { value: 'elevator',  label: 'Лифт',      hint: '15 м · ×0.7 ≈ 10.5', distance: 15, weight: 0.7 },
  { value: 'mezzanine', label: 'Антресоль', hint: '7 м · ×1.0 = 7',     distance:  7, weight: 1.0 },
  { value: 'custom',    label: 'Другой способ', hint: '',               distance: 15, weight: 1.0 },
];

type NodeLike = { id: number; name: string | null; node_type: string };

const typeLabel = (t: string) => NODE_TYPE_LABEL[t as NodeTypeKey] ?? t;
const nodeOption = (n: NodeLike) => `${nodeTitle(typeLabel(n.node_type), n.name)} · №${n.id}`;

function EdgeEnd({ floor, node }: { floor: string; node: NodeLike }) {
  const known = node.node_type in NODE_TYPE_LABEL;
  return (
    <div className="pn-edge__end">
      <span className="pn-edge__floor">{floor}</span>
      <span className="pn-edge__node">
        {known && <NodeTypeIcon type={node.node_type as NodeTypeKey} size={18} color="currentColor" />}
        {nodeTitle(typeLabel(node.node_type), node.name)}
      </span>
    </div>
  );
}

function edgeNodes(e: CrossFloorEdge): [NodeLike, NodeLike] {
  return [
    { id: e.from_node.node_id, name: e.from_node.node_name, node_type: e.from_node.node_type },
    { id: e.to_node.node_id, name: e.to_node.node_name, node_type: e.to_node.node_type },
  ];
}

export const CrossFloorPanel: React.FC<{ onClose: () => void }> = ({ onClose }) => {
  const [edges, setEdges] = useState<CrossFloorEdge[]>([]);
  const [plans, setPlans] = useState<PlanWithTransitions[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [fromPlanId, setFromPlanId] = useState<number | ''>('');
  const [fromNodeId, setFromNodeId] = useState<number | ''>('');
  const [toPlanId, setToPlanId] = useState<number | ''>('');
  const [toNodeId, setToNodeId] = useState<number | ''>('');
  const [preset, setPreset] = useState<CostPreset>('stairs');
  const [customDistance, setCustomDistance] = useState('15');
  const [customWeight, setCustomWeight] = useState('1.0');
  const [saving, setSaving] = useState(false);
  const [deleting, setDeleting] = useState<CrossFloorEdge | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);

  const reload = async () => {
    setLoading(true);
    setError(null);
    try {
      const [e, p] = await Promise.all([getCrossFloorEdges(), getPlansWithTransitions()]);
      setEdges(e);
      setPlans(p);
    } catch (ex) {
      setError(`Не удалось загрузить связи: ${(ex as Error).message}`);
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => { reload(); }, []);

  const fromNodes = plans.find(p => p.plan_id === fromPlanId)?.transition_nodes ?? [];
  const toNodes   = plans.find(p => p.plan_id === toPlanId)?.transition_nodes ?? [];

  const activePreset = COST_PRESETS.find(p => p.value === preset)!;
  const effectiveDistance = preset === 'custom' ? (parseFloat(customDistance) || 15) : activePreset.distance;
  const effectiveWeight   = preset === 'custom' ? (parseFloat(customWeight)   || 1.0) : activePreset.weight;
  const effectiveCost     = Math.round(effectiveDistance * effectiveWeight * 10) / 10;

  const handleCreate = async () => {
    if (!fromNodeId || !toNodeId) return;
    setSaving(true);
    setError(null);
    try {
      await createCrossFloorEdge(Number(fromNodeId), Number(toNodeId), effectiveDistance, effectiveWeight);
      setFromPlanId(''); setFromNodeId(''); setToPlanId(''); setToNodeId('');
      setPreset('stairs');
      await reload();
    } catch (ex) {
      setError(`Не удалось создать связь: ${(ex as Error).message}`);
    } finally {
      setSaving(false);
    }
  };

  const handleDelete = async () => {
    if (!deleting) return;
    setDeleteBusy(true);
    setError(null);
    try {
      await deleteCrossFloorEdge(deleting.id);
      setEdges(prev => prev.filter(e => e.id !== deleting.id));
      setDeleting(null);
    } catch (ex) {
      setDeleting(null);
      setError(`Не удалось удалить связь: ${(ex as Error).message}`);
    } finally {
      setDeleteBusy(false);
    }
  };

  const explicitEdges = edges.filter(e => !e.is_virtual);
  const virtualEdges  = edges.filter(e => e.is_virtual);

  if (deleting) {
    const [a, b] = edgeNodes(deleting);
    return (
      <Dialog
        key="confirm"
        open
        onClose={() => !deleteBusy && setDeleting(null)}
        title="Удалить связь между этажами?"
        size="sm"
        footer={
          <>
            <Button variant="ghost" data-autofocus onClick={() => setDeleting(null)} disabled={deleteBusy}>Не удалять</Button>
            <Button variant="danger" solid iconLeft={<IconTrash size={18} />} onClick={handleDelete} loading={deleteBusy}>Да, удалить связь</Button>
          </>
        }
      >
        <p>
          Будет удалена связь: <b>{deleting.from_node.floor_name}</b>, {nodeTitle(typeLabel(a.node_type), a.name)} —{' '}
          <b>{deleting.to_node.floor_name}</b>, {nodeTitle(typeLabel(b.node_type), b.name)}.
        </p>
        <p className="pn-muted">Маршруты между этими этажами больше не будут проходить через эту связь. Создать её можно заново.</p>
      </Dialog>
    );
  }

  const canCreate = !!fromNodeId && !!toNodeId && !saving;

  return (
    <Dialog key="main" open onClose={onClose} title="Связи между этажами" size="lg"
      footer={<Button variant="subtle" onClick={onClose}>Закрыть</Button>}>
      {error && (
        <Alert tone="danger" onClose={() => setError(null)}
          actions={loading ? undefined : <Button onClick={reload}>Повторить загрузку</Button>}>
          {error}
        </Alert>
      )}

      <section className="pn-stack pn-stack--tight" aria-labelledby="pn-cf-new">
        <h3 id="pn-cf-new" className="pn-label">Новая связь</h3>
        <p className="pn-muted">Соедините лестницу, лифт или переход на одном этаже с таким же на другом. Маршрут сможет переходить между этажами.</p>
        <div className="pn-grid-2">
          <Select label="Откуда: этаж" value={fromPlanId} onChange={e => { setFromPlanId(Number(e.target.value) || ''); setFromNodeId(''); }}>
            <option value="">— выберите этаж —</option>
            {plans.map(p => <option key={p.plan_id} value={p.plan_id}>{p.floor_name}</option>)}
          </Select>
          <Select label="Куда: этаж" value={toPlanId} onChange={e => { setToPlanId(Number(e.target.value) || ''); setToNodeId(''); }}>
            <option value="">— выберите этаж —</option>
            {plans.filter(p => p.plan_id !== fromPlanId).map(p => <option key={p.plan_id} value={p.plan_id}>{p.floor_name}</option>)}
          </Select>
          <Select label="Откуда: точка" value={fromNodeId} onChange={e => setFromNodeId(Number(e.target.value) || '')} disabled={!fromPlanId}
            hint={fromPlanId && fromNodes.length === 0 ? 'На этом этаже нет лестниц, лифтов и переходов' : undefined}>
            <option value="">— выберите точку —</option>
            {fromNodes.map(n => <option key={n.id} value={n.id}>{nodeOption(n)}</option>)}
          </Select>
          <Select label="Куда: точка" value={toNodeId} onChange={e => setToNodeId(Number(e.target.value) || '')} disabled={!toPlanId}
            hint={toPlanId && toNodes.length === 0 ? 'На этом этаже нет лестниц, лифтов и переходов' : undefined}>
            <option value="">— выберите точку —</option>
            {toNodes.map(n => <option key={n.id} value={n.id}>{nodeOption(n)}</option>)}
          </Select>
        </div>

        <Select label="Способ перехода" value={preset} onChange={e => setPreset(e.target.value as CostPreset)}>
          {COST_PRESETS.map(p => (
            <option key={p.value} value={p.value}>{p.label}{p.hint ? ` (${p.hint})` : ''}</option>
          ))}
        </Select>
        {preset === 'custom' ? (
          <div className="pn-grid-2">
            <NumberField label="Расстояние" unit="м" step={1} min={1} value={customDistance} onChange={e => setCustomDistance(e.target.value)} />
            <NumberField label="Коэффициент неудобства" step={0.1} min={0.1} value={customWeight} onChange={e => setCustomWeight(e.target.value)}
              hint="Меньше 1 — путь предпочтительнее (лифт ≈ 0,7)" />
          </div>
        ) : null}
        <p className="pn-muted">В маршруте переход будет считаться как ≈ {effectiveCost} м.</p>

        <div className="pn-row">
          <Button variant="primary" iconLeft={<IconPlus size={18} />} onClick={handleCreate} disabled={!canCreate} loading={saving}>
            {saving ? 'Создаём…' : 'Создать связь'}
          </Button>
          {!canCreate && !saving && <p className="pn-muted">Выберите точки на обоих этажах.</p>}
        </div>
      </section>

      <section className="pn-block" aria-labelledby="pn-cf-explicit">
        <h3 id="pn-cf-explicit" className="pn-label">Созданные вручную{loading ? '' : ` (${explicitEdges.length})`}</h3>
        {loading ? (
          <div className="pn-stack pn-stack--tight" role="status" aria-label="Загрузка">
            <Skeleton height={64} radius={8} /><Skeleton height={64} radius={8} />
          </div>
        ) : explicitEdges.length === 0 ? (
          <EmptyState icon={<IconLayers size={40} />} title="Связей пока нет" description="Создайте первую связь в форме выше." />
        ) : (
          <ul className="pn-edges">
            {explicitEdges.map(e => {
              const [a, b] = edgeNodes(e);
              return (
                <li key={e.id} className="pn-edge">
                  <div className="pn-edge__ends">
                    <EdgeEnd floor={e.from_node.floor_name} node={a} />
                    <IconChevronRight className="pn-edge__arrow" aria-hidden="true" />
                    <EdgeEnd floor={e.to_node.floor_name} node={b} />
                  </div>
                  <div className="pn-edge__side">
                    <Badge>≈ {e.cost} м</Badge>
                    <Button variant="danger" iconLeft={<IconTrash size={18} />} onClick={() => setDeleting(e)}>Удалить</Button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </section>

      <section className="pn-block" aria-labelledby="pn-cf-auto">
        <h3 id="pn-cf-auto" className="pn-label">Созданные автоматически{loading ? '' : ` (${virtualEdges.length})`}</h3>
        <p className="pn-muted">Лестницы и лифты с одинаковым названием на разных этажах связываются сами. Удалить такую связь нельзя — переименуйте точку на плане.</p>
        {!loading && virtualEdges.length === 0 && <p className="pn-muted">Автоматических связей нет.</p>}
        {virtualEdges.length > 0 && (
          <ul className="pn-edges">
            {virtualEdges.map((e, idx) => {
              const [a, b] = edgeNodes(e);
              return (
                <li key={idx} className="pn-edge pn-edge--auto">
                  <div className="pn-edge__ends">
                    <EdgeEnd floor={e.from_node.floor_name} node={a} />
                    <IconChevronRight className="pn-edge__arrow" aria-hidden="true" />
                    <EdgeEnd floor={e.to_node.floor_name} node={b} />
                  </div>
                  <div className="pn-edge__side"><Badge tone="accent" icon={<IconLink size={16} />}>По названию</Badge><Badge>≈ {e.cost} м</Badge></div>
                </li>
              );
            })}
          </ul>
        )}
      </section>
    </Dialog>
  );
};
