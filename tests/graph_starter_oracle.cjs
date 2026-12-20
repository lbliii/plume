// Opt-in reference run only. Pinned reviewed handlers, never arbitrary project code.
// This is not a sandbox. Dependencies must be trusted and outside the checkout.
"use strict";
const assert = require("node:assert/strict");
const {createHash} = require("node:crypto");
const fs = require("node:fs");
const path = require("node:path");
const [root, deps] = process.argv.slice(2);
const ts = require(path.resolve(deps, "typescript"));
const zod = require(path.resolve(deps, "zod"));
assert.equal(ts.version, "5.9.3");
assert.equal(require(path.resolve(deps, "zod/package.json")).version, "3.24.4");

const pins = {
  "app/(login)/actions.ts": "2fbd7a380bbc23c0d46d52c96e395ed85a89454f287aedb6968db7f869f21780",
  "lib/auth/middleware.ts": "5ba9d1628e0238d17258d645f98ca90a36826d6459d49235614b9dedf2d50565",
  "lib/db/queries.ts": "95aaa08514507e3c1f0187d90fac83b5412b2d9b87e3e5ae5e2db6596ddb95a2",
  "lib/payments/actions.ts": "6ef71f8a7259d19c5221e8d051c3ce04d7e33adf43a1715e5bbdbb8c92fcf179",
  "lib/payments/stripe.ts": "80f1aca1eba506807bf1f86b43af6f0d9a88a428f9a2076c38a2af7a0f6fbad6",
  "app/api/stripe/checkout/route.ts": "aad143f390b380af3c1a2691d0060128646a76b03b42efedc10c0a3bbb8fefee",
  "app/api/stripe/webhook/route.ts": "d85b9d95957a0ab6538ef48307f342e172726d70fb9614bfa6c7e7c74ac9de88",
  "app/api/user/route.ts": "f4bb68bb87dc7f91bb6ff0f8493aade34fcd7ab33dea5040e3f09eb10717537b",
  "app/api/team/route.ts": "7651b6a9c8aa06d451b240de812452b63309a19f93657f96bfc450180f28d5bd",
  "middleware.ts": "69373b844c4de8402762e4f0460bb2a71d2fc612f8465428b2843aca1409ed33"
};
const compiled = {};
for (const [file, digest] of Object.entries(pins)) {
  const source = fs.readFileSync(path.join(root, file));
  assert.equal(createHash("sha256").update(source).digest("hex"), digest, file);
  const code = ts.transpileModule(source.toString(), {
    compilerOptions: {target: ts.ScriptTarget.ES2022, module: ts.ModuleKind.CommonJS,
      esModuleInterop: true}
  }).outputText;
  compiled[file] = new Function("require", "exports", "process", "console", code);
}

const login = {email: "owner@example.org", password: "original123"};
const fresh = {...login, email: "fresh@example.org"};
const invite = {email: fresh.email, role: "member"};
const profile = {name: "New Name", email: "new@example.org"};
const change = {currentPassword: login.password, newPassword: "changed123",
  confirmPassword: "changed123"};
const checkout = {priceId: "price_base", redirect: "checkout"};
const cases = [];
function add(action, name, fields = {}, actor = "owner", seed = "") {
  cases.push({action, name, fields, actor, seed});
}
for (const [action, fields] of [["signUp", fresh], ["signIn", login]]) {
  add(action, "normal", fields, "guest");
  add(action, "checkout", {...fields, ...checkout}, "guest");
  add(action, "short", {...fields, password: "short"}, "guest");
  add(action, "bad-email", {...fields, email: "broken"}, "guest");
}
add("signIn", "unknown", fresh, "guest");
add("signIn", "wrong", {...login, password: "wrong123"}, "guest");
add("signUp", "duplicate", login, "guest");
add("signUp", "invited", {...fresh, inviteId: "3"}, "guest", "pending");
add("signUp", "wrong-address", {...fresh, email: profile.email, inviteId: "3"}, "guest", "pending");
add("signUp", "expired", {...fresh, inviteId: "3"}, "guest");
for (const [action, fields] of Object.entries({
  updatePassword: change, updateAccount: profile, inviteTeamMember: invite,
  deleteAccount: {password: login.password}, removeTeamMember: {memberId: "2"},
  checkoutAction: {priceId: checkout.priceId}, customerPortalAction: {}
})) {
  for (const actor of ["owner", "guest", "no-team", "member"]) add(action, actor, fields, actor);
}
add("signOut", "owner");
add("signOut", "no-team", {}, "no-team");
add("updateAccount", "empty", {...profile, name: ""});
add("updateAccount", "long", {...profile, name: "Z".repeat(101)});
add("updateAccount", "wrong-email", {...profile, email: "broken"});
add("updatePassword", "wrong", {...change, currentPassword: "wrong123"});
add("updatePassword", "mismatch", {...change, confirmPassword: login.password});
add("updatePassword", "reuse", {...change, newPassword: login.password,
  confirmPassword: login.password});
