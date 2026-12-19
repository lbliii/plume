// Independent transcription of the seven input shapes at the benchmark revision.
// Only this test harness imports Zod. The app and its helpers never execute here.
"use strict";
const fs = require("node:fs");
const path = require("node:path");
const assert = require("node:assert/strict");
const {z} = require(path.resolve(process.argv[2]));
const {cases} = JSON.parse(fs.readFileSync(process.argv[3], "utf8"));
const password = z.string().min(8).max(100);
const rules = {
  signIn: {email:z.string().email().min(3).max(255), password},
  signUp: {email:z.string().email(), password:z.string().min(8), inviteId:z.string().optional()},
  updatePassword: {currentPassword:password,newPassword:password,confirmPassword:password},
  deleteAccount: {password},
  updateAccount: {name:z.string().min(1).max(100),email:z.string().email()},
  removeTeamMember: {memberId:z.number()},
  inviteTeamMember: {email:z.string().email(),role:z.enum(["member","owner"])}
};
const controls = {
  shorterPassword: ["signIn","password",z.string().min(7).max(100)],
  numericCoercion: ["removeTeamMember","memberId",z.coerce.number()],
  requiredInvite: ["signUp","inviteId",z.string()],
  missingEmailCheck: ["updateAccount","email",z.string()],
  missingOwner: ["inviteTeamMember","role",z.enum(["member"])]
};
const covered = new Set();
function failures(change) {
  const failed = [];
  for (const probe of cases) {
    const name = probe.action.split(":").at(-1);
    assert.ok(Object.hasOwn(rules,name));
    covered.add(name);
    const fields = {...rules[name]};
    if (change && change[0]===name) fields[change[1]]=change[2];
    const form = new FormData();
    for(const [field,value] of Object.entries(probe.form)) form.set(field,value);
    if(z.object(fields).safeParse(Object.fromEntries(form)).success!==probe.accept) {
      failed.push([name,probe.case]);
    }
  }
  return failed;
}
assert.deepEqual(failures(),[]);
assert.equal(covered.size,Object.keys(rules).length);
const mutations = {};
for (const [key,change] of Object.entries(controls)) {
  mutations[key]=failures(change);
  assert.ok(mutations[key].length,key);
}
const report={matched:cases.length,schemas:covered.size,mutations};
if (process.argv[4]) {
  const checks = JSON.parse(fs.readFileSync(process.argv[4], "utf8"));
  assert.equal(checks.scope,"comparisons");
  assert.equal(checks.cases.length,3);
  function disagreements(ignore) {
    return checks.cases.filter(({form,action,accept})=>{
      assert.equal(action,"server_action:updatePassword");
      const {currentPassword,newPassword,confirmPassword}=z.object(rules.updatePassword).parse(form);
      return ((ignore==="reuse" || currentPassword!==newPassword) &&
              (ignore==="confirm" || confirmPassword===newPassword))!==accept;
    }).map(c=>c.case);
  }
  assert.deepEqual(disagreements(),[]);
  for(const key of ["reuse","confirm"]){
    mutations[key]=disagreements(key);
    assert.equal(mutations[key].length,1);
  }
  assert.notDeepEqual(mutations.reuse,mutations.confirm);
  report.comparisons=checks.cases.length;
}
console.log(JSON.stringify(report,null,2));
