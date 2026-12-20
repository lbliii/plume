// Opt-in benchmark only. Execute *only* the two reviewed files from the pinned
// starter with test doubles. This harness is not a sandbox or a Plume importer.
"use strict";

const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const [root, dependencies, schemasPath, guardsPath] = process.argv.slice(2);
const ts = require(path.resolve(dependencies, "typescript"));
const zod = require(path.resolve(dependencies, "zod"));
const read = file => JSON.parse(fs.readFileSync(file, "utf8"));

function pinned(file, hash) {
  const source = fs.readFileSync(path.join(root, file));
  assert.equal(createHash("sha256").update(source).digest("hex"), hash,
    "Unexpected source for " + file);
  return ts.transpileModule(source.toString("utf8"), {
    compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS}
  }).outputText;
}

const middleware = pinned("lib/auth/middleware.ts",
  "5ba9d1628e0238d17258d645f98ca90a36826d6459d49235614b9dedf2d50565");
const actions = pinned("app/(login)/actions.ts",
  "2fbd7a380bbc23c0d46d52c96e395ed85a89454f287aedb6968db7f869f21780");

function load(code, bindings) {
  const exports = {};
  const resolve = name => {
    assert.ok(Object.hasOwn(bindings, name), "Unexpected dependency " + name);
    return bindings[name];
  };
  new Function("require", "exports", code)(resolve, exports);
  return exports;
}

function submit(fields) {
  const form = new FormData();
  for (const [key, value] of Object.entries(fields)) form.set(key, value);
  return form;
}

// Use the real wrappers and schemas but stop where a validated callback begins.
// During the password replay below keep the original callback too.
function setup(mode, trace, fields, stopAtSchema) {
  const record = name => trace.push(name);
  const imports = {
    zod,
    "@/lib/db/queries": {
      getUser: async () => {
        record("viewer");
        return mode === "anonymous" ? null : {id: 7, passwordHash: "stored"};
      },
      getUserWithTeam: async id => {
        assert.equal(id, 7);
        record("team");
        return {teamId: mode === "no-team" ? null : 9};
      }
    },
    "next/navigation": {},
    "next/headers": {},
    "@/lib/payments/stripe": {},
    "@/lib/auth/session": {
      comparePasswords: async (value, stored) => {
        assert.equal(value, fields.currentPassword);
        assert.equal(stored, "stored");
        record("verify");
        return mode !== "wrong-password";
      },
      hashPassword: async value => {
        assert.equal(value, fields.newPassword);
        record("hash");
        return "replacement";
      }
    },
    "drizzle-orm": {eq: (column, id) => [column, id]},
    "@/lib/db/schema": {
      users: {id: "users.id"}, activityLogs: "activityLogs",
      ActivityType: {UPDATE_PASSWORD: "updated"}
    },
    "@/lib/db/drizzle": {db: {
      update(table) {
        assert.equal(table, imports["@/lib/db/schema"].users);
        return {set(values) {
          assert.deepEqual(values, {passwordHash: "replacement"});
          return {where(predicate) {
            assert.deepEqual(predicate, ["users.id", 7]);
            record("update-viewer");
          }};
        }};
      },
      insert(table) {
        assert.equal(table, "activityLogs");
        return {values(entry) {
          assert.deepEqual(entry, {userId: 7, teamId: 9, action: "updated", ipAddress: ""});
          record("audit");
          if (mode === "audit-failure") throw new Error("simulated audit failure");
        }};
      }
    }}
  };
  const wrappers = load(middleware, imports);
  if (stopAtSchema) {
    for (const name of ["validatedAction", "validatedActionWithUser"]) {
      const wrap = wrappers[name];
      wrappers[name] = schema => wrap(schema, async () => true);
    }
  }
  imports["@/lib/auth/middleware"] = wrappers;
  return load(actions, imports);
}

