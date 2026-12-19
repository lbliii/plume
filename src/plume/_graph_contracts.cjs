// Recognize a bounded set of validation and form declarations. Never evaluate code.
"use strict";
module.exports = function contracts(ts, file, line) {
  const id = n => n && ts.isIdentifier(n) ? n.text : null;
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const isCall = n => n && ts.isCallExpression(n);
  const method = (call, name) => isCall(call) &&
    ts.isPropertyAccessExpression(call.expression) && call.expression.name.text === name;
  const zod = new Set();
  const schemas = new Map();
  for (const s of file.statements) {
    if (!ts.isImportDeclaration(s) || literal(s.moduleSpecifier) !== "zod" || s.importClause?.isTypeOnly) continue;
    const binds = s.importClause?.namedBindings;
    if (binds && ts.isNamedImports(binds)) {
      for (const part of binds.elements) {
        if (!part.isTypeOnly && (part.propertyName || part.name).text === "z") zod.add(part.name.text);
      }
    }
  }

  function rule(expr) {
    const chain = [];
    while (isCall(expr) && ts.isPropertyAccessExpression(expr.expression)) {
      chain.push([expr.expression.name.text, expr.arguments]);
      expr = expr.expression.expression;
    }
    if (!zod.has(id(expr)) || !chain.length) return null;
    const [type, args] = chain.pop();
    const out = {type};
    if (type === "enum") {
      if (args.length !== 1 || !ts.isArrayLiteralExpression(args[0])) return null;
      out.choices = args[0].elements.map(literal);
      if (!out.choices.length || out.choices.some(v => v === null)) return null;
    } else if (!["string","number"].includes(type) || args.length) return null;
    for (const [key, params] of chain.reverse()) {
      if (Object.hasOwn(out,key) || out.optional) return null;
      if (key === "optional" && !params.length) out.optional = true;
      else if (type === "string" && key === "email" &&
               (!params.length || (params.length === 1 && literal(params[0]) !== null))) out.email = true;
      else if (type === "string" && ["min","max"].includes(key) &&
               params.length && ts.isNumericLiteral(params[0]) &&
               (params.length === 1 || (params.length === 2 && literal(params[1]) !== null))) {
        const value = Number(params[0].text);
        if (!Number.isSafeInteger(value) || value < 0) return null;
        out[key] = value;
      } else return null;
    }
    return out;
  }

  for (const s of file.statements) {
    if (!zod.size || !ts.isVariableStatement(s) || !(s.declarationList.flags & ts.NodeFlags.Const)) continue;
    for (const d of s.declarationList.declarations) {
      const x = d.initializer;
      if (!id(d.name) || !method(x,"object") || !zod.has(id(x.expression.expression)) ||
          x.arguments.length !== 1 || !ts.isObjectLiteralExpression(x.arguments[0])) continue;
      const fields = [];
      let partial = false;
      for (const p of x.arguments[0].properties) {
        const name = p.name?.text;
        const item = rule(p.initializer);
        if (!name || !item || fields.some(f=>f.name===name)) partial = true;
        else fields.push({name, line:line(p), ...item});
      }
      schemas.set(d.name.text, {schema:d.name.text, line:line(d), fields, partial});
    }
  }

  // Only attribute form validation to a wrapper when it checks the input and
  // returns early on failure before handing result.data to the callback.
  function guard(n) {
    const params = n.parameters;
    if (params.length < 2 || !id(params[0].name) || !id(params[1].name)) return null;
    const outer = n.body.statements;
    const callback = outer?.length === 1 && ts.isReturnStatement(outer[0]) ? outer[0].expression : null;
    if (!callback || !ts.isArrowFunction(callback) || !callback.body.statements) return null;
    const body = callback.body.statements;
    const input = id(callback.parameters[1]?.name);
    if (!input) return null;
    const [assign,check,ret] = body.slice(-3);
    if (!assign || !ts.isVariableStatement(assign) || assign.declarationList.declarations.length !== 1) return null;
    const d = assign.declarationList.declarations[0], parse = d.initializer;
    if (!id(d.name) || !method(parse,"safeParse") || id(parse.expression.expression)!==params[0].name.text) return null;
    const values = parse.arguments[0];
    if (!method(values,"fromEntries") || id(values.expression.expression)!=="Object" ||
        id(values.arguments[0])!==input || !ts.isIfStatement(check) || check.elseStatement) return null;
    const uses = (x,key) => x && ts.isPropertyAccessExpression(x) &&
      id(x.expression)===d.name.text && x.name.text===key;
    const cond = check.expression;
    if (!ts.isPrefixUnaryExpression(cond) || cond.operator!==ts.SyntaxKind.ExclamationToken ||
        !uses(cond.operand,"success")) return null;
    const fail = check.thenStatement;
    if (!(ts.isReturnStatement(fail) || (ts.isBlock(fail) && fail.statements.length===1 &&
          ts.isReturnStatement(fail.statements[0])))) return null;
    if (!ts.isReturnStatement(ret) || !isCall(ret.expression) ||
        id(ret.expression.expression)!==params[1].name.text || !uses(ret.expression.arguments[0],"data")) return null;
    return line(parse);
  }

  function controls(form) {
    const found = [];
    function visit(x) {
      if (ts.isJsxOpeningElement(x) || ts.isJsxSelfClosingElement(x)) {
        const tag = id(x.tagName);
        if (["input","select","textarea","Input"].includes(tag)) {
          const attrs = x.attributes.properties;
          if (attrs.some(p=>ts.isJsxSpreadAttribute(p))) return;
          const attr = key => attrs.find(p=>p.name?.text===key);
          const value = key => {
            const init=attr(key)?.initializer;
            return literal(init) ?? literal(init?.expression);
          };
          const name = value("name");
          if (!name) return;
          const row = {name,tag,line:line(x)};
          const type=value("type");
          if (type) row.type=type;
          for (const k of ["minLength","maxLength"]) {
            const expr=attr(k)?.initializer?.expression;
            const v=expr && ts.isNumericLiteral(expr) ? expr.text : value(k);
            if (v && /^\d{1,8}$/.test(v)) row[k]=Number(v);
          }
          if (attr("required") && !attr("required").initializer) row.required=true;
          found.push(row);
        }
      }
      ts.forEachChild(x,visit);
    }
    if (ts.isJsxOpeningElement(form)) for (const child of form.parent.children) visit(child);
    return found;
  }
  // Match only top-level comparisons of immutable, destructured validator output.
  // An early error return is evidence of rejection, never of handler success.
  function comparisons(fn, schema) {
    if (!schema || !fn.body.statements || !id(fn.parameters[0]?.name)) return [];
    const input = fn.parameters[0].name.text;
    const fields = new Set(schema.fields.map(f => f.name));
    const locals = new Map();
    const rules = [];
    for (const s of fn.body.statements) {
      if (ts.isReturnStatement(s) || ts.isThrowStatement(s)) break;
      if (ts.isVariableStatement(s) && (s.declarationList.flags & ts.NodeFlags.Const)) {
        for (const d of s.declarationList.declarations) {
          if (!ts.isObjectBindingPattern(d.name) || id(d.initializer) !== input) continue;
          for (const b of d.name.elements) {
            const name = id(b.propertyName || b.name);
            if (id(b.name) && fields.has(name) && !b.initializer && !b.dotDotDotToken)
              locals.set(b.name.text, name);
          }
        }
      }
      if (!ts.isIfStatement(s) || s.elseStatement || !ts.isBinaryExpression(s.expression)) continue;
      const c = s.expression, left = locals.get(id(c.left)), right = locals.get(id(c.right));
      if (!left || !right || left === right) continue;
      const operator = c.operatorToken.kind;
      if (![ts.SyntaxKind.EqualsEqualsEqualsToken, ts.SyntaxKind.ExclamationEqualsEqualsToken].includes(operator)) continue;
      const fail = s.thenStatement;
      const ret = ts.isBlock(fail) && fail.statements.length === 1 ? fail.statements[0] : fail;
      if (!ts.isReturnStatement(ret) || !ret.expression || !ts.isObjectLiteralExpression(ret.expression)) continue;
      if (ret.expression.properties.some(p=>ts.isSpreadAssignment(p) || !p.name || ts.isComputedPropertyName(p.name))) continue;
      if (!ret.expression.properties.some(p=>p.name?.text==="error" && literal(p.initializer))) continue;
      rules.push({left,right,require:operator===ts.SyntaxKind.EqualsEqualsEqualsToken?"different":"equal",line:line(s)});
    }
    return rules;
  }
  return {schemas,guard,controls,comparisons};
};
