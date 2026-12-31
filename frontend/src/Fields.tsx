import type { CatalogEntry, Field, Language, Observation, Teacher } from './types';
import { normalizeMultipleChoices, toggleMultipleChoice } from './multiSelect.js';

type Change = (field: string, value: unknown) => void;

const fieldText = {
  RU: { enrolled: 'По списку', present: 'Присутствует', start: 'Начало', end: 'Окончание', other: 'Уточните', point: 'Пункт' },
  KZ: { enrolled: 'Тізім бойынша', present: 'Қатысқаны', start: 'Басталуы', end: 'Аяқталуы', other: 'Нақтылаңыз', point: 'Тармақ' },
  EN: { enrolled: 'Enrolled', present: 'Present', start: 'Start time', end: 'End time', other: 'Please specify', point: 'Item' },
};

interface FieldProps {
  field: Field;
  draft: Observation;
  teachers: Teacher[];
  catalogs: CatalogEntry[];
  disabled: boolean;
  onChange: Change;
  error?: string;
}

export function FieldEditor({ field, draft, teachers, catalogs, disabled, onChange, error }: FieldProps) {
  const language = draft.language;
  const texts = fieldText[language];
  const value = draft[field.code];
  const label = field.label[language];
  const stringValue = typeof value === 'string' ? value : '';
  const labelId = `field-${field.code}`;
  const required = field.required ? <span className="required"> *</span> : null;
  const selectOther = field.otherTextField && (Array.isArray(value) ? value.includes('other') : value === 'other');
  const suggestions = catalogs.filter(entry => entry.kind === field.code);

  if (field.type === 'single' || field.type === 'multiple') {
    const multiple = field.type === 'multiple';
    const selected: string[] = multiple
      ? normalizeMultipleChoices(value)
      : [stringValue];
    return (
      <fieldset className="form-field choice-field" disabled={disabled}>
        <legend>{label}{required}</legend>
        <div className={`choice-grid ${field.code === 'conclusion' ? 'choice-stack' : ''}`}>
          {field.options?.map(option => (
            <label key={option.code} className={`choice ${selected.includes(option.code) ? 'chosen' : ''}`}>
              <input type={multiple ? 'checkbox' : 'radio'} name={field.code} value={option.code}
                checked={selected.includes(option.code)} onChange={() => {
                  if (multiple) {
                    onChange(field.code, toggleMultipleChoice(selected, option.code));
                  } else {
                    onChange(field.code, option.code);
                  }
                }} />
              <span>{option.label[language]}</span>
            </label>
          ))}
        </div>
        {selectOther && field.otherTextField && (
          <input className="input other-input" aria-label={texts.other} placeholder={texts.other}
            value={String(draft[field.otherTextField] ?? '')}
            onChange={event => onChange(field.otherTextField!, event.target.value)} />
        )}
        {error && <div className="field-error" role="alert">{error}</div>}
      </fieldset>
    );
  }

  if (field.type === 'attendance' || field.type === 'time_interval') {
    const attendance = field.type === 'attendance';
    const keys = attendance ? ['enrolled', 'present'] as const : ['start', 'end'] as const;
    const values = (value ?? {}) as Record<string, string | number | null>;
    return (
      <fieldset className="form-field" disabled={disabled}>
        <legend>{label}{required}</legend>
        <div className="pair-inputs">
          {keys.map(key => (
            <label key={key} className="sub-label">{texts[key]}
              <input className="input" type={attendance ? 'number' : 'time'} min={attendance ? 0 : undefined}
                value={values[key] ?? ''} onChange={event => {
                  const next = event.target.value;
                  onChange(field.code, { ...values, [key]: next === '' ? null : attendance ? Number(next) : next });
                }} />
            </label>
          ))}
        </div>
      {error && <div className="field-error" role="alert">{error}</div>}
      </fieldset>
    );
  }

  if (field.type === 'text_list') {
    const entries = Array.isArray(value) ? value as string[] : [];
    return (
      <fieldset className="form-field" disabled={disabled}>
        <legend>{label}{required}</legend>
        <div className="text-list">
          {[0, 1, 2].map(index => (
            <label className="numbered-input" key={index}>
              <span>{index + 1}</span>
              <textarea className="input" rows={2} aria-label={`${texts.point} ${index + 1}`} value={entries[index] ?? ''}
                onChange={event => {
                  const next = Array.from({ length: Math.max(entries.length, index + 1) }, (_, i) => entries[i] ?? '');
                  next[index] = event.target.value;
                  onChange(field.code, next);
                }} />
            </label>
          ))}
        </div>
      </fieldset>
    );
  }

  return (
    <label className={`form-field ${field.code === 'purpose' || field.code === 'lessonTopic' ? 'wide-field' : ''}`} htmlFor={labelId}>
      <span>{label}{required}</span>
      {field.type === 'reference' ? (
        <select className="input" id={labelId} value={stringValue} disabled={disabled} onChange={event => onChange(field.code, event.target.value)}>
          {teachers.filter(teacher => teacher._id !== draft.observerId).map(teacher => (
            <option key={teacher._id} value={teacher._id}>{teacher.fullName}</option>
          ))}
        </select>
      ) : field.code === 'purpose' ? (
        <textarea id={labelId} className="input" rows={4} value={stringValue} disabled={disabled}
          onChange={event => onChange(field.code, event.target.value)} />
      ) : (
        <input className="input" id={labelId} type={field.type === 'date' ? 'date' : 'text'} disabled={disabled} list={suggestions.length ? labelId+'-options' : undefined}
          value={field.type === 'date' ? stringValue.slice(0, 10) : stringValue}
          onChange={event => onChange(field.code, field.type === 'date' && !event.target.value ? null : event.target.value)} />
      )}
      {!!suggestions.length && <datalist id={labelId+'-options'}>{suggestions.map(entry => <option key={entry._id} value={entry.name[language]}>{entry.code}</option>)}</datalist>}
      {error && <div className="field-error" role="alert">{error}</div>}
    </label>
  );
}

export function fieldComplete(field: Field, draft: Observation) {
  if (!field.required) return true;
  if (field.type === 'score') return draft.scores?.[field.code] != null;
  const value = draft[field.code];
  if (field.type === 'attendance') {
    const counts = value as { enrolled?: number | null; present?: number | null } | undefined;
    return counts?.enrolled != null && counts?.present != null;
  }
  if (field.type === 'time_interval') {
    const interval = value as { start?: string; end?: string } | undefined;
    return Boolean(interval?.start && interval.end);
  }
  if (Array.isArray(value)) return value.some(item => typeof item === 'string' && item.trim());
  return typeof value === 'string' && Boolean(value.trim());
}