async function main() {
  const schemas = read(schemasPath), guards = read(guardsPath);
  assert.equal(schemas.scope, "schema");
  assert.equal(guards.scope, "comparisons");
  const validators = setup("member", [], {}, true);
  const supported = new Set(["signIn", "signUp", "updatePassword", "deleteAccount",
    "updateAccount", "removeTeamMember", "inviteTeamMember"]);
  const seen = new Set();
  for (const probe of schemas.cases) {
    const name = probe.action.split(":").at(-1);
    assert.ok(supported.has(name) && Object.hasOwn(validators, name));
    const result = await validators[name]({}, submit(probe.form));
    if (probe.accept) assert.equal(result, true);
    else assert.ok(typeof result.error === "string" && result.error.length);
    seen.add(name);
  }
  assert.deepEqual(seen, supported);
  assert.equal(schemas.cases.length, 47);
  assert.equal(guards.cases.length, 3);

  const flows = [];
  const outcomes = new Set();
  async function replay(mode, probe, outcome, expected) {
    assert.equal(probe.action, "server_action:updatePassword");
    const calls = [];
    const {updatePassword} = setup(mode, calls, probe.form, false);
    const result = updatePassword({}, submit(probe.form));
    if (mode === "anonymous") {
      await assert.rejects(result, /^Error: User is not authenticated$/);
    } else {
      const state = await result;
      if (outcome === "updated") assert.ok(state.success && !state.error);
      else {
        const errors = {
          "wrong-password": "Current password is incorrect.",
          reuse: "New password must be different from the current password.",
          mismatch: "New password and confirmation password do not match."
        };
        if (outcome === "invalid") assert.ok(state.error);
        else assert.equal(state.error, errors[outcome]);
      }
    }
    assert.deepEqual(calls, expected);
    // Never serialize the returned state, which can include submitted values.
    flows.push({mode, probe: probe.case, outcome, calls});
  }

  const early = ["viewer", "verify"];
  const update = [...early, "hash", "team", "update-viewer"];
  for (const p of guards.cases) {
    const {currentPassword: a, newPassword: b, confirmPassword: c} = p.form;
    const outcome = a === b ? "reuse" : b !== c ? "mismatch" : "updated";
    assert.equal(outcome === "updated", p.accept);
    outcomes.add(outcome);
    await replay("member", p, outcome, p.accept ? [...update, "audit"] : early);
  }
  assert.deepEqual(outcomes, new Set(["updated", "reuse", "mismatch"]));
  const valid = guards.cases.find(p => p.accept);
  const invalid = schemas.cases.find(p => p.action === valid.action && !p.accept);
  await replay("member", invalid, "invalid", ["viewer"]);
  await replay("anonymous", invalid, "unauthenticated", ["viewer"]);
  await replay("anonymous", valid, "unauthenticated", ["viewer"]);
  await replay("wrong-password", valid, "wrong-password", early);
  await replay("no-team", valid, "updated", update);
  if (process.argv[6] === "--contrast") {
    // Count only. Never log a submitted value or the original response.
    let rejected = 0, returnedInputs = 0;
    for (const probe of guards.cases.filter(p => !p.accept)) {
      const {updatePassword} = setup("member", [], probe.form, false);
      const result = await updatePassword({}, submit(probe.form));
      assert.ok(result.error);
      rejected++;
      if (Object.entries(probe.form).some(([k,v]) => result[k] === v)) returnedInputs++;
    }
    // These are calls observed on the stub, not a database commit trace.
    const calls = [];
    const broken = setup("audit-failure", calls, valid.form, false);
    await assert.rejects(broken.updatePassword({}, submit(valid.form)), /simulated audit failure/);
    assert.deepEqual(calls, [...update, "audit"]);
    console.log(JSON.stringify({rejected, returnedInputs, auditFailureCalls: calls}, null, 2));
    return;
  }
  console.log(JSON.stringify({schemaInputs: schemas.cases.length, flows}, null, 2));
}

// Use the same digest-pinned bindings as the original replay. Output decisions
// and write labels only. Never return the response state or a password.
async function compareGrid() {
  const grid=read(schemasPath);
  const results=[];
  for(const {name,mode,fields} of grid) {
    const trace=[];
    const {updatePassword}=setup(mode,trace,fields,false);
    let outcome;
    try {
      const state=await updatePassword({},submit(fields));
      if(state.success) outcome="updated";
      else if(state.error==="Current password is incorrect.") outcome="wrong-password";
      else if(state.error==="New password must be different from the current password.") outcome="reuse";
      else if(state.error==="New password and confirmation password do not match.") outcome="mismatch";
      else if(state.error && !trace.includes("verify")) outcome="invalid";
      else throw new Error("Unclassified decision");
    } catch(e) {
      if(e.message!=="User is not authenticated") throw e;
      outcome="unauthenticated";
    }
    results.push({name,mode,outcome,update:trace.includes("update-viewer"),audit:trace.includes("audit")});
  }
  console.log(JSON.stringify(results,null,2));
}

(guardsPath === "--grid" ? compareGrid() : main()).catch(() => {
  console.error("Pinned action replay failed. Check file hashes, dependencies and contract decisions.");
  process.exitCode = 1;
});
