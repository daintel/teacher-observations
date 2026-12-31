export function normalizeMultipleChoices(value) {
  if (!Array.isArray(value)) return [];
  return [...new Set(value
    .filter(item => typeof item === 'string' && item.trim().length > 0)
    .map(item => item.trim()) )];
}

export function toggleMultipleChoice(value, code) {
  const selected = normalizeMultipleChoices(value);
  return selected.includes(code)
    ? selected.filter(item => item !== code)
    : [...selected, code];
}
