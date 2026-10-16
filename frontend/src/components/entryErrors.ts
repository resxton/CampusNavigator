/** Человекочитаемые тексты ошибок для экранов входа и выбора этажа. */

function isNetworkError(err: unknown): boolean {
  const msg = (err as Error)?.message ?? '';
  return err instanceof TypeError || /failed to fetch|networkerror|load failed/i.test(msg);
}

function serverDetail(text: string): string {
  try {
    const parsed = JSON.parse(text) as { detail?: unknown };
    if (typeof parsed.detail === 'string') return parsed.detail;
  } catch { /* не JSON */ }
  return text.length > 160 ? '' : text.trim();
}

export function describeLoginError(err: unknown): string {
  if (isNetworkError(err)) return 'Нет связи с сервером. Проверьте подключение к интернету и попробуйте ещё раз.';
  const msg = (err as Error)?.message ?? '';
  const m = msg.match(/\((\d{3})\):\s*([\s\S]*)$/);
  if (!m) return 'Не удалось войти. Попробуйте ещё раз.';
  const code = Number(m[1]);
  if (code === 400 || code === 401 || code === 403 || code === 422) {
    return 'Неверный email или пароль. Проверьте данные и попробуйте снова.';
  }
  if (code >= 500) return `Сервер временно недоступен (код ${code}). Попробуйте через минуту.`;
  const detail = serverDetail(m[2]);
  return detail ? `Не удалось войти (код ${code}): ${detail}` : `Не удалось войти (код ${code}).`;
}

export function describeLoadError(err: unknown): string {
  if (isNetworkError(err)) return 'Нет связи с сервером. Проверьте подключение к интернету.';
  const msg = (err as Error)?.message ?? '';
  const m = msg.match(/→\s*(\d{3})/);
  if (m) {
    const code = Number(m[1]);
    if (code === 401 || code === 403) return 'Сессия закончилась. Обновите страницу и войдите снова.';
    if (code >= 500) return `Сервер временно недоступен (код ${code}).`;
    return `Сервер вернул ошибку (код ${code}).`;
  }
  return 'Произошла непредвиденная ошибка.';
}

export function describeCreateError(err: unknown): string {
  if (isNetworkError(err)) return 'Нет связи с сервером. Попробуйте ещё раз.';
  const msg = (err as Error)?.message ?? '';
  const m = msg.match(/→\s*(\d{3}):\s*([\s\S]*)$/);
  if (m) {
    const code = Number(m[1]);
    if (code === 401 || code === 403) return 'Сессия закончилась. Обновите страницу и войдите снова.';
    if (code === 409) return 'Такое название уже существует.';
    if (code >= 500) return `Сервер временно недоступен (код ${code}).`;
    const detail = serverDetail(m[2]);
    return detail ? `Не удалось создать (код ${code}): ${detail}` : `Не удалось создать (код ${code}).`;
  }
  return 'Не удалось создать. Попробуйте ещё раз.';
}
