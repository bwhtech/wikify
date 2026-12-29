import assert from "node:assert/strict";
import { test } from "node:test";
import { send } from "../src/utils/send.js";

test("send passes the params on and returns the data", async () => {
  const call = { submit: async (params) => ({ got: params }) };
  assert.deepEqual(await send(call, { name: "a" }), { got: { name: "a" } });
});

test("send resolves to null when the call fails", async () => {
  const call = { submit: () => Promise.reject(new Error("Not permitted")) };
  assert.equal(await send(call), null);
});
