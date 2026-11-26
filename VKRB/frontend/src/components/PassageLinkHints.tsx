import React, { useEffect, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { Alert, Button } from '../ui';
import { loadPassagePeers, matchPassage, PassagePeer, waitingPeers } from './passageLinks';
import './panels.css';

interface Props {
  /** Текущее значение поля «Название» в диалоге. */
  name: string;
  /** id редактируемой точки (число для сохранённых, иначе null). */
  nodeId: number | null;
  onPick: (name: string) => void;
}

const where = (p: PassagePeer) => `${p.structureName}, ${p.floorName}`;

/**
 * Подсказки для названия перехода: переходы связываются по ТОЧНОМУ совпадению названия в одном здании,
 * поэтому показываем, с чем свяжется введённое название, чего не хватает и какие названия ждут пары.
 */
export function PassageLinkHints({ name, nodeId, onPick }: Props) {
  const { floorId, planId } = useEditorStore();
  const [peers, setPeers] = useState<PassagePeer[] | null>(null);

  useEffect(() => {
    if (floorId == null) return undefined;
    let alive = true;
    loadPassagePeers(floorId, planId, nodeId)
      .then(p => { if (alive) setPeers(p); })
      .catch(() => { if (alive) setPeers(null); });   // подсказки не критичны: без них диалог работает как раньше
    return () => { alive = false; };
  }, [floorId, planId, nodeId]);

  if (!peers) return null;

  const match = matchPassage(name, peers);
  const waiting = waitingPeers(peers);

  return (
    <div className="pn-stack pn-stack--tight" data-testid="passage-hints">
      {match.kind === 'exact' && (
        <Alert tone="success">
          Соединится с переходом «{match.peer.name}»: {where(match.peer)}.
        </Alert>
      )}
      {match.kind === 'crowded' && (
        <Alert tone="warning">
          Название «{name.trim()}» уже соединяет точки ({match.peers.map(where).join('; ')}). Новая точка станет ещё одной в группе;
          обычно переход состоит из двух точек.
        </Alert>
      )}
      {match.kind === 'near' && (
        <Alert
          tone="warning"
          title="Похоже на другое название"
          actions={<Button variant="subtle" onClick={() => onPick(match.peer.name)}>{`Исправить на «${match.peer.name}»`}</Button>}
        >
          «{match.peer.name}» ({where(match.peer)}) записано иначе: регистр и пробелы важны, поэтому эти переходы не соединятся.
          Если названия разные намеренно, ничего менять не нужно.
        </Alert>
      )}
      {match.kind === 'free' && (
        <Alert tone="info">
          Пары с таким названием пока нет. Переход соединится, когда в другом строении или на другом этаже этого здания
          появится точка с точно таким же названием.
        </Alert>
      )}

      {waiting.length > 0 && match.kind !== 'exact' && match.kind !== 'crowded' && (
        <div className="pn-stack pn-stack--tight">
          <p className="pn-muted">Переходы этого здания, которые ждут пару:</p>
          <ul className="pn-peers">
            {waiting.map(p => (
              <li key={p.nodeId}>
                <button type="button" className="pn-peer" onClick={() => onPick(p.name)}>
                  <span className="pn-peer__name">{p.name}</span>
                  <span className="pn-peer__where">{where(p)}</span>
                </button>
              </li>
            ))}
          </ul>
        </div>
      )}
    </div>
  );
}
