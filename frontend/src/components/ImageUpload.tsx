import React, { useRef, useEffect, useState } from 'react';
import { useEditorStore } from '../store/editorStore';
import { uploadPlanImage, patchPlanDimensions } from '../api';
import { Alert, Button, Card, Dialog, IconImage, IconTrash, IconUpload, NumberField, Spinner } from '../ui';
import './panels.css';

interface ImageUploadProps {
  planId: number;
}

export const ImageUpload: React.FC<ImageUploadProps> = ({ planId }) => {
  const { image, setImage, setRealDimensions, setResolution, realWidth, realHeight, resolution } =
    useEditorStore();

  const fileInputRef = useRef<HTMLInputElement>(null);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [sizeError, setSizeError] = useState<string | null>(null);
  const [confirmDelete, setConfirmDelete] = useState(false);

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
      <Card title="Подложка плана">
        <div className="pn-photo">
          <input ref={fileInputRef} type="file" accept="image/png,image/jpeg" onChange={handleImageUpload}
            className="pn-file" tabIndex={-1} aria-hidden="true" />

          {uploading ? (
            <div className="pn-photo__empty" role="status">
              <Spinner label="" />
              <span className="pn-strong">Загружаем изображение…</span>
              <span>Это может занять несколько секунд</span>
            </div>
          ) : image ? (
            <>
              <img className="pn-photo__thumb" src={image} alt="Подложка плана: загруженное изображение" />
              <div className="pn-photo__actions">
                <Button iconLeft={<IconUpload size={20} />} onClick={pickFile}>Заменить</Button>
                <Button variant="danger" iconLeft={<IconTrash size={20} />} onClick={() => setConfirmDelete(true)}>Удалить</Button>
              </div>
            </>
          ) : (
            <div className="pn-photo__empty">
              <IconImage size={32} />
              <span>Подложка — это скан или фото плана, по которому вы расставляете точки.</span>
              <Button variant="primary" iconLeft={<IconUpload size={20} />} onClick={pickFile}>Загрузить изображение</Button>
              <span className="pn-muted">Форматы: PNG или JPG</span>
            </div>
          )}

          {uploadError && <Alert tone="danger" title="Ошибка загрузки" onClose={() => setUploadError(null)}>{uploadError}</Alert>}
        </div>
      </Card>

      <Card title="Размер и масштаб плана">
        <div className="pn-stack">
          <p className="pn-lead">Укажите реальные размеры помещения — по ним считаются расстояния в маршрутах.</p>
          <div className="pn-grid-2">
            <NumberField label="Ширина" unit="м" min={1} value={realWidth}
              onChange={(e) => setRealDimensions(Number(e.target.value), realHeight)}
              onBlur={(e) => patch({ real_width: Number(e.target.value), real_height: realHeight, resolution })} />
            <NumberField label="Высота" unit="м" min={1} value={realHeight}
              onChange={(e) => setRealDimensions(realWidth, Number(e.target.value))}
              onBlur={(e) => patch({ real_width: realWidth, real_height: Number(e.target.value), resolution })} />
          </div>
          <NumberField label="Точность плана" unit="пикс/м" min={1} value={resolution}
            hint="Сколько пикселей на экране соответствует одному метру. Обычно менять не нужно."
            onChange={(e) => setResolution(Number(e.target.value))}
            onBlur={(e) => patch({ real_width: realWidth, real_height: realHeight, resolution: Number(e.target.value) })} />
          <p className="pn-sum">Размер холста: {Math.round(realWidth * resolution)} × {Math.round(realHeight * resolution)} пикс.</p>
          {sizeError && <Alert tone="danger" onClose={() => setSizeError(null)}>{sizeError}</Alert>}
        </div>
      </Card>

      <Dialog
        open={confirmDelete}
        onClose={() => setConfirmDelete(false)}
        title="Удалить подложку?"
        size="sm"
        footer={
          <>
            <Button data-autofocus onClick={() => setConfirmDelete(false)}>Оставить</Button>
            <Button variant="danger" iconLeft={<IconTrash size={20} />} onClick={() => { setImage(null); setConfirmDelete(false); }}>Да, удалить</Button>
          </>
        }
      >
        <p>Изображение исчезнет с плана. Точки, линии и помещения останутся на месте. Загрузить изображение снова можно в любой момент.</p>
      </Dialog>
    </div>
  );
};
