// Optional review projection. Emit a small vocabulary of observations, never
// function bodies, arbitrary expression text, SQL, import payloads or input values.
"use strict";
module.exports = function portable(ts,file,line) {
  const K=ts.SyntaxKind;
  const id=x=>x && ts.isIdentifier(x)?x.text:null;
  const lit=x=>x && ts.isStringLiteralLike(x)?x.text:null;
  const call=x=>x && ts.isCallExpression(x);
  const member=x=>x && ts.isPropertyAccessExpression(x);
  const method=x=>call(x) && member(x.expression)?x.expression.name.text:null;
  const clean=x=>typeof x==="string" && /^\/[a-zA-Z0-9_/-]*$/.test(x) && !x.includes("//")?x:null;
  const safe=new Set(["owner","member","pending","accepted","active","trialing","canceled","unpaid",
    "subscription","checkout","card","recurring","GET","POST","month","year","customer.subscription.updated",
    "customer.subscription.deleted"]);
  const fields=x=>x && ts.isObjectLiteralExpression(x)?x.properties.filter(p=>p.name && id(p.name)):[];
  const constants=new Map(),objects=new Map(),libraries=new Map();
  const result={tables:[],flows:[],views:[]};
  for (const s of file.statements) {
    if (ts.isImportDeclaration(s) && !s.importClause?.isTypeOnly) {
      const b=s.importClause?.namedBindings;
      if(b && ts.isNamedImports(b)) for(const p of b.elements) if(!p.isTypeOnly)
        libraries.set(p.name.text,[lit(s.moduleSpecifier),(p.propertyName||p.name).text]);
    }
    if (!ts.isVariableStatement(s) || !(s.declarationList.flags&ts.NodeFlags.Const))continue;
    for(const d of s.declarationList.declarations) {
      const name=id(d.name), init=d.initializer;
      if(name && clean(lit(init))) constants.set(name,lit(init));
      if(!call(init) || !name)continue;
      const [spec,fn]=libraries.get(id(init.expression))||[];
      const table=lit(init.arguments[0]);
      if(!/^drizzle-orm\//.test(spec)||fn!=="pgTable"||!table)continue;
      const columns=[];
      for(const p of fields(init.arguments[1])){
        let x=p.initializer;
        const col={property:id(p.name)};
        while(method(x)){
          const op=method(x),arg=x.arguments[0];
          if(["notNull","unique","primaryKey","defaultNow"].includes(op))col[op]=true;
          if(op==="references" && arg && ts.isArrowFunction(arg))col.references=path(arg.body);
          if(op==="default" && safe.has(lit(arg)))col.default=lit(arg);
          x=x.expression.expression;
        }
        if(!call(x)||!lit(x.arguments[0]))continue;
        col.name=lit(x.arguments[0]); col.type=id(x.expression);
        const length=fields(x.arguments[1]).find(f=>id(f.name)==="length")?.initializer;
        if(length && ts.isNumericLiteral(length))col.max=Number(length.text);
        columns.push(col);
      }
      result.tables.push({name:table,model:name,columns});
    }
  }
  function path(x,depth=0) {
    if(!x || depth>6)return null;
    if(ts.isAsExpression(x)||ts.isParenthesizedExpression(x)||ts.isNonNullExpression(x)||
       ts.isAwaitExpression(x))return path(x.expression,depth+1);
    if(ts.isElementAccessExpression(x))return path(x.expression,depth+1);
    if(member(x)){
      const base=path(x.expression,depth+1);
      return base && base!=="process.env"?base+"."+x.name.text:null;
    }
    return id(x);
  }
  const operators=new Map([[K.EqualsEqualsEqualsToken,"equals"],[K.ExclamationEqualsEqualsToken,"differs"],
    [K.GreaterThanToken,"above"],[K.LessThanToken,"below"],[K.AmpersandAmpersandToken,"all"],
    [K.BarBarToken,"any"]]);
  function fact(x,depth=0) {
    if(!x || depth>4)return "?";
    const next=y=>fact(y,depth+1);
    if(ts.isPrefixUnaryExpression(x)&&x.operator===K.ExclamationToken)return {absent_or_false:next(x.operand)};
    if(ts.isBinaryExpression(x) && operators.has(x.operatorToken.kind))
      return {[operators.get(x.operatorToken.kind)]:[next(x.left),next(x.right)]};
    if(call(x)&&["and","eq","isNull","parseInt","Number"].includes(id(x.expression)))
      return {[id(x.expression)]:x.arguments.map(next)};
    if(method(x)==="startsWith"){
      const prefix=clean(lit(x.arguments[0]))||constants.get(id(x.arguments[0]));
      if(prefix)return {prefix};
    }
    if(ts.isNumericLiteral(x)&&Number(x.text)<=100)return Number(x.text);
    if(x.kind===K.NullKeyword)return null;
    if(safe.has(lit(x)))return {literal:lit(x)};
    if(ts.isTaggedTemplateExpression(x)&&id(x.tag)==="sql"){
      if(/CURRENT_TIMESTAMP/i.test(x.template.text||""))return {transform:"current_time"};
      if(/CONCAT\(/i.test(x.template.text||""))return {transform:"concatenate"};
    }
    return path(x)||"?";
  }
  function args(x) {
    return Object.fromEntries(fields(objects.get(id(x))||x).map(p=>
      [id(p.name),fact(p.initializer||p.name)]));
  }
  function inspect(name,fn,wrapper) {
    objects.clear();
    const events=[],labels=[],links=[],offers=[],disabled=[];
    // Keep presentation conditions separate from server-side authorization.
    // A nearby const is evidence only. Do not substitute it through nested scopes.
    const comparisons=new Map();
    for(const statement of fn.body.statements||[]){
      if(!ts.isVariableStatement(statement)||!(statement.declarationList.flags & ts.NodeFlags.Const))continue;
      for(const d of statement.declarationList.declarations){
        if(!id(d.name)||!d.initializer||!ts.isBinaryExpression(d.initializer))continue;
        const predicate=fact(d.initializer);
        if(predicate.equals||predicate.differs)comparisons.set(id(d.name),predicate);
      }
    }
    function control(node,props){
      const attr=props.find(p=>p.name.text==="disabled");
      const tag=id(node.tagName);
      if(!attr||!tag||disabled.length>=50)return;
      const field=lit(props.find(p=>p.name.text==="name")?.initializer);
      const expr=attr.initializer?.expression;
      const condition=attr.initializer ? fact(expr) : true;
      const refs=new Set();
      function collect(value){
        if(typeof value==="string" && comparisons.has(value))refs.add(value);
        if(value && typeof value==="object")for(const v of Object.values(value))collect(v);
      }
      collect(condition);
      const related=Object.fromEntries([...refs].map(key=>[key,comparisons.get(key)]));
      let parent=node.parent;
      while(parent && parent!==fn && !(ts.isJsxElement(parent)&&id(parent.openingElement.tagName)==="form"))
        parent=parent.parent;
      disabled.push({tag,line:line(attr),condition,
        ...(parent && parent!==fn ? {form_line:line(parent)} : {}),
        ...(/^[a-zA-Z_]\w{0,63}$/.test(field||"")?{field}:{}),
        ...(refs.size?{local_comparisons:related}:{})});
    }
    const seen=new Set();
    function add(x,op,details,when) {
      if(events.length>=256)return;
      events.push({line:line(x),op,...details,...(when.length?{when:when.slice(-5)}:{})});
    }
    function label(text){
      text=text?.replace(/\s+/g," ").trim();
      if(text && text.length<=72 && !/[<>{}@]/.test(text) && !seen.has(text) && labels.length<50){
        labels.push(text);seen.add(text);
      }
    }
    // Only a direct, awaited top-level write can precede a later rejection
    // in the same handler. Nested callbacks and deferred builders are unknown.
    function directWrite(x) {
      let awaited=false;
      for(let p=x.parent;p;p=p.parent){
        if(ts.isAwaitExpression(p))awaited=true;
        else if(ts.isCallExpression(p)&&!member(p.expression))return false;
        else if(p.parent===fn.body)return awaited &&
          (ts.isVariableStatement(p)||ts.isExpressionStatement(p));
        else if(!ts.isCallExpression(p)&&!member(p)&&!ts.isVariableDeclaration(p)&&
          !ts.isVariableDeclarationList(p)&&!ts.isParenthesizedExpression(p))return false;
      }
      return false;
    }
    function walk(x,when) {
      if(ts.isIfStatement(x)){
        walk(x.expression,when);
        const test=fact(x.expression);
        if(x.thenStatement && JSON.stringify(test).includes(".role"))
          add(x,"role_condition",{predicate:test},when);
        walk(x.thenStatement,when.concat([test]));
        if(x.elseStatement)walk(x.elseStatement,when.concat([{otherwise:test}]));
        return;
      }
      if(ts.isTryStatement(x)){
        walk(x.tryBlock,when);
        if(x.catchClause)walk(x.catchClause,when.concat(["on_failure"]));
        if(x.finallyBlock)walk(x.finallyBlock,when);
        return;
      }
      if(ts.isSwitchStatement(x)){
        let cases=[];
        for(const clause of x.caseBlock.clauses){
          if(clause.expression && safe.has(lit(clause.expression)))cases.push(lit(clause.expression));
          for(const s of clause.statements)walk(s,when.concat([{cases:cases.slice()}]));
          if(clause.statements.length)cases=[];
        }
        return;
      }
      if(ts.isVariableDeclaration(x) && id(x.name)){
        if(fields(x.initializer).length)objects.set(id(x.name),x.initializer);
        if(method(x.initializer)==="startsWith" && fact(x.initializer).prefix)
          add(x,"path_prefix",{as:id(x.name),...fact(x.initializer)},when);
      }
      if(ts.isJsxElement(x)){
        const tag=id(x.openingElement.tagName);
        if(/^(h[1-4]|CardTitle|Label|Button|button|a|Link|DropdownMenuItem)$/.test(tag))
          for(const c of x.children){
            if(ts.isJsxText(c))label(c.text);
            if(ts.isJsxElement(c)&&id(c.openingElement.tagName)==="span")
              for(const part of c.children)if(ts.isJsxText(part))label(part.text);
            if(ts.isJsxExpression(c)&&c.expression&&ts.isConditionalExpression(c.expression)){
              label(lit(c.expression.whenTrue));
              label(lit(c.expression.whenFalse));
            }
          }
      }
      if(ts.isJsxOpeningElement(x)||ts.isJsxSelfClosingElement(x)){
        const props=x.attributes.properties.filter(p=>ts.isJsxAttribute(p));
        control(x,props);
        const href=props.find(p=>p.name.text==="href");
        if(clean(lit(href?.initializer))) links.push(lit(href.initializer));
        const offer={};
        for(const p of props) {
          const attr=p.name.text, v=p.initializer?.expression;
          if(!v || !ts.isBinaryExpression(v) || v.operatorToken.kind!==K.BarBarToken)continue;
          if(["price","trialDays"].includes(attr)&&ts.isNumericLiteral(v.right))offer[attr]=Number(v.right.text);
          if(["interval","name"].includes(attr)&&/^[a-zA-Z ]{1,24}$/.test(lit(v.right)||""))offer[attr]=lit(v.right);
        }
        if(offer.price && offer.name && id(x.tagName))
          offers.push({...offer,component:id(x.tagName),line:line(x)});
      }
      if(ts.isBinaryExpression(x) && x.operatorToken.kind===K.EqualsToken && id(x.left) &&
          (path(x.right) || safe.has(lit(x.right))))
        add(x,"assign",{field:id(x.left),value:fact(x.right)},when);
      if(ts.isReturnStatement(x)){
        let scope=x.parent;
        while(scope && scope!==fn && !ts.isFunctionLike(scope))scope=scope.parent;
        const keys=scope===fn ? fields(x.expression).map(p=>id(p.name)) : [];
        if(keys.includes("error"))add(x,"reject",{},when);
        if(keys.includes("success"))add(x,"success",{},when);
        if(x.expression?.kind===K.NullKeyword)add(x,"return_null",{},when);
      }
      if(ts.isThrowStatement(x)) add(x,"throw",{},when);
      if(call(x)){
        const target=path(x.expression), key=method(x), first=x.arguments[0];
        const pairs={};
        if(key==="where"){
          let q=x.expression.expression;
          while(["leftJoin","innerJoin","rightJoin"].includes(method(q)))q=q.expression.expression;
          const lookup=method(q)==="from" && method(q.expression.expression)==="select";
          let declaration=x.parent;
          while(declaration && (ts.isAwaitExpression(declaration)||member(declaration)||call(declaration)))
            declaration=declaration.parent;
          const result=lookup && declaration && ts.isVariableDeclaration(declaration) && declaration.name;
          const binding=result && (id(result)||(ts.isArrayBindingPattern(result) && id(result.elements[0]?.name)));
          add(x,"filter",{predicate:fact(first),...(binding?{lookup:binding}:{})},when);
        }
        if(key==="limit" && first && ts.isNumericLiteral(first))add(x,"limit",{count:Number(first.text)},when);
        if(key==="orderBy" && named(first)==="desc")add(x,"newest_first",{by:path(first.arguments[0])},when);
        if(key==="set"||key==="values"){
          const base=x.expression.expression;
          if(["update","insert"].includes(method(base)))
            add(x,method(base),{table:id(base.arguments[0]),values:args(first),...(directWrite(x)?{direct:true}:{})},when);
        }
        if(key==="delete" && id(first))add(x,"delete",{table:id(first)},when);
        if(key==="delete" && lit(first)==="session")add(x,"clear_session",{},when);
        if(key==="get" && ["session_id","session","priceId","redirect","stripe-signature"].includes(lit(first)))
          add(x,"read_input",{key:lit(first)},when);
        if(target==="redirect"||target==="NextResponse.redirect"){
          const dest=first&&ts.isNewExpression(first)?first.arguments?.[0]:first;
          add(x,"redirect",{to:clean(lit(dest))||path(dest)||"dynamic"},when);
        }else if(key==="json" && ["Response.json","NextResponse.json"].includes(target)){
          const status=fields(x.arguments[1]).find(p=>id(p.name)==="status")?.initializer;
          add(x,"respond",{body:path(first)||fields(first).map(p=>id(p.name)),status:status&&ts.isNumericLiteral(status)?Number(status.text):200},when);
        }else if(target?.startsWith("stripe.")){
          const meta=fields(first).find(p=>id(p.name)==="subscription_data");
          const trial=fields(meta?.initializer).find(p=>id(p.name)==="trial_period_days")?.initializer;
          if(trial&&ts.isNumericLiteral(trial))pairs.trial_days=Number(trial.text);
          add(x,"external",{service:target,...pairs},when);
        }else if(target==="Promise.all")add(x,"concurrent_group",{},when);
        else if(named(x) && !["and","eq","isNull","desc","Number","parseInt","sql","cn"].includes(named(x))){
          if(named(x)==="logActivity" && path(x.arguments[2]))pairs.event=path(x.arguments[2]);
          if(x.arguments.length===2&&fields(x.arguments[1]).length)pairs.fields=args(x.arguments[1]);
          add(x,"call",{name:named(x),...pairs},when);
        }
      }
      ts.forEachChild(x,child=>walk(child,when));
    }
    function named(x){return call(x)&&id(x.expression);}
    walk(fn.body,[]);
    if(links.length||labels.length||offers.length||disabled.length)
      result.views.push({name,labels,links:[...new Set(links)],offers,...(disabled.length?{disabled}:{})});
    if(events.length)result.flows.push({name,wrapper,events});
  }
  return {inspect,result};
};
