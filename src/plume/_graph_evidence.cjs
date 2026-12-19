// Syntax evidence only. Never load a project module, evaluate a prop, or stringify a query.
"use strict";
module.exports = function evidence(ts, file, line) {
  const id = n => n && ts.isIdentifier(n) ? n.text : null;
  const literal = n => n && ts.isStringLiteralLike(n) ? n.text : null;
  const call = n => n && ts.isCallExpression(n);
  const props = n => n && ts.isObjectLiteralExpression(n) ? n.properties : [];
  const field = (n,key) => props(n).find(p=>p.name?.text===key)?.initializer;
  const directive = (n,key) => {
    for (const s of n.statements || []) {
      if (!ts.isExpressionStatement(s) || literal(s.expression)===null) break;
      if (literal(s.expression)===key) return true;
    }
    return false;
  };
  const server = directive(file,"use server");
  const tables=[], relations=[], databases=[];
  const libraries = new Map();
  for(const s of file.statements) {
    if(!ts.isImportDeclaration(s)||s.importClause?.isTypeOnly) continue;
    const spec=literal(s.moduleSpecifier), binds=s.importClause?.namedBindings;
    if(binds && ts.isNamedImports(binds)) for(const part of binds.elements) {
      if(!part.isTypeOnly) libraries.set(part.name.text,[spec,(part.propertyName||part.name).text]);
    }
  }
  function declare(name,expr) {
    if(!call(expr))return;
    const [spec,fn]=libraries.get(id(expr.expression))||[];
    if(!/^drizzle-orm(?:\/|$)/.test(spec))return;
    const [first,second]=expr.arguments;
    if(fn==="drizzle") databases.push(name);
    if(fn==="pgTable" && literal(first)) {
      const columns=[];
      for(const p of props(second)){
        let base=p.initializer;
        while(call(base)&&ts.isPropertyAccessExpression(base.expression))base=base.expression.expression;
        if(p.name?.text && call(base))columns.push([p.name.text,literal(base.arguments[0])??(base.arguments.length?null:p.name.text)]);
      }
      tables.push([name,literal(first),columns,line(expr),!columns.length||columns.length!==props(second).length]);
    }
    if(fn==="relations" && id(first) && second?.body){
      let body=second.body;
      while(ts.isParenthesizedExpression(body))body=body.expression;
      for(const p of props(body)){
        const e=p.initializer;
        if(call(e)&&id(e.arguments[0]))relations.push([first.text,p.name?.text,e.arguments[0].text]);
      }
    }
  }
  function nested(n,depth=0){
    if(depth>12)return null;
    const out=[];
    for(const p of props(field(n,"with"))){
      if(!p.name || !p.initializer)return null;
      if(p.initializer.kind===ts.SyntaxKind.FalseKeyword)continue;
      if(p.initializer.kind!==ts.SyntaxKind.TrueKeyword && !ts.isObjectLiteralExpression(p.initializer))return null;
      out.push([p.name.text,nested(p.initializer,depth+1)]);
    }
    const selection=field(n,"columns");
    const keys=selection ? props(selection).map(p=>[p.name?.text,p.initializer?.kind===ts.SyntaxKind.TrueKeyword]):null;
    return {out,keys,dynamic:!!(n && ts.isIdentifier(n)) || props(n).some(p=>ts.isSpreadAssignment(p))};
  }
  function operation(x,objects) {
    if(!ts.isPropertyAccessExpression(x.expression))return;
    const root=x.expression.expression,method=x.expression.name.text;
    if(/^(findFirst|findMany)$/.test(method) && ts.isPropertyAccessExpression(root) &&
       ts.isPropertyAccessExpression(root.expression) && root.expression.name.text==="query"){
      return {receiver:id(root.expression.expression),method:"select",line:line(x),relation:root.name.text,
              tree:nested(x.arguments[0]),refs:references(x),tables:[],keys:[],whole:[]};
    }
    if(!id(root)||!["select","update","insert","delete"].includes(method))return;
    let end=x;
    const steps=new Map([[method,x]]), sources=[];
    while(ts.isPropertyAccessExpression(end.parent)&&call(end.parent.parent)&&end.parent.parent.expression===end.parent){
      end=end.parent.parent;
      const key=end.expression.name.text;
      steps.set(key,end);
      if(key==="from"||key.endsWith("Join"))sources.push(id(end.arguments[0]));
    }
    const tables=[],whole=[],keys=[],spreads=[];
    let dynamic=false;
    const ref=references(end);
    if(method==="select"){
      tables.push(...sources);
      if(!x.arguments.length)whole.push(...tables);
      else {
        if(!ts.isObjectLiteralExpression(x.arguments[0]))dynamic=true;
        for(const p of props(x.arguments[0])){
          if(id(p.initializer))whole.push(p.initializer.text);
          if(ts.isSpreadAssignment(p))dynamic=true;
        }
      }
    }else{
      tables.push(id(x.arguments[0]));
      if(method!=="delete"){
        let arg=steps.get(method==="update"?"set":"values")?.arguments[0];
        if(id(arg))arg=objects.get(arg.text);
        if(!arg || !ts.isObjectLiteralExpression(arg))dynamic=true;
        for(const p of props(arg)){
          if(p.name?.text)keys.push(p.name.text);
          else {
            dynamic=true;
            if(ts.isSpreadAssignment(p)&&id(p.expression))spreads.push(p.expression.text);
          }
        }
      }
      if(steps.has("returning")&&!steps.get("returning").arguments.length)whole.push(...tables);
    }
    return {receiver:root.text,method,line:line(x),tables,keys,whole,refs:ref,dynamic,spreads};
  }
  function references(n){
    const refs=[];
    function walk(child){
      if(ts.isTaggedTemplateExpression(child))refs.push(null);
      if(ts.isPropertyAccessExpression(child)&&id(child.expression))refs.push([child.expression.text,child.name.text]);
      ts.forEachChild(child,walk);
    }
    walk(n);
    return refs;
  }
  function inspect(n) {
    const objects=new Map(), hooks=new Map(), orm=[], argumentsByCall=[];
    const shadow=new Set();
    for(const param of n.parameters)if(id(param.name))shadow.add(param.name.text);
    function walk(x){
      // Inline actions execute on submit. Their mutations do not run on render.
      if(x!==n.body && (ts.isFunctionDeclaration(x) ||
         ((ts.isArrowFunction(x)||ts.isFunctionExpression(x)) && directive(x.body,"use server"))))return;
      if(ts.isVariableDeclaration(x)){
        const e=x.initializer;
        if(id(x.name)){
          shadow.add(x.name.text);
          if(e && ts.isObjectLiteralExpression(e) && x.parent.flags & ts.NodeFlags.Const)objects.set(x.name.text,e);
        }
        if(ts.isArrayBindingPattern(x.name)&&call(e)){
          const [spec,fn]=libraries.get(id(e.expression))||[];
          const dispatch=id(x.name.elements[1]?.name);
          if(spec==="react"&&fn==="useActionState"&&dispatch)hooks.set(dispatch,e.arguments[0]);
        }
      }
      if(call(x)){
        if(id(x.expression)) {
          // Only property names cross the parser boundary.
          const keys=x.arguments.map(a=>ts.isObjectLiteralExpression(a)&&
            a.properties.every(p=>p.name?.text) ? a.properties.map(p=>p.name.text) : null);
          argumentsByCall.push([x.expression.text,keys]);
        }
        const op=operation(x,objects);
        if(op)orm.push(op);
      }
      ts.forEachChild(x,walk);
    }
    walk(n.body);
    for(const op of orm){
      op.shadow=shadow.has(op.receiver);
      op.params=(op.spreads||[]).map(key=>n.parameters.findIndex(p=>id(p.name)===key));
    }
    const parameters=n.parameters[0]?.name;
    function action(x){
      const p=x.attributes.properties.find(p=>p.name?.text==="action");
      const expr=p?.initializer?.expression;
      let value=hooks.get(id(expr))||expr;
      if(!value)return null;
      if(id(value))return {names:[value.text]};
      if(ts.isConditionalExpression(value)&&id(value.whenTrue)&&id(value.whenFalse)){
        const c=value.condition;
        const names=[value.whenTrue.text,value.whenFalse.text];
        if(ts.isBinaryExpression(c) && c.operatorToken.kind===ts.SyntaxKind.EqualsEqualsEqualsToken &&
           id(c.left) && literal(c.right)!==null && parameters && ts.isObjectBindingPattern(parameters) &&
           parameters.elements.some(e=>!e.propertyName&&id(e.name)===c.left.text)){
          return {names,prop:c.left.text,equals:c.right.text};
        }
        return {names};
      }
      return null;
    }
    return {orm,action,argumentsByCall,localServer:directive(n.body,"use server"),async:!!n.modifiers?.some(m=>m.kind===ts.SyntaxKind.AsyncKeyword)};
  }
  function attributes(x) {
    if(x.attributes.properties.some(p=>ts.isJsxSpreadAttribute(p)))return [];
    return x.attributes.properties.flatMap(p=>{
      const value=literal(p.initializer)??literal(p.initializer?.expression);
      return value===null?[]:[[p.name.text,value]];
    });
  }
  return {declare,inspect,attributes,data:{server,databases,tables,relations}};
};
