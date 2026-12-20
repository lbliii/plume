// Trusted compiler front end. Parse text only, with no app imports or tsconfig.
"use strict";
const ts = require(process.argv[2]);
const lines = require("node:readline").createInterface({input:process.stdin});
const verb = /^(get|post|put|patch|delete|head|options)$/;
const literal = n => n && ts.isStringLiteralLike(n) ? n.text : null;
function scan(path, text, nextProject) {
  const file=ts.createSourceFile(path,text,ts.ScriptTarget.Latest,true);
  if (file.parseDiagnostics.length) return {error:true};
  const imports=[],defs=[],routes=[],mounts=[],schema=[],issues=[],exports=[];
  const client=file.statements.some((s,i)=>ts.isExpressionStatement(s)&&literal(s.expression)==="use client"&&
    file.statements.slice(0,i).every(p=>ts.isExpressionStatement(p)&&literal(p.expression)!==null));
  const hosts=new Set(["app","server","router","fastify"]);
  const line=n=>file.getLineAndCharacterOfPosition(n.getStart(file)).line+1;
  const fn=n=>n && (ts.isFunctionDeclaration(n)||ts.isFunctionExpression(n)||ts.isArrowFunction(n));
  const evidence=require("./_graph_evidence.cjs")(ts,file,line);
  const portable=nextProject || process.argv[3]==="portable" ? require("./_graph_portable.cjs")(ts,file,line) : null;
  const policy=require("./_graph_policy.cjs")(ts,file,line);
  const contracts=require("./_graph_contracts.cjs")(ts,file,line);
  function source(n){
    return n && ts.isCallExpression(n) && n.expression.getText(file)==="require" ? literal(n.arguments[0]) : null;
  }
  function attribute(n, key, fallback=null) {
    const a=n.attributes.properties.find(p=>ts.isJsxAttribute(p)&&p.name.text===key);
    if(!a)return fallback;
    const value=a.initializer;
    if(!value)return null;
    const expr=ts.isJsxExpression(value)?value.expression:value;
    if(expr&&ts.isTemplateExpression(expr)){
      // Retain the path shape, never evaluate expressions.
      return expr.head.text+expr.templateSpans.map(s=>"{}"+s.literal.text).join("");
    }
    return literal(expr);
  }
  function define(name,n,wrapper=null,schema=null){
    if(!n.body)return;
    portable?.inspect(name,n,wrapper);
    const renders=[],sql=[],calls=[],jsx=[];
    const {orm,action,argumentsByCall,async,localServer}=evidence.inspect(n);
    if(wrapper)calls.push([wrapper,line(n)]);
    function walk(x){
      if(x!==n.body && fn(x) && (ts.isFunctionDeclaration(x)||
         literal(x.body?.statements?.[0]?.expression)==="use server"))return;
      if(ts.isJsxOpeningElement(x)||ts.isJsxSelfClosingElement(x)){
        const tag=x.tagName.getText(file);
        if(/^[A-Z]/.test(tag)||["form","a","link","img"].includes(tag)){
          const method=tag==="form"?attribute(x,"method","GET"):"GET";
          const to=attribute(x,tag==="form"?"action":tag==="img"?"src":"href");
          jsx.push([tag,method,to,line(x),x.attributes.properties.some(p=>ts.isJsxSpreadAttribute(p)),tag==="form"?action(x):null,evidence.attributes(x),tag==="form"?contracts.controls(x):[]]);
        }
      }
      if (ts.isCallExpression(x)) {
        const e=x.expression;
        if(ts.isIdentifier(e)) calls.push([e.text,line(x)]);
        if(ts.isPropertyAccessExpression(e)){
          const key=e.name.text;
          if (key==="render"||key==="view")renders.push([literal(x.arguments[0]),line(x)]);
          if (/^(prepare|query|execute|exec)$/.test(key) && !ts.isRegularExpressionLiteral(e.expression)) {
            sql.push([literal(x.arguments[0]),line(x)]);
          }
        }
      }
      ts.forEachChild(x,walk);
    }
    walk(n.body);
    const guard=contracts.guard(n), comparisons=contracts.comparisons(n,schema);
    defs.push({name,line:line(n),start:n.body.getStart(file),end:n.body.end,renders,sql,calls,jsx,orm,argumentsByCall,async,localServer,wrapper,schema,guard,comparisons,policy:policy(n,schema,guard,comparisons)});
  }
  function register(n){
    const e=n.expression;
    if(!ts.isPropertyAccessExpression(e))return;
    const method=e.name.text;
    if(!verb.test(method)&&method!=="use")return;
    let obj=e.expression, args=Array.from(n.arguments);
    if(ts.isCallExpression(obj)&&ts.isPropertyAccessExpression(obj.expression)&&obj.expression.name.text==="route"){
      args.unshift(obj.arguments[0]);obj=obj.expression.expression;
    }
    if(!ts.isIdentifier(obj)||!hosts.has(obj.text))return;
    if(method==="use"){
      const target=args.at(-1);
      if(ts.isIdentifier(target)){
        mounts.push([obj.text,args.length===1?"":literal(args[0]),target.text,line(n)]);
      }
      return;
    }
    if(args.length<2)return;
    const last=args.at(-1);
    let name=null;
    if(fn(last)){
      name="@"+n.pos;
      define(name,last);
    }else if(ts.isIdentifier(last))name=last.text;
    if(args.length>2)issues.push([line(n),"middleware chain"]);
    routes.push([obj.text,method.toUpperCase(),literal(args[0]),name,line(n)]);
  }
  function walk(n){
    if(ts.isImportDeclaration(n)&&!n.importClause)imports.push(["",literal(n.moduleSpecifier),""]);
    if(ts.isImportDeclaration(n)&&n.importClause&&!n.importClause.isTypeOnly){
      const clause=n.importClause, binds=clause.namedBindings, spec=literal(n.moduleSpecifier);
      if(clause.name)imports.push([clause.name.text,spec,"default"]);
      if(binds&&ts.isNamespaceImport(binds))imports.push([binds.name.text,spec,"*"]);
      if(binds&&ts.isNamedImports(binds))for(const part of binds.elements){
        if(!part.isTypeOnly)imports.push([part.name.text,spec,(part.propertyName||part.name).text]);
      }
    }
    if(ts.isVariableDeclaration(n)&&n.initializer){
      const rhs=n.initializer,spec=source(rhs);
      if(spec&&ts.isObjectBindingPattern(n.name))for(const part of n.name.elements){
        imports.push([part.name.text,spec,(part.propertyName||part.name).text]);
      }
      if(ts.isIdentifier(n.name)){
        const name=n.name.text;
        if(spec)imports.push([name,spec,"default"]);
        if(fn(rhs))define(name,rhs);
        if(ts.isSourceFile(n.parent.parent.parent)){
          evidence.declare(name,rhs);
          if(evidence.data.server&&ts.isCallExpression(rhs)&&ts.isIdentifier(rhs.expression)){
            const callbacks=rhs.arguments.filter(fn);
            if(callbacks.length===1){
              const first=rhs.arguments[0];
              const schema=rhs.arguments.length===2 && callbacks[0]===rhs.arguments[1] &&
                ts.isIdentifier(first) ? contracts.schemas.get(first.text) : null;
              define(name,callbacks[0],rhs.expression.text,schema);
            }
          }
        }
        if(n.parent.parent.modifiers?.some(m=>m.kind===ts.SyntaxKind.ExportKeyword))exports.push([name,name]);
        if(ts.isCallExpression(rhs)&&/^(express|express\.Router|Router|fastify)$/.test(rhs.expression.getText(file)))hosts.add(name);
      }
    }
    if(ts.isFunctionDeclaration(n)&&n.body){
      const id=n.name?n.name.text:"default";
      define(id,n);
      if(n.modifiers?.some(m=>m.kind===ts.SyntaxKind.DefaultKeyword))exports.push(["default",id]);
      else if(n.modifiers?.some(m=>m.kind===ts.SyntaxKind.ExportKeyword))exports.push([id,id]);
    }
    if(ts.isExportAssignment(n)&&ts.isIdentifier(n.expression))exports.push(["default",n.expression.text]);
    if(ts.isExportAssignment(n)&&fn(n.expression)){
      define("default",n.expression);
      exports.push(["default","default"]);
    }
    if(ts.isExportDeclaration(n)&&!n.moduleSpecifier&&n.exportClause&&ts.isNamedExports(n.exportClause)){
      for(const p of n.exportClause.elements)exports.push([p.name.text,(p.propertyName||p.name).text]);
    }
    if(ts.isBinaryExpression(n)&&n.operatorToken.kind===ts.SyntaxKind.EqualsToken){
      const m=/^(?:module\.)?exports(?:\.(\w+))?$/.exec(n.left.getText(file));
      if(m){
        const key=m[1]||"default";
        if(ts.isIdentifier(n.right))exports.push([key,n.right.text]);
        if(fn(n.right))define(key,n.right);
      }
    }
    if(ts.isCallExpression(n)){
      register(n);
      if(ts.isPropertyAccessExpression(n.expression)&&/^(exec|execute|query|prepare)$/.test(n.expression.name.text)){
        const s=literal(n.arguments[0]);
        if(s&&/\bcreate\s+table\b/i.test(s))schema.push(s);
      }
    }
    ts.forEachChild(n,walk);
  }
  walk(file);
  return {portable:portable?.result,imports,defs,routes,mounts,schema,issues,exports,client,...evidence.data};
}
lines.on("line",line=>{
  try {
    const rows=JSON.parse(line).map(([name,body,next])=>scan(name,body,next));
    process.stdout.write(JSON.stringify(rows)+"\n");
  }catch{
    process.stdout.write("null\n");
  }
});
