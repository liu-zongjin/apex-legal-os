import {test} from 'node:test';
import assert from 'node:assert/strict';
import {syncSourceTraffic} from '../src/source-traffic.js';

test('saves complete traffic in one batch and preserves history on API failure', async()=>{
  const original=globalThis.fetch; let calls=0, batches=[];
  const entry={timestamp:'2026-11-10T00:00:00Z',count:4,uniques:2};
  const env={SOURCE_TRAFFIC_TOKEN:'fixture',DB:{prepare(sql){return {bind(...args){return {sql,args}}}},async batch(rows){batches.push(rows)}}};
  try {
    globalThis.fetch=async url=>{calls++;const key=url.split('/').at(-1);return new Response(JSON.stringify(key==='views'||key==='clones'?{count:4,uniques:2,[key]:[entry]}:[]));};
    await syncSourceTraffic(env);
    assert.equal(calls,4);assert.equal(batches.length,1);assert.equal(batches[0].length,2);
    globalThis.fetch=async()=>new Response('',{status:403});
    await assert.rejects(syncSourceTraffic(env),/403/);assert.equal(batches.length,1);
  } finally {globalThis.fetch=original;}
});

test('saves independent and empty GitHub series without writing unpaired daily counts', async()=>{
  const original=globalThis.fetch;
  const batches=[];
  const row=day=>({timestamp:`2026-11-${day}T00:00:00Z`,count:4,uniques:2});
  const series={
    views:{count:8,uniques:4,views:[row(10),row(11)]},
    clones:{count:8,uniques:4,clones:[row(11),row(12)]},
  };
  const env={SOURCE_TRAFFIC_TOKEN:'fixture',DB:{prepare(sql){return {bind(...args){return {sql,args}}}},async batch(rows){batches.push(rows)}}};
  try {
    globalThis.fetch=async url=>Response.json(series[url.split('/').at(-1)]||[]);
    await syncSourceTraffic(env);
    const [daily,latest]=batches[0];
    assert.equal(batches[0].length,2);
    assert.deepEqual(daily.args.slice(0,5),['2026-11-11',4,2,4,2]);
    assert.deepEqual(JSON.parse(latest.args[0]),{...series,referrers:[],paths:[]});

    series.views={count:0,uniques:0,views:[]};
    series.clones={count:0,uniques:0,clones:[]};
    await syncSourceTraffic(env);
    assert.equal(batches[1].length,1);
    assert.deepEqual(JSON.parse(batches[1][0].args[0]),{...series,referrers:[],paths:[]});
  } finally {globalThis.fetch=original;}
});
