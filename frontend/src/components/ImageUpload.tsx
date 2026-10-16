import React, { useRef, useEffect, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { uploadPlanImage, patchPlanDimensions } from '../api';
import { Alert, Button, Dialog, IconImage, IconTrash, IconUpload, NumberField, Section, Spinner } from '../ui';
import './panels.css';

interface ImageUploadProps {
  planId: number;
}

export const ImageUpload: React.FC<ImageUploadProps> = ({ planId }) => {
  const { image, setImage, setRealDimensions, setPlanScale, realWidth, realHeight, resolution } =
    useEditorStore();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [sizeError, setSizeError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);
  // Черновики полей: пока в поле пусто или 0, холст и точки не трогаем (иначе всё схлопнется)
  const [draft, setDraft] = useState<{ w?: string; h?: string; r?: string }>({});
  const typed = (key: 'w' | 'h' | 'r', raw: string) => {
    setDraft(d => ({ ...d, [key]: raw }));
    const n = Number(raw);
    if (!raw.trim() || !Number.isFinite(n) || n <= 0) return;
    setPlanScale(key === 'w' ? n : realWidth, key === 'h' ? n : realHeight, key === 'r' ? n : resolution);
  };
  const commit = (key: 'w' | 'h' | 'r') => {
    setDraft(d => ({ ...d, [key]: undefined }));
    const s = useEditorStore.getState();
    patch({ real_width: s.realWidth, real_height: s.realHeight, resolution: s.resolution });
  };

  // Reset file input when image is cleared from store
  useEffect(() => {
    if (!image && fileInputRef.current) {
      fileInputRef.current.value = '';
    }
  }, [image]);

  const handleImageUpload = async (e: React.ChangeEvent<HTMLInputElement>) => {
    const file = e.target.files?.[0];
    if (!file) return;

    setUploadError(null);
    setUploading(true);
    // Use a local object URL only to read image dimensions for aspect-ratio adjustment.
    // The actual image is uploaded to the server — we store its URL, not base64.
    const localUrl = URL.createObjectURL(file);
    const img = new window.Image();
    img.onload = async () => {
      URL.revokeObjectURL(localUrl);
      const aspectRatio = img.height / img.width;
      setRealDimensions(realWidth, Math.round(realWidth * aspectRatio * 100) / 100);
      try {
        const { photo_url } = await uploadPlanImage(planId, file);
        setImage(photo_url);
      } catch (err) {
        setUploadError(`Не удалось загрузить изображение: ${(err as Error).message}. Проверьте соединение и попробуйте ещё раз.`);
      } finally {
        setUploading(false);
      }
    };
    img.onerror = () => {
      URL.revokeObjectURL(localUrl);
      setUploading(false);
      setUploadError('Не удалось прочитать файл. Выберите изображение в формате PNG или JPG.');
    };
    img.src = localUrl;
    // Reset input so the same file can be re-selected
    e.target.value = '';
  };

  const patch = (dims: { real_width: number; real_height: number; resolution: number }) => {
    setSizeError(null);
    patchPlanDimensions(planId, dims).catch((err: Error) =>
      setSizeError(`Размеры не сохранились: ${err.message}. Они останутся в редакторе, но на сервере не обновятся.`));
  };

  const pickFile = () => fileInputRef.current?.click();

  return (
    <div className="pn-inspector">
      <Section title="Подложка">
        <div className="pn-photo">
          <input ref={fileInputRef} type="file" accept="image/png,image/jpeg" onChange={handleImageUpload}
            className="pn-file" tabIndex={-1} aria-hidden="true" />

          {uploading ? (
            <div className="pn-photo__empty" role="status">
              <Spinner label="" />
              <span className="pn-photo__text"><b>Загружаем изображение…</b><span>Это может занять несколько секунд</span></span>
            </div>
          ) : image ? (
            <>
              <img className="pn-photo__thumb" src={image} alt="Подложка плана: загруженное изображение" />
              <div className="pn-photo__actions">
                <Button variant="subtle" iconLeft={<IconUpload size={18} />} onClick={pickFile}>Заменить</Button>
                <Button variant="danger" iconLeft={<IconTrash size={18} />} onClick={() => setConfirmDelete(true)}>Удалить</Button>
              </div>
            </>
          ) : (
            <>
              <div className="pn-photo__empty">
                <IconImage size={24} />
                <span className="pn-photo__text"><b>Скан или фото плана</b><span>По нему расставляются точки. PNG или JPG.</span></span>
              </div>
              <Button variant="subtle" fullWidth iconLeft={<IconUpload size={18} />} onClick={pickFile}>Загрузить изображение</Button>
            </>
          )}

          {uploadError && <Alert tone="danger" title="Ошибка загрузки" onClose={() => setUploadError(null)}>{uploadError}</Alert>}
        </div>
      </Section>

      <Section title="Размер и масштаб">
        <p className="pn-muted">Реальные размеры помещения — по ним считаются расстояния в маршрутах.</p>
        <div className="pn-grid-2">
          <NumberField label="Ширина" unit="м" min={1} value={draft.w ?? realWidth}
            onChange={(e) => typed('w', e.target.value)} onBlur={() => commit('w')} />
          <NumberField label="Высота" unit="м" min={1} value={draft.h ?? realHeight}
            onChange={(e) => typed('h', e.target.value)} onBlur={() => commit('h')} />
        </div>
        <NumberField label="Точность плана" unit="пикс/м" min={1} value={draft.r ?? resolution}
          hint="Сколько пикселей соответствует одному метру. При изменении точки сдвигаются вместе с планом."
          onChange={(e) => typed('r', e.target.value)} onBlur={() => commit('r')} />
        <p className="pn-sum">Размер холста: <b>{Math.round(realWidth * resolution)} × {Math.round(realHeight * resolution)}</b> пикс.</p>
        {sizeError && <Alert tone="danger" onClose={() => setSizeError(null)}>{sizeError}</Alert>}
      </Section>

      <Dialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Удалить подложку?"
        size="sm"
        footer={
          <>
            <Button variant="ghost" data-autofocus onClick={() => setConfirmDelete(false)}>Оставить</Button>
            <Button variant="danger" solid iconLeft={<IconTrash size={18} />} onClick={() => { setImage(null); setConfirmDelete(false); }}>Да, удалить</Button>
          </>
        }
      >
        <p>Изображение исчезнет с плана. Точки, линии и помещения останутся на месте. Загрузить изображение снова можно в любой момент.</p>
      </Dialog>
    </div>
  );
};
