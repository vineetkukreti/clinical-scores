const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

const html = fs.readFileSync(path.join(__dirname, '../app/static/index.html'), 'utf8');
const elements = {key: {value: ''}};
const sections = [...html.matchAll(/<section>([\s\S]*?)<\/section>/g)].map(([, markup]) => {
  const [, id] = markup.match(/id="([^"]+)" class="out"/);
  elements[id] = {};
  return {
    id,
    querySelector(selector) {
      assert.equal(selector, '.out');
      return elements[id];
    },
    addEventListener(event, handler) { this[event] = handler; },
  };
});

const requests = [];
const page = {
  document: {
    querySelectorAll(selector) {
      assert.equal(selector, 'section');
      return sections;
    },
    getElementById: id => elements[id],
  },
  fetch: () => new Promise((resolve, reject) => requests.push({resolve, reject})),
};
vm.runInNewContext(html.match(/<script>([\s\S]*?)<\/script>/)[1], page);

async function check() {
  const [first, second] = sections;
  const out = elements[first.id];
  const start = () => page.run('curb65', {}, first.id);
  const response = {ok: true, json: async () => ({score: 5, max_score: 5, tier: 'high'})};

  const old = start();
  const latest = start();
  requests[1].resolve(response);
  await latest;
  second.input();
  assert.equal(out.className, 'out high');
  assert.match(out.textContent, /5\/5/);
  const displayed = out.textContent;
  requests[0].reject(new Error('late failure'));
  await old;
  assert.equal(out.textContent, displayed);

  first.input();
  assert.equal(out.textContent, '');
  assert.equal(out.className, 'out');

  const stale = start();
  first.input();
  requests[2].resolve(response);
  await stale;
  assert.equal(out.textContent, '');
  assert.equal(out.className, 'out');
}

check().catch(error => { console.error(error); process.exitCode = 1; });
