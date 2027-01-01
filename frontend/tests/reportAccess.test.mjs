import { before, after, test } from 'node:test';
import assert from 'node:assert/strict';
import { mkdtemp, rm } from 'node:fs/promises';
import { dirname, join, resolve } from 'node:path';
import { fileURLToPath, pathToFileURL } from 'node:url';
import { createElement } from 'react';
import { renderToStaticMarkup } from 'react-dom/server';
import { build } from 'esbuild';

const root = fileURLToPath(new URL('../', import.meta.url));
const dependencies = resolve(root, 'node_modules');
let temporary;
let Reports;
let Admin;

before(async () => {
  temporary = await mkdtemp(join(dependencies, '.report-access-'));
  await build({
    entryPoints: [join(root, 'src/Reports.tsx'), join(root, 'src/Admin.tsx')],
    outdir: temporary, outExtension: {'.js':'.mjs'}, bundle: true,
    platform: 'node', format: 'esm', packages: 'external', jsx: 'automatic',
  });
  ({ Reports } = await import(pathToFileURL(join(temporary, 'Reports.mjs')).href));
  ({ Admin } = await import(pathToFileURL(join(temporary, 'Admin.mjs')).href));
});

after(async () => {
  if (temporary) {
    assert.equal(dirname(temporary), dependencies);
    await rm(temporary, {recursive:true, force:true});
  }
});

test('unit leaders receive the report history without report creation controls', () => {
  const markup = renderToStaticMarkup(createElement(Reports, {periods:[], departments:[], canCreate:false}));
  assert.match(markup, /История отчётов/);
  assert.match(markup, /только своего подразделения/);
  assert.doesNotMatch(markup, /<form|Сформировать общий отчёт|Сформировать отчёт/);
});

test('administrators retain the report creation form', () => {
  const markup = renderToStaticMarkup(createElement(Reports, {periods:[], departments:[], canCreate:true}));
  assert.match(markup, /<form/);
  assert.match(markup, /Сформировать общий отчёт/);
});

test('report notification opens a read-only reports tab for a leader', () => {
  const markup = renderToStaticMarkup(createElement(Admin, {
    userId:'test-leader', canManage:false, demoMode:false, reportId:'test-report', onContextChanged:()=>{},
  }));
  assert.match(markup, /Отчёты/);
  assert.match(markup, /История отчётов/);
  assert.match(markup, /только своего подразделения/);
  assert.doesNotMatch(markup, /Сформировать общий отчёт|Пользователи|Журнал действий/);
});
