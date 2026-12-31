import test from 'node:test';
import assert from 'node:assert/strict';
import { normalizeMultipleChoices, toggleMultipleChoice } from '../src/multiSelect.js';

test('empty checkbox data starts with no selected values', () => {
  assert.deepEqual(normalizeMultipleChoices(undefined), []);
  assert.deepEqual(normalizeMultipleChoices(['', '  ']), []);
});

test('mixed legacy values keep all selected choices and discard blanks', () => {
  assert.deepEqual(normalizeMultipleChoices(['', 'research', ' ', 'prof_tools']), ['research', 'prof_tools']);
});

test('checking and unchecking options never creates an empty choice', () => {
  assert.deepEqual(toggleMultipleChoice([''], 'research'), ['research']);
  assert.deepEqual(toggleMultipleChoice(['', 'research'], 'pair'), ['research', 'pair']);
  assert.deepEqual(toggleMultipleChoice(['', 'research'], 'research'), []);
});
