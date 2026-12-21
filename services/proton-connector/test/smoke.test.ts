import assert from "node:assert/strict";
import test from "node:test";
import { APP_VERSION_HEADER } from "../src/index.js";

test("exports expected Proton app version header", () => {
  assert.equal(APP_VERSION_HEADER, "external-drive-protonphotohub@0.1.0");
});