add("deleteAccount", "wrong", {password: "wrong123"});
add("inviteTeamMember", "existing", {...invite, email: login.email});
add("inviteTeamMember", "owner-role", {...invite, role: "owner"});
add("inviteTeamMember", "bad-role", {...invite, role: "admin"});
add("inviteTeamMember", "duplicate", invite, "owner", "pending");
add("removeTeamMember", "other-team", {memberId: "3"});
add("customerPortalAction", "paid", {}, "owner", "paid");

for (const route of ["/", "/pricing", "/sign-in", "/sign-up", "/dashboard",
  "/dashboard/general", "/dashboard/security", "/dashboard/activity"]) {
  for (const actor of ["guest", "owner"]) add("page", route + ":" + actor, {route}, actor);
}
for (const route of ["user", "team"]) {
  for (const actor of ["guest", "owner", "no-team"]) add(route, actor, {}, actor);
}
for (const name of ["missing", "invalid", "complete"]) add("checkout", name);
for (const name of ["active", "trialing", "canceled", "unpaid", "past_due",
  "invalid-signature", "unknown-customer"]) add("webhook", name, {}, "guest", "paid");

// Small relational double for the select/leftJoin/filter/limit and mutation subset used here.
function fixture({actor, seed}) {
  const users = [7, 8, 99].map((id, i) => ({id, email: [login.email, "member@example.org",
    "other@example.org"][i], role: i === 1 ? "member" : "owner", passwordHash: login.password}));
  const rows = {users, teams: [{id: 1}, {id: 2}], activityLogs: [], invitations: [],
    teamMembers: users.map(({id, role}, i) => ({id: i+1, userId: id, role, teamId: i===2 ? 2 : 1}))};
  if (actor === "no-team") rows.teamMembers.shift();
  if (seed === "pending") rows.invitations.push({...invite, id: 3, teamId: 1,
    status: "pending", invitedBy: 7});
  if (seed === "paid") Object.assign(rows.teams[0], {stripeCustomerId: "cus",
    stripeProductId: "old", stripeSubscriptionId: "old", planName: "Plus", subscriptionStatus: "active"});
  const schema = {ActivityType: new Proxy({}, {get: (_, k) => k})};
  for (const table of Object.keys(rows)) {
    schema[table] = new Proxy({}, {get: (_, k) => k === "$" ? table : {table, k}});
  }
  const value = (row, col) => col?.$ ? row[col.$] :
    col?.table ? row[col.table]?.[col.k] : col;
  const orm = {
    eq: (a,b) => row => value(row,a) === value(row,b),
    and: (...terms) => row => terms.every(term => term(row)),
    isNull: col => row => value(row,col) == null,
    sql: strings => strings[0].startsWith("CONCAT") ? row => row.email + "-" + row.id + "-deleted" : true
  };
  const db = {
    select(fields) { return {from({$: t}) {
      let data = rows[t].map(x => ({[t]: x}));
      return {
        leftJoin({$: table}, predicate) {
          data = data.flatMap(item => {
            const hits = rows[table].map(x => ({...item,[table]: x})).filter(predicate);
            return hits.length ? hits : [{...item,[table]: null}];
          });
          return this;
        },
        where(predicate) { data = data.filter(predicate); return this; },
        limit(n) { return data.slice(0,n).map(row => !fields ? row[t] :
          Object.fromEntries(Object.entries(fields).map(([key,col]) => [key,value(row,col)]))); }
      };
    }}; },
    insert({$: t}) { return {values(data) {
      const item = {...data,id: Math.max(0,...rows[t].map(x => x.id))+1};
      rows[t].push(item);
      return {returning: () => [item]};
    }}; },
    update({$: t}) { return {set(patch) { return {where(test) {
      for (const item of rows[t]) if (test({[t]:item})) {
        for (const [key,v] of Object.entries(patch)) item[key] = typeof v === "function" ? v(item) : v;
      }
    }}; } }; },
    delete({$: t}) { return {where(test) {rows[t] = rows[t].filter(item => !test({[t]:item}));}}; },
    query: {teamMembers:{findFirst({where}) {
      const member = rows.teamMembers.find(x => where({teamMembers:x}));
      return member && {team: rows.teams.find(t => t.id === member.teamId)};
    }}}
  };
  return {rows, schema, db, orm};
}

