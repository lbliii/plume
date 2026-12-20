// Bounded syntax facts for behavioral inference. Never serialize source text,
// string literals or a result object. Cross-file proof belongs to Python.
"use strict";
module.exports = function policy(ts, file, line) {
  const K = ts.SyntaxKind;
  const id = x => x && ts.isIdentifier(x) ? x.text : null;
  const call = x => x && ts.isCallExpression(x) && !x.questionDotToken;
  const prop = x => x && ts.isPropertyAccessExpression(x) && !x.questionDotToken;
  const ref = x => prop(x) && id(x.expression) ? [id(x.expression), x.name.text] : null;
  const member = (x, obj, key) => !!obj && prop(x) && id(x.expression) === obj && x.name.text === key;
  const method = (x, key) => call(x) && prop(x.expression) && x.expression.name.text === key;
  const awaited = x => x && ts.isAwaitExpression(x) ? x.expression : null;
  const named = x => call(x) && id(x.expression);
  const declaration = s => {
    if (!s || !ts.isVariableStatement(s)) return null;
    const list = s.declarationList;
    return list.flags & ts.NodeFlags.Const && list.declarations.length === 1 ? list.declarations[0] : null;
  };
  const single = x => x && ts.isBlock(x) ? (x.statements.length === 1 ? x.statements[0] : null) : x;
  const failure = s => s && ts.isIfStatement(s) && !s.elseStatement ? single(s.thenStatement) : null;
  const negated = (x, name) => name && ts.isPrefixUnaryExpression(x) &&
    x.operator === K.ExclamationToken && id(x.operand) === name;
  const binary = (x, kind) => x && ts.isBinaryExpression(x) && x.operatorToken.kind === kind;
  const properties = x => x && ts.isObjectLiteralExpression(x) &&
    x.properties.every(p => (ts.isPropertyAssignment(p) || ts.isShorthandPropertyAssignment(p)) &&
      id(p.name)) ? x.properties : [];
  const value = p => p.initializer || p.name;
  const reserved = new Set(["Date", "Object", "Promise", "undefined"]);
  const names = new Map();
  const moduleBindings = new Set();
  for (const s of file.statements) {
    if (ts.isFunctionDeclaration(s)) moduleBindings.add(id(s.name));
    if (ts.isVariableStatement(s)) {
      for (const decl of s.declarationList.declarations) moduleBindings.add(id(decl.name));
    }
    if (!ts.isImportDeclaration(s) || s.importClause?.isTypeOnly) continue;
    const binds=s.importClause?.namedBindings;
    if (binds && ts.isNamedImports(binds)) for (const part of binds.elements) {
      if (!part.isTypeOnly) names.set(part.name.text,[s.moduleSpecifier.text,(part.propertyName||part.name).text]);
    }
  }
  // Name resolution below is intentionally narrow. Discard proofs when a local
  // binding can mask a helper, database, library import or built-in.
  const masks = key => key && (reserved.has(key) || names.has(key) || moduleBindings.has(key));
  function shadow(fn) {
    if (fn.parameters.some(p=>p.initializer || p.dotDotDotToken || masks(id(p.name)))) return true;
    for (const s of fn.body.statements||[]) {
      const d=declaration(s);
      if (!d) continue;
      if (masks(id(d.name))) return true;
      if (ts.isObjectBindingPattern(d.name) && d.name.elements.some(e=>masks(id(e.name)))) return true;
    }
    return false;
  }
  function imported(x, spec, name) {
    const pair = names.get(named(x));
    return pair && pair[0] === spec && pair[1] === name;
  }
  function viewerGuard(n) {
    const arrow=n.body.statements[0].expression;
    const body=arrow.body.statements;
    // The companion schema recognizer has already verified the last three statements.
    if (body.length !== 5 || arrow.parameters.length!==2 || shadow(arrow)) return null;
    const d=declaration(body[0]), viewer=id(d?.name), provider=awaited(d?.initializer);
    const denied=failure(body[1]), exit=body[4].expression;
    if (!viewer || !named(provider) || provider.arguments.length || !denied ||
        !negated(body[1].expression,viewer) || !ts.isThrowStatement(denied) ||
        exit.arguments.length!==3 || id(exit.arguments[2])!==viewer ||
        id(exit.arguments[1])!==id(arrow.parameters[1].name)) return null;
    return {provider:named(provider), line:line(body[1])};
  }
  function primitive(stmts, args) {
    const last=stmts.at(-1);
    if (!last || !ts.isReturnStatement(last)) return null;
    const result=awaited(last.expression)||last.expression;
    if (stmts.length===1 && args[0] && call(result) && id(result.arguments[0])===args[0]) {
      if (args[1] && imported(result,"bcryptjs","compare") && id(result.arguments[1])===args[1]) return "verify";
      if (imported(result,"bcryptjs","hash")) return "hash";
    }
    const d=declaration(stmts[0]), check=awaited(d?.initializer);
    if (stmts.length===2 && args[0] && imported(check,"jose","jwtVerify") &&
        id(check.arguments[0])===args[0] && ts.isObjectBindingPattern(d.name)) {
      const out=result && ts.isAsExpression(result)?result.expression:result;
      if (d.name.elements.some(e => !e.initializer && id(e.propertyName||e.name)==="payload" &&
          id(e.name) && id(e.name)===id(out))) return "verified-payload";
    }
    return null;
  }

  // Require a cookie -> verified payload -> filtered viewer query -> first row chain.
  function row(s, name) {
    const x=s && ts.isReturnStatement(s) && s.expression;
    return name && x && ts.isElementAccessExpression(x) && id(x.expression)===name &&
      x.argumentExpression && ts.isNumericLiteral(x.argumentExpression) && x.argumentExpression.text==="0";
  }
  function session(stmts) {
    if (stmts.length!==8) return null;
    const cookie=declaration(stmts[0]), payload=declaration(stmts[2]), user=declaration(stmts[5]);
    const c=id(cookie?.name), p=id(payload?.name), u=id(user?.name);
    const get=cookie?.initializer, verify=awaited(payload?.initializer);
    if (!c || !p || !u || !method(get,"get") || !ts.isParenthesizedExpression(get.expression.expression) ||
        !imported(awaited(get.expression.expression.expression),"next/headers","cookies") ||
        !named(verify) || !member(verify.arguments[0],c,"value") || !row(stmts[7],u)) return null;
    for (const i of [1,3,4,6]) {
      const ret=failure(stmts[i]);
      if (!ret || !ts.isReturnStatement(ret) || ret.expression?.kind!==K.NullKeyword) return null;
    }
    const expires=stmts[4].expression;
    if (!binary(expires,K.LessThanToken) || !ts.isNewExpression(expires.left) ||
        !ts.isNewExpression(expires.right) || id(expires.left.expression)!=="Date" ||
        id(expires.right.expression)!=="Date" || expires.right.arguments?.length!==0 ||
        !member(expires.left.arguments?.[0],p,"expires")) return null;
    const limit=awaited(user.initializer);
    const where=method(limit,"limit") && limit.expression.expression;
    const from=method(where,"where") && where.expression.expression;
    const select=method(from,"from") && from.expression.expression;
    const table=from && id(from.arguments[0]), test=where && where.arguments[0];
    if (!table || !method(select,"select") || select.arguments.length ||
        !imported(test,"drizzle-orm","and") || test.arguments.length!==2) return null;
    const [eq,active]=test.arguments;
    if (!imported(eq,"drizzle-orm","eq") || !member(eq.arguments[0],table,"id") ||
        !prop(eq.arguments[1]) || eq.arguments[1].name.text!=="id" ||
        !member(eq.arguments[1].expression,p,"user") || !imported(active,"drizzle-orm","isNull") ||
        !member(active.arguments[0],table,"deletedAt")) return null;
    return {provider:named(verify),table,db:id(select.expression.expression),line:line(where)};
  }

  function membership(stmts,args) {
    if (stmts.length!==2 || !args[0]) return null;
    const d=declaration(stmts[0]), limit=awaited(d?.initializer);
    if (!row(stmts[1],id(d?.name)) || !method(limit,"limit") || limit.arguments[0]?.text!=="1") return null;
    const where=limit.expression.expression, join=method(where,"where") && where.expression.expression;
    const from=method(join,"leftJoin") && join.expression.expression;
    const select=method(from,"from") && from.expression.expression;
    if (!method(select,"select")) return null;
    const users=id(from.arguments[0]), table=id(join.arguments[0]), eq=where.arguments[0], on=join.arguments[1];
    const field=properties(select.arguments[0]).find(p => member(value(p),table,"teamId"));
    if (!field || !imported(eq,"drizzle-orm","eq") || !member(eq.arguments[0],users,"id") ||
        id(eq.arguments[1])!==args[0] || !imported(on,"drizzle-orm","eq") ||
        !member(on.arguments[0],users,"id") || !member(on.arguments[1],table,"userId")) return null;
    return {table,users,key:id(field.name),db:id(select.expression.expression),line:line(join)};
  }
  function audit(stmts,args) {
    if (stmts.length!==3 || !args[0] || !args[1] || !args[2]) return null;
    const ret=failure(stmts[0]), expr=stmts[0].expression;
    if (!ret || !ts.isReturnStatement(ret) || ret.expression || !binary(expr,K.BarBarToken)) return null;
    for (const term of [expr.left,expr.right]) {
      if (!binary(term,K.EqualsEqualsEqualsToken) || id(term.left)!==args[0]) return null;
    }
    if (expr.left.right.kind!==K.NullKeyword || id(expr.right.right)!=="undefined") return null;
    const data=declaration(stmts[1]), insert=awaited(stmts[2].expression);
    if (!id(data?.name) || !method(insert,"values") || id(insert.arguments[0])!==id(data.name) ||
        !method(insert.expression.expression,"insert")) return null;
    const target=insert.expression.expression;
    const fields=properties(data.initializer);
    const keys=args.slice(0,3).map(a=>fields.find(p=>id(value(p))===a)?.name.text);
    if (!keys.every(Boolean)) return null;
    // Calls below must pass exactly three arguments. For later omitted
    // parameters, capture only safe empty-string/null fallbacks. Do not
    // serialize arbitrary defaults, objects or application-specific strings.
    const defaults=[];
    if (new Set(fields.map(p=>p.name.text)).size!==fields.length) return null;
    for (const field of fields) {
      const expr=value(field);
      if (!binary(expr,K.BarBarToken) && !binary(expr,K.QuestionQuestionToken)) continue;
      if (!id(expr.left) || args.indexOf(id(expr.left))<3) continue;
      const key=field.name.text;
      if (ts.isStringLiteralLike(expr.right) && expr.right.text==="")
        defaults.push({key,literal:"",line:line(field)});
      else if (expr.right.kind===K.NullKeyword)
        defaults.push({key,literal:null,line:line(field)});
    }
    return {table:id(target.arguments[0]),db:id(target.expression.expression),keys,defaults,line:line(insert)};
  }
  function update(x,viewer,fields,hashes) {
    if (!method(x,"where") || x.arguments.length!==1) return null;
    const set=x.expression.expression, target=method(set,"set") && set.expression.expression;
    if (!method(target,"update")) return null;
    const eq=x.arguments[0], table=id(target.arguments[0]);
    if (!imported(eq,"drizzle-orm","eq") || eq.arguments.length!==2 ||
        !member(eq.arguments[0],table,"id") || !member(eq.arguments[1],viewer,"id")) return null;
    const columns=properties(set.arguments[0]).map(p=>{
      const source=id(value(p));
      return {key:id(p.name),input:fields.get(source),transform:hashes.get(source)};
    });
    if (!columns.length) return null;
    return {db:id(target.expression.expression),table,columns,line:line(x)};
  }
  function callback(stmts,args,schema,comparisons) {
    if (!schema || !args[0] || !args[2] || !stmts.length) return null;
    const viewer=args[2], fields=new Map(), hashes=new Map(), lookups=new Map();
    const known=new Set(schema.fields.map(f=>f.name));
    const d=declaration(stmts[0]);
    if (!d || id(d.initializer)!==args[0] || !ts.isObjectBindingPattern(d.name)) return null;
    for(const b of d.name.elements) {
      const key=id(b.propertyName||b.name);
      if (!id(b.name) || !known.has(key) || b.initializer || b.dotDotDotToken) return null;
      fields.set(id(b.name),key);
    }
    const facts={credential:null,group:null};
    let i=1;
    const checked=declaration(stmts[i]), check=awaited(checked?.initializer), denied=failure(stmts[i+1]);
    if (named(check) && check.arguments.length===2 && fields.has(id(check.arguments[0])) &&
        ref(check.arguments[1])?.[0]===viewer && denied && negated(stmts[i+1].expression,id(checked.name)) &&
        ts.isReturnStatement(denied) && properties(denied.expression).some(p=>id(p.name)==="error" &&
            ts.isStringLiteralLike(value(p)) && value(p).text.length)) {
      facts.credential={fn:named(check),input:fields.get(id(check.arguments[0])),
                        column:ref(check.arguments[1])[1],line:line(check)};
      i+=2;
    }
    for(const rule of comparisons) {
      if (!stmts[i] || !ts.isIfStatement(stmts[i]) || line(stmts[i])!==rule.line) return facts;
      i++;
    }
    for(;i<stmts.length;i++) {
      const local=declaration(stmts[i]), expr=awaited(local?.initializer);
      if (!local) break;
      if (!id(local.name) || !named(expr) || expr.arguments.length!==1) return facts;
      const arg=expr.arguments[0];
      if (fields.has(id(arg))) {
        hashes.set(id(local.name),{fn:named(expr),input:fields.get(id(arg)),line:line(expr)});
      } else if (member(arg,viewer,"id")) lookups.set(id(local.name),named(expr));
      else return facts;
    }
    if (!stmts[i] || !ts.isExpressionStatement(stmts[i]) ||
        !(i+1===stmts.length || (i+2===stmts.length && ts.isReturnStatement(stmts[i+1]) &&
        properties(stmts[i+1].expression).some(p=>id(p.name)==="success")))) return facts;
    let expr=awaited(stmts[i].expression), boundary=null;
    if (method(expr,"transaction") && expr.arguments.length===1) {
      const fn=expr.arguments[0];
      if (!ts.isArrowFunction(fn) || fn.parameters.length!==1 || !id(fn.parameters[0].name)) return facts;
      boundary={db:id(expr.expression.expression),handle:id(fn.parameters[0].name)};
      if (boundary.handle===viewer || shadow(fn)) return facts;
      const only=single(fn.body);
      if (!only) return facts;
      if (ts.isBlock(fn.body)) {
        if (!ts.isExpressionStatement(only)) return facts;
        expr=awaited(only.expression);
      } else expr=awaited(only)||only;
    }
    const parallel=method(expr,"all") && id(expr.expression.expression)==="Promise";
    if (parallel && (expr.arguments.length!==1 || !ts.isArrayLiteralExpression(expr.arguments[0]))) return facts;
    const items=parallel ? expr.arguments[0].elements : [expr];
    const writes=[];
    for (const x of items) {
      const change=update(x,viewer,fields,hashes);
      if (change) {writes.push(change);continue;}
      if (!named(x) || x.arguments.length!==3 || !member(x.arguments[1],viewer,"id")) return facts;
      const [team,,event]=x.arguments;
      if (!ts.isPropertyAccessExpression(team) || !team.questionDotToken ||
          !lookups.has(id(team.expression)) || !ref(event)) return facts;
      writes.push({helper:named(x),lookup:lookups.get(id(team.expression)),key:team.name.text,
                   event:event.name.text,line:line(x)});
    }
    facts.group={boundary,parallel,writes,line:line(stmts[i])};
    return facts;
  }
  if ([...reserved].some(key=>names.has(key) || moduleBindings.has(key))) return ()=>({});
  return (fn,schema,guard,comparisons) => {
    const stmts=fn.body.statements;
    if (!stmts || shadow(fn)) return {};
    if (fn.parent && !ts.isSourceFile(fn.parent)) {
      const decl=schema && ts.isCallExpression(fn.parent) ? fn.parent.parent : fn.parent;
      if (!ts.isVariableDeclaration(decl) || !ts.isSourceFile(decl.parent.parent.parent)) return {};
    }
    const args=fn.parameters.map(p=>id(p.name));
    return {
      guard:guard?viewerGuard(fn):null,
      primitive:primitive(stmts,args),
      session:session(stmts),
      membership:membership(stmts,args),
      audit:audit(stmts,args),
      callback:callback(stmts,args,schema,comparisons)
    };
  };
};
