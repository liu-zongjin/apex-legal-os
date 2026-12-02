import {after, before, beforeEach, test} from 'node:test';
import assert from 'node:assert/strict';
import fs from 'node:fs';
import {Miniflare, convertV4MiniflareOptions} from 'miniflare';
import {adminMessages} from '../src/messages.js';

const origin = 'https://admin.example.test';
let miniflare, env;

before(async () => {
  miniflare = new Miniflare(convertV4MiniflareOptions({
    modules: true, script: 'export default {fetch(){return new Response("ok")}}',
    d1Databases: ['DB'], compatibilityDate: '2026-10-19',
  }));
  env = {DB: await miniflare.getD1Database('DB')};
  const schema = fs.readFileSync(new URL('../migrations/0002_messages.sql', import.meta.url), 'utf8')
    .replace(/^--.*$/gm, '');
  for (const statement of schema.split(';').filter(value => value.trim())) {
    await env.DB.prepare(statement).run();
  }
});
beforeEach(async () => { await env.DB.prepare('DELETE FROM system_messages').run(); });
after(async () => { await miniflare?.dispose(); });

function publish(id, body = '内容') {
  return adminMessages(new Request(origin + '/api/messages', {
    method: 'POST', headers: {'Origin': origin, 'Content-Type': 'application/json', 'Idempotency-Key': id},
    body: JSON.stringify({title: '公告', body}),
  }), env);
}

function withdraw(id) {
  return adminMessages(new Request(origin + '/api/messages/' + id + '/withdraw', {
    method: 'POST', headers: {'Origin': origin},
  }), env);
}

test('concurrent retries share one row and do not republish a withdrawn message', async () => {
  const id = crypto.randomUUID();
  const responses = await Promise.all([publish(id), publish(id, ' 内容 ')]);
  assert.deepEqual(responses.map(response => response.status).sort(), [200, 201]);
  const records = await Promise.all(responses.map(response => response.json()));
  assert.deepEqual(records[0], records[1]);
  assert.equal(records[0].id, id);
  assert.equal((await publish(id, '改动后的内容')).status, 409);
  assert.equal((await publish('invalid')).status, 400);

  assert.equal((await withdraw(crypto.randomUUID())).status, 404);
  assert.equal((await withdraw(id)).status, 200);
  const withdrawn = await (await publish(id)).json();
  assert.ok(withdrawn.withdrawn_at);
  assert.equal((await withdraw(id)).status, 200);
  assert.deepEqual(await (await publish(id)).json(), withdrawn);
});

test('replaying a successful publication still works when the feed is full', async () => {
  const id = crypto.randomUUID();
  const first = await publish(id);
  assert.equal(first.status, 201);
  const rows = Array.from({length: 99}, () => env.DB.prepare(
    'INSERT INTO system_messages(id,title,body,published_at) VALUES(?,?,?,?)',
  ).bind(crypto.randomUUID(), '已发布', '内容', 1));
  await env.DB.batch(rows);

  const repeated = await publish(id);
  assert.equal(repeated.status, 200);
  assert.deepEqual(await repeated.json(), await first.json());
  assert.equal((await publish(crypto.randomUUID())).status, 409);
});
