// Optional development check. No Node dependency at runtime.
const fs = require("node:fs");
const assert = require("node:assert/strict");
const vm = require("node:vm");
const ui = fs.readFileSync(__dirname + "/../mm_next/web_ui.html","utf8");
const room = fs.readFileSync(__dirname + "/../mm_next/room.html","utf8");
const script = html => html.split("<script>")[1].split("</script>")[0];
for (const html of [ui,room]) {
  const js = script(html);
  new vm.Script(js);
  const ids = [...html.matchAll(/\sid="([\w-]+)"/g)].map(m=>m[1]);
  for (const [,id] of js.matchAll(/\$\("([\w-]+)"\)/g)) {
    assert(ids.includes(id), "Missing control " + id);
  }
}
const js = script(ui);
const context = {};
vm.runInNewContext(js.slice(js.indexOf("  const DISPLAYS"),js.indexOf("  function applyDisplayClass"))
  + js.slice(js.indexOf("  function snapToDevice"),js.indexOf("  function buildScanTile"))
  + "\nthis.modes = CRT_MODES;",context);
assert.equal(context.modes.length,13);
for(const mode of context.modes) assert(ui.includes('value="'+mode+'"'));
let count=0;
for(const mode of ["dos","dense","pocket","blue"])
for(const [w,h] of [[320,568],[768,1024],[1440,900],[1920,1080],[3840,2160]])
for(const dpr of [1,1.25,1.5,2,3])
for(const choice of ["fit","1","2","3","4"]) {
  const g=context.displayGeometry(mode,w,h,dpr,choice);
  assert(g.scale > 0 && g.w*g.scale <= w+1e-8 && g.h*g.scale <= h+1e-8);
  assert(g.x >= 0 && g.y >= 0);
  if(choice !== "fit") assert(g.scale <= Number(choice));
  if(g.w<=w*dpr && g.h<=h*dpr) assert(Number.isInteger(g.scale*dpr));
  count++;
}
assert.equal(context.displayGeometry("dos",1440,900,2,"fit").scale,2);
assert.equal(context.displayGeometry("pocket",360,400,1,"fit").scale,1);
assert.equal(context.displayGeometry("dense",720,688,1,"fit").h,688);
for (const term of ["async function exportDraft","async function versions","async function runAction"]) {
  const start = js.indexOf(term);
  assert(js.slice(start,js.indexOf("\n  }",start)).includes("await flushPendingSync()"));
}
console.log("Both scripts compiled, all controls found, 13 displays and",count,"scale cases passed.");
