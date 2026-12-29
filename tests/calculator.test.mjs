import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import vm from 'node:vm';

const html = readFileSync(new URL('../app/static/index.html', import.meta.url), 'utf8');
const script = html.match(/<script>(.*?)<\/script>/s)[1];

function page() {
  const elements = { key: { value: '' } };
  const sections = [...html.matchAll(/<section>(.*?)<\/section>/gs)].map(([, markup]) => {
    const id = markup.match(/id="(.*?)" class="out"/)[1];
    const section = new EventTarget();
    elements[id] = { section };
    section.querySelector = selector => selector === '.out' ? elements[id] : null;
    return section;
  });
  const document = {
    getElementById: id => elements[id],
    querySelectorAll: selector => selector === 'section' ? sections : [],
  };
  const requests = [];
  const fetch = () => new Promise((resolve, reject) => requests.push({ resolve, reject }));
  const run = vm.runInNewContext(script + '\nrun', { document, fetch });
  return { run, requests, ...elements };
}

const success = data => ({ ok: true, json: async () => data });

test('edits clear a displayed result and invalidate pending work only in that section', async () => {
  const { run, requests, o1, o3 } = page();
  const first = run('curb65', {}, 'o1');
  requests[0].resolve(success({ tier: 'high', score: 5, max_score: 5 }));
  await first;
  assert.equal(o1.className, 'out high');
  o1.section.dispatchEvent(new Event('input'));
  assert.equal(o1.className, 'out');
  assert.equal(o1.textContent, '');

  const pending = run('curb65', {}, 'o1');
  const bmi = run('bmi', {}, 'o3');
  o1.section.dispatchEvent(new Event('input'));
  requests[1].resolve(success({ tier: 'low' }));
  requests[2].resolve(success({ bmi: 24.2, category: 'normal' }));
  await Promise.all([pending, bmi]);
  assert.equal(o1.textContent, '');
  assert.equal(o3.textContent, 'BMI 24.2 (normal)');
});

test('late JSON and network failures cannot replace the latest result', async () => {
  const { run, requests, o2 } = page();
  const slow = run('qsofa', {}, 'o2');
  const body = Promise.withResolvers();
  requests[0].resolve({ ok: true, json: () => body.promise });
  await Promise.resolve();
  const failed = run('qsofa', {}, 'o2');
  const current = run('qsofa', {}, 'o2');
  requests[2].resolve(success({ tier: 'high', score: 3, max_score: 3, hint: '' }));
  await current;
  body.resolve({ tier: 'low', score: 0 });
  requests[1].reject(new Error('offline'));
  await Promise.all([slow, failed]);
  assert.match(o2.textContent, /^Score 3\/3/);
  assert.equal(o2.className, 'out high');
});
