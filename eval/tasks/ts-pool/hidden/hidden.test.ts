import { test } from "node:test";
import assert from "node:assert/strict";
import { runPool } from "./pool.ts";

const sleep = (ms: number) => new Promise((r) => setTimeout(r, ms));

test("order, limit and values", async () => {
  let running = 0, peak = 0;
  const mk = (v: number, ms: number) => async () => { running++; peak = Math.max(peak, running); await sleep(ms); running--; return v; };
  const res = await runPool([mk(1, 30), mk(2, 5), mk(3, 15), mk(4, 1), mk(5, 10)], { concurrency: 2 });
  assert.deepEqual(res.map((r) => (r as any).value), [1, 2, 3, 4, 5]);
  assert.equal(peak, 2);
});

test("start order", async () => {
  const started: number[] = [];
  await runPool([0, 1, 2, 3].map((i) => async () => { started.push(i); await sleep(5); return i; }), { concurrency: 1 });
  assert.deepEqual(started, [0, 1, 2, 3]);
});

test("retries and rejections", async () => {
  let n = 0;
  const flaky = async () => { n++; if (n < 3) throw new Error("x" + n); return "ok"; };
  const always = async () => { throw new Error("nope"); };
  const res = await runPool([flaky, always], { retries: 2, concurrency: 1 });
  assert.deepEqual(res[0], { status: "fulfilled", value: "ok" });
  assert.equal(res[1].status, "rejected");
  assert.equal((res[1] as any).reason.message, "nope");
  const sync = () => { throw new Error("sync"); };
  const r2 = await runPool([sync as any], {});
  assert.equal(r2[0].status, "rejected");
});

test("progress", async () => {
  const calls: number[][] = [];
  await runPool([async () => 1, async () => { throw 1; }, async () => 3], { onProgress: (d, t) => calls.push([d, t]) });
  assert.deepEqual(calls, [[1, 3], [2, 3], [3, 3]]);
});

test("validation and empty", async () => {
  assert.deepEqual(await runPool([]), []);
  for (const opts of [{ concurrency: 0 }, { concurrency: 1.5 }, { retries: -1 }]) {
    await assert.rejects(runPool([async () => 1], opts), RangeError);
  }
});

test("abort", async () => {
  const ac = new AbortController(); const started: number[] = [];
  const tasks = [0, 1, 2, 3, 4].map((i) => async () => { started.push(i); await sleep(20); return i; });
  const p = runPool(tasks, { concurrency: 2, signal: ac.signal });
  setTimeout(() => ac.abort(new Error("stop")), 5);
  await assert.rejects(p, /stop/);
  await sleep(60);
  assert.deepEqual(started, [0, 1]);
  const pre = new AbortController(); pre.abort(new Error("early")); let ran = false;
  await assert.rejects(runPool([async () => { ran = true; }], { signal: pre.signal }), /early/);
  assert.equal(ran, false);
});
