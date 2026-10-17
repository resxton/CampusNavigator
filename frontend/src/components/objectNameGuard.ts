import type { ObjectNameTakenInfo } from '../api';

/** Пользователь отказался создавать помещение с уже занятым названием. */
export class NameDeclinedError extends Error {
  constructor(name: string) {
    super(`Название «${name}» уже занято в этой структуре. Измените его или создайте помещение с таким же названием осознанно.`);
    this.name = 'NameDeclinedError';
  }
}

export function duplicateQuestion(name: string, info: ObjectNameTakenInfo): string {
  const where = [...new Set(info.existing.map(e => e.floor_name))].join(', ');
  return `Помещение «${name.trim()}» уже есть в этой структуре (${where}). Поиск по такому названию станет неоднозначным.\n\nСоздать ещё одно с таким же названием?`;
}

export interface GuardIo<D, R> {
  create: (data: D & { allow_duplicate?: boolean }) => Promise<R>;
  /** Разбор ошибки: информация о занятом названии или null, если это другая ошибка. */
  taken: (err: unknown) => ObjectNameTakenInfo | null;
  confirm: (message: string) => boolean;
}

/**
 * Создаёт помещение; если название уже занято в структуре (409 object_name_taken), спрашивает подтверждение и только
 * после «Да» создаёт дубль. Отказ — NameDeclinedError (ничего не создано); любая другая ошибка пробрасывается как есть.
 */
export async function createGuarded<D extends { name: string }, R>(data: D, io: GuardIo<D, R>): Promise<R> {
  try {
    return await io.create(data);
  } catch (e) {
    const taken = io.taken(e);
    if (!taken) throw e;
    if (!io.confirm(duplicateQuestion(data.name, taken))) throw new NameDeclinedError(data.name.trim());
    return io.create({ ...data, allow_duplicate: true });
  }
}
