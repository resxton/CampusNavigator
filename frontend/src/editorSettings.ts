import type { EditorSettings } from './types';

export const DEFAULT_SETTINGS: EditorSettings = {
  pointRadius: 6,
  pointColor: '#007AFF',
  pointStrokeColor: '#FFFFFF',
  lineWidth: 2,
  lineColor: '#4A90E2',
  askNames: true,
  polygonVertexRadius: 4,
  polygonVertexColor: '#8E8E93',
  polygonFillColor: '#F2F2F2',
  polygonStrokeColor: '#BDBDBD',
  polygonOpacity: 0.7,
};

/**
 * Настройки плана с сервера поверх значений по умолчанию. План мог быть сохранён более старой версией редактора, когда
 * части полей ещё не было (или поле пришло null/другого типа): без этого `settings.<поле>` = undefined, и экран падал
 * (так не открывался этаж, сохранённый до появления «Цвета рамки точки»). Берём только известные поля с подходящим типом.
 */
export function mergeEditorSettings(saved: unknown): EditorSettings {
  const source = (saved && typeof saved === 'object' ? saved : {}) as Record<string, unknown>;
  const result = { ...DEFAULT_SETTINGS } as Record<string, unknown>;
  for (const [key, fallback] of Object.entries(DEFAULT_SETTINGS)) {
    const value = source[key];
    const sameType = typeof value === typeof fallback;
    const usable = sameType && (typeof value !== 'number' || Number.isFinite(value)) && (typeof value !== 'string' || value !== '');
    result[key] = usable ? value : fallback;
  }
  return result as unknown as EditorSettings;
}
