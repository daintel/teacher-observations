import { tr } from './i18n';

export class ApiError extends Error {
  constructor(message: string, public readonly fields: Record<string, string> = {}) {
    super(message);
    this.name = 'ApiError';
  }
}

export async function api<T>(path: string, method = 'GET', data?: unknown): Promise<T> {
  const response = await fetch(path, {
    method,
    headers: data === undefined ? undefined : { 'Content-Type': 'application/json' },
    body: data === undefined ? undefined : JSON.stringify(data),
  });
  const result = response.status === 204 ? null : await response.json();
  if (!response.ok) {
    if (result.detail?.message === 'Complete required fields before sending' && Array.isArray(result.detail.fields)) {
      const fields: string[] = result.detail.fields;
      throw new Error(tr("Заполните все обязательные поля. Не заполнены: {0}{1}.", [fields.slice(0, 5).join('; '), fields.length > 5 ? tr(" и ещё {0}", [fields.length - 5]) : '']));
    }
    if (Array.isArray(result.detail)) {
      const fieldErrors: Record<string, string> = {};
      for (const issue of result.detail) {
        if (!Array.isArray(issue.loc)) continue;
        const path = issue.loc.filter((part: unknown) => part !== 'body' && typeof part !== 'number').join('.');
        if (path) fieldErrors[path] = String(issue.msg ?? tr("Некорректное значение."));
      }
      const firstError = Object.values(fieldErrors)[0];
      throw new ApiError(firstError ? tr("Проверьте поле: {0}", [firstError]) : tr("Проверьте введённые данные и повторите попытку."), fieldErrors);
    }
    const detail = typeof result.detail === 'string'
      ? result.detail
      : tr("Проверьте введённые данные и повторите попытку.");
    const messages: Record<string, string> = {
      'A teacher cannot observe their own lesson': tr("Нельзя выбрать самого себя."),
      'Present students cannot exceed enrolled students': tr("Число присутствующих не должно превышать число студентов по списку."),
      'Lesson end time must be later than start time': tr("Время окончания должно быть позже начала занятия."),
      'Observation date must fall within the academic period and cannot be in the future': tr("Дата должна находиться в выбранном учебном периоде и быть не позже сегодняшнего дня."),
      'The observation has changed. Reload it and try again': tr("Лист был изменён. Обновите страницу и попробуйте снова."),
      'This observation cannot be edited in its current status': tr("Лист нельзя редактировать в текущем статусе."),
      'This teacher cannot perform the selected action': tr("Текущий преподаватель не может выполнить это действие."),
      'A return reason is required': tr("Укажите причину возврата листа."),
      'Only an editable draft can be submitted': tr("Отправить можно только редактируемый черновик."),
      'Only a pending observation can be processed': tr("Лист уже обработан или ещё не отправлен."),
      'Expected a valid attached CMS SignedData container': tr("Сервис получил некорректный контейнер CMS с вложенным документом."),
      'CMS content does not match the prepared PDF': tr("Вложенный документ CMS не совпадает с исходным PDF."),
      'Signing test session is unavailable or expired': tr("Срок тестовой сессии истёк. Подготовьте PDF заново."),
    };
    throw new Error(tr(messages[detail] ?? detail));
  }
  return result as T;
}