async function run(probe) {
  const {action, name, actor, fields} = probe;
  const {rows, schema, db, orm} = fixture(probe);
  let uid = actor === "guest" ? null : actor === "member" ? 8 : 7;
  let session = "none";
  const jar = {
    get: () => uid ? {value: String(uid)} : undefined,
    delete: () => {uid = null; session = "clear";}
  };
  const auth = {
    comparePasswords: (a,b) => a === b, hashPassword: x => x,
    setSession: user => {uid = user.id; session = "set";},
    verifyToken: id => ({user:{id:Number(id)}, expires:"2099-01-01"}),
    signToken: () => "renewed"
  };
  const origin = "https://local.invalid";
  const redirect = to => {throw Object.assign(new Error("redirect"), {to});};
  const response = {
    next: () => ({to:"render",cookies:{set(){},delete(){}}}),
    redirect: url => ({to:url.pathname}),
    json: Response.json.bind(Response)
  };
  const product = {id:"base",name:"Base"};
  class Stripe {
    checkout = {sessions:{
      create: () => ({url:"checkout"}),
      retrieve: id => id === "ok" ? {customer:{id:"cus"},subscription:"sub",client_reference_id:"7"} : {}
    }};
    billingPortal = {configurations:{list: () => ({data:[{id:"config"}]})},
      sessions:{create: () => ({url:"portal"})}};
    subscriptions = {retrieve: () => ({status:"trialing",items:{data:[{price:{product}}]}})};
    webhooks = {constructEvent: (raw,sig) => {
      if (sig !== "fixture") throw new Error("invalid");
      return JSON.parse(raw);
    }};
  }
  const imports = {"next/server":{NextResponse:response}, "next/headers":{cookies:()=>jar},
    "next/navigation":{redirect}, zod, stripe: Stripe, "drizzle-orm":orm,
    "@/lib/auth/session":auth, "@/lib/db/schema":schema, "@/lib/db/drizzle":{db},
    "./drizzle":{db}, "./schema":schema};
  function load(file) {
    const api = {};
    compiled[file](key => {
      assert.ok(Object.hasOwn(imports,key),key);
      return imports[key];
    },api,{env:{BASE_URL:origin}},{error(){},log(){}});
    return api;
  }
  imports["@/lib/db/queries"] = load("lib/db/queries.ts");
  imports["@/lib/auth/middleware"] = load("lib/auth/middleware.ts");
  imports["./stripe"] = imports["@/lib/payments/stripe"] = load("lib/payments/stripe.ts");
  const actions = {...load("app/(login)/actions.ts"), ...load("lib/payments/actions.ts")};
  const url = new URL(fields.route || "/", origin);
  const request = {method:"GET",url:url.href,nextUrl:url,cookies:jar};
  const form = new FormData();
  for (const [key,v] of Object.entries(fields)) form.set(key,v);
  let outcome;
  try {
    if (action === "page") outcome = (await load("middleware.ts").middleware(request)).to;
    else if (action === "user" || action === "team") {
      const res = await load("app/api/"+action+"/route.ts").GET();
      outcome = [res.status,(await res.json())?.id ?? null];
    } else if (action === "checkout") {
      if (name !== "missing") url.searchParams.set("session_id",name === "complete" ? "ok" : "bad");
      outcome = (await load("app/api/stripe/checkout/route.ts").GET(request)).to;
    } else if (action === "webhook") {
      const event = {type:"customer.subscription."+(name === "canceled" ? "deleted":"updated"),
        data:{object:{id:"sub",customer:name === "unknown-customer" ? "none":"cus",
          status:name.includes("-") ? "active":name,items:{data:[{plan:{product}}]}}}};
      const res = await load("app/api/stripe/webhook/route.ts").POST({
        text:()=>JSON.stringify(event),headers:{get:()=>name==="invalid-signature" ? "bad":"fixture"}
      });
      outcome = res.status;
    } else {
      const result = await (action.endsWith("Action") ? actions[action](form) : actions[action]({},form));
      outcome = result?.error ? "reject" : "success";
    }
  } catch (e) {
    if (e.to) outcome = e.to;
    else if (e.message === "User is not authenticated" || e.message === "Team not found") outcome = "reject";
    else throw e;
  }
  // Compare stable facts only. Never emit stored credentials, cookies or provider tokens.
  return {probe, expected:{outcome,session,
    users:rows.users.map(u=>[u.id,u.name || "",u.email,!!u.deletedAt,u.passwordHash !== login.password,u.role]),
    teams:rows.teams.map(t=>[t.id,!!t.stripeCustomerId,!!t.stripeSubscriptionId,!!t.stripeProductId,
      t.planName || "",t.subscriptionStatus || ""]),
    members:rows.teamMembers.map(m=>[m.userId,m.teamId,m.role]),
    invites:rows.invitations.map(i=>[i.email,i.teamId,i.invitedBy,i.role,i.status]),
    audit:rows.activityLogs.map(l=>[l.action,l.teamId,l.userId])}};
}
(async () => {
  for (const probe of cases) console.log(JSON.stringify(await run(probe)));
})().catch(error => {console.error(error); process.exitCode = 1;});
