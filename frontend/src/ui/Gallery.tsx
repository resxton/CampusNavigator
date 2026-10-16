import './gallery.css';
import React, { useEffect, useState } from 'react';
import {
  Alert, Badge, Button, Card, Checkbox, Chip, Dialog, Divider, Drawer, EmptyState, ICONS, IconButton, IconPlus,
  IconSearch, IconSave, Kbd, List, ListRow, NODE_TYPE_ICON, NODE_TYPE_LABEL, NodeTypeIcon, NumberField, Panel, SegmentedControl,
  Section, Select, Skeleton, Spinner, Textarea, TextField, Toggle, ToastProvider, useBreakpoint, useToast,
  type NodeTypeKey,
} from './index';

function luminance(rgb: number[]) {
  const [r, g, b] = rgb.map((v) => { const c = v / 255; return c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4; });
  return 0.2126 * r + 0.7152 * g + 0.0722 * b;
}
function parseHex(v: string): number[] | null {
  const m = v.trim().match(/^#([0-9a-f]{6})$/i);
  if (!m) return null;
  return [0, 2, 4].map((i) => parseInt(m[1].slice(i, i + 2), 16));
}
function contrast(a: number[], b: number[]) {
  const [l1, l2] = [luminance(a), luminance(b)].sort((x, y) => y - x);
  return (l1 + 0.05) / (l2 + 0.05);
}
function cssVar(name: string) { return getComputedStyle(document.documentElement).getPropertyValue(name).trim(); }

const SWATCHES: Array<[string, string]> = [
  ['--color-bg', 'фон приложения'], ['--color-surface', 'поверхность'], ['--color-surface-sunken', 'вложенная'],
  ['--color-field', 'заливка поля'], ['--color-border', 'рамка волосяная'], ['--color-border-control', 'рамка поля'], ['--color-border-graphic', 'графика ≥3:1'],
  ['--color-text-primary', 'текст основной'], ['--color-text-secondary', 'текст вторичный'],
  ['--color-accent', 'акцент'], ['--color-accent-hover', 'акцент hover'], ['--color-accent-soft', 'акцент soft (выбор)'],
  ['--color-danger', 'ошибка'], ['--color-danger-soft', 'ошибка soft'],
  ['--color-warning', 'внимание'], ['--color-warning-soft', 'внимание soft'],
  ['--color-success', 'успех'], ['--color-success-soft', 'успех soft'],
  ['--node-room', 'узел: помещение'], ['--node-corridor', 'узел: коридор'], ['--node-stairs', 'узел: лестница'],
  ['--node-elevator', 'узел: лифт'], ['--node-exit', 'узел: выход'], ['--node-toilet', 'узел: туалет'], ['--node-passage', 'узел: проход'],
  ['--canvas-measure', 'холст: линейка'], ['--canvas-route', 'холст: маршрут'], ['--canvas-delete', 'холст: удаление'],
  ['--canvas-select', 'холст: выбор'], ['--canvas-bind-active', 'холст: привязка'], ['--canvas-bind-hint', 'холст: подсказка'],
  ['--canvas-bind-inactive', 'холст: неактивная'],
];

function Swatch({ name, note }: { name: string; note: string }) {
  const value = cssVar(name);
  const rgb = parseHex(value);
  const white = rgb ? contrast(rgb, [255, 255, 255]) : 0;
  return (
    <div className="gal-swatch">
      <div className="gal-swatch__chip" style={{ background: `var(${name})` }} />
      <div><b>{name}</b><br />{value} · {note}<br />{rgb ? `на белом ${white.toFixed(1)}:1` : ''}</div>
    </div>
  );
}

function Block({ title, children }: { title: string; children: React.ReactNode }) {
  return <Card title={title} className="gal-block"><div className="gal-row">{children}</div></Card>;
}

function Inner() {
  const bp = useBreakpoint();
  const toast = useToast();
  const [dlg, setDlg] = useState(false);
  const [drawer, setDrawer] = useState(false);
  const [seg, setSeg] = useState('edit');
  const [tog, setTog] = useState(true);
  const [loading, setLoading] = useState(false);
  const [listSel, setListSel] = useState(1);
  const [floorSel, setFloorSel] = useState(2);
  const [, force] = useState(0);
  useEffect(() => force(1), []);

  return (
    <div className="gal">
      <header className="gal-head">
        <h1>Дизайн-система</h1>
        <Badge tone="accent">Брейкпоинт: {bp}</Badge>
      </header>

      <Block title="Палитра и контраст">
        <div className="gal-grid">{SWATCHES.map(([n, d]) => <Swatch key={n} name={n} note={d} />)}</div>
      </Block>

      <Block title="Типографика">
        <div className="gal-col">
          <h1>Headline 24 — Редактор плана этажа</h1>
          <h2>Title 20 — Свойства узла</h2>
          <h3>Title-S 16 — Привязка входов</h3>
          <p>Body 15 — основной текст интерфейса: спокойный, читается без напряжения.</p>
          <p style={{ fontSize: 'var(--text-caption)', color: 'var(--color-text-secondary)' }}>Caption 14 — вторичный текст и подсказки (минимум для чтения). Иерархия задаётся весом и цветом, а не размером.</p>
        </div>
      </Block>

      <Block title="Кнопки">
        <Button variant="primary" iconLeft={<IconSave />}>Сохранить</Button>
        <Button variant="secondary">Отмена</Button>
        <Button variant="subtle">Акцентная лёгкая</Button>
        <Button variant="ghost">Назад</Button>
        <Button variant="danger">Удалить</Button>
        <Button variant="danger" solid>Удалить (подтверждение)</Button>
        <Button variant="primary" disabled>Отключена</Button>
        <Button variant="primary" loading={loading} onClick={() => { setLoading(true); setTimeout(() => setLoading(false), 1500); }}>Загрузка (нажмите)</Button>
        <Button variant="primary" size="lg">Крупная</Button>
        <Button variant="secondary" style={{ maxWidth: 220 }}>Очень длинная подпись кнопки переносится на вторую строку и ничего не обрезается</Button>
        <Button variant="secondary" fullWidth>На всю ширину</Button>
        <IconButton label="Увеличить" icon={<ICONS.zoomIn />} />
        <IconButton label="Закрыть" icon={<ICONS.close />} variant="secondary" />
      </Block>

      <Block title="Поля ввода">
        <TextField label="Название помещения" hint="Как увидит посетитель" placeholder="Например, 305" wrapperClassName="gal-field" />
        <TextField label="С ошибкой" error="Название не может быть пустым" defaultValue="" wrapperClassName="gal-field" required />
        <NumberField label="Ширина" unit="м" defaultValue={55} wrapperClassName="gal-field" />
        <Select label="Тип узла" wrapperClassName="gal-field" defaultValue="room">
          {(Object.keys(NODE_TYPE_LABEL) as NodeTypeKey[]).map((k) => <option key={k} value={k}>{NODE_TYPE_LABEL[k]}</option>)}
        </Select>
        <Textarea label="Описание" hint="Необязательно" wrapperClassName="gal-field" />
        <TextField label="Отключено" disabled defaultValue="Нельзя изменить" wrapperClassName="gal-field" />
      </Block>

      <Block title="Переключатели">
        <Toggle checked={tog} onChange={setTog} label="Показывать сетку" hint="Помогает выравнивать узлы" />
        <Toggle checked={false} onChange={() => {}} label="Отключено" disabled />
        <Checkbox label="Запомнить выбор" defaultChecked />
        <Checkbox label="Отключено" disabled />
        <SegmentedControl ariaLabel="Режим" value={seg} onChange={setSeg} options={[
          { value: 'edit', label: 'Правка', icon: <ICONS.edit /> },
          { value: 'link', label: 'Связи', icon: <ICONS.link /> },
          { value: 'route', label: 'Маршрут', icon: <ICONS.route /> },
        ]} />
      </Block>

      <Block title="Сообщения, метки, прочее">
        <div className="gal-col" style={{ width: '100%', flex: 'none' }}>
          <Alert tone="info" title="Подсказка">Нажмите на узел, чтобы изменить его.</Alert>
          <Alert tone="success">План сохранён.</Alert>
          <Alert tone="warning" title="Есть замечания">2 помещения без входа.</Alert>
          <Alert tone="danger" title="Не удалось сохранить" actions={<Button size="md" variant="danger">Повторить</Button>}>Нет связи с сервером.</Alert>
        </div>
        <Badge>Нейтральная</Badge><Badge tone="success">Готово</Badge><Badge tone="warning">Проверить</Badge><Badge tone="danger">Ошибка</Badge>
        <Chip>Метка</Chip><Chip selected onClick={() => {}}>Выбрана</Chip><Chip onRemove={() => {}}>Удаляемая</Chip>
        <Spinner /> <Skeleton width={160} height={20} /> <Kbd>Ctrl</Kbd>+<Kbd>Z</Kbd>
        <Divider />
        <Button variant="secondary" onClick={() => toast.show('Сохранено', 'success')}>Показать toast</Button>
        <Button variant="secondary" onClick={() => setDlg(true)}>Открыть диалог</Button>
        <Button variant="secondary" onClick={() => setDrawer(true)}>Открыть drawer</Button>
        <EmptyState icon={<IconSearch size={40} />} title="Ничего не найдено" description="Измените запрос или сбросьте фильтры." action={<Button variant="primary" iconLeft={<IconPlus />}>Добавить</Button>} />
      </Block>

      <Block title="Списки выбора">
        <div className="gal-cols">
          <div className="gal-col">
            <div className="gal-cap">Строки: обычная, hover (наведите), выбранная</div>
            <List>
              {['Главный корпус', 'Учебно-лабораторный корпус', 'Общежитие № 4'].map((n, i) => (
                <ListRow key={n} icon={<ICONS.layers />} title={n} description={i === 1 ? '6 этажей · 312 помещений' : undefined} meta={i === 1 ? 'Выбрано' : undefined}
                  selected={listSel === i} chevron={listSel !== i} onClick={() => setListSel(i)} />
              ))}
              <ListRow title="Недоступная строка" disabled />
            </List>
          </div>
          <div className="gal-col">
            <div className="gal-cap">Плотный список этажей</div>
            <List>
              {[1, 2, 3, 4].map((f) => (
                <ListRow key={f} title={`${f} этаж`} meta={`${f * 24} помещ.`} selected={floorSel === f} onClick={() => setFloorSel(f)} />
              ))}
            </List>
          </div>
        </div>
      </Block>

      <Block title="Шапка и панель">
        <div className="gal-cols">
          <div className="gal-bar" style={{ width: '100%' }}>
            <Button variant="ghost" iconLeft={<ICONS.back />}>Назад</Button>
            <b className="gal-bar__title">УЛК · 3 этаж</b>
            <span className="gal-bar__spacer" />
            <Badge tone="success">Сохранено</Badge>
            <IconButton label="Уменьшить" icon={<ICONS.zoomOut />} />
            <IconButton label="Увеличить" icon={<ICONS.zoomIn />} />
            <Button variant="primary" iconLeft={<IconSave />}>Сохранить</Button>
          </div>
        </div>
      </Block>

      <Block title="Иконки (24px в сетке, 18px в контролах, stroke 1.75)">
        {Object.entries(ICONS).map(([n, I]) => <div className="gal-icon" key={n}><I />{n}</div>)}
        {(Object.keys(NODE_TYPE_ICON) as NodeTypeKey[]).map((t) => (
          <div className="gal-icon" key={t}><NodeTypeIcon type={t} size={28} />{NODE_TYPE_LABEL[t]}</div>
        ))}
      </Block>

      <Block title="Адаптивные раскладки (меняйте ширину окна)">
        <div className="gal-layout">
          <div className="gal-layout__rail">Рейка<br />инструментов</div>
          <div className="gal-layout__canvas">Холст</div>
          <Panel className="gal-layout__inspector" title="Инспектор" footer={<Button variant="primary">Применить</Button>}>
            <TextField label="Название" defaultValue="Аудитория 305" />
            <Section title="Положение"><NumberField label="X" unit="м" defaultValue={12} /></Section>
          </Panel>
        </div>
        <p className="gal-note">desktop ≥1280: рейка + холст + инспектор · compact 1024–1279: инспектор уже · tablet 768–1023: инспектор в Drawer · phone &lt;768: нижняя панель, инспектор — sheet, диалоги на весь экран.</p>
      </Block>

      <Dialog open={dlg} onClose={() => setDlg(false)} title="Удалить узел?" size="sm"
        footer={<><Button variant="secondary" onClick={() => setDlg(false)}>Отмена</Button><Button variant="danger" solid data-autofocus onClick={() => setDlg(false)}>Удалить</Button></>}>
        <p>Узел и все его связи будут удалены. Это действие можно отменить кнопкой «Отменить».</p>
      </Dialog>
      <Drawer open={drawer} onClose={() => setDrawer(false)} title="Свойства"
        footer={<Button variant="primary" onClick={() => setDrawer(false)}>Готово</Button>}>
        <TextField label="Название" defaultValue="Лестница А" />
        <Toggle checked={tog} onChange={setTog} label="Видим на карте" />
      </Drawer>
    </div>
  );
}

export function Gallery() {
  useEffect(() => {
    // Галерея прокручивается, в отличие от основного приложения.
    const els = [document.documentElement, document.body];
    const prev = els.map((e) => e.style.overflow);
    els.forEach((e) => { e.style.overflow = 'auto'; e.style.height = 'auto'; });
    return () => els.forEach((e, i) => { e.style.overflow = prev[i]; });
  }, []);
  return <ToastProvider><Inner /></ToastProvider>;
}

export default Gallery;
