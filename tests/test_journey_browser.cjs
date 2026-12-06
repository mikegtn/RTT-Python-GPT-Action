// Optional DOM/bridge integration test: npm install --prefix /tmp/trainbrain-ui-test --no-save jsdom@26.1.0
// NODE_PATH=/tmp/trainbrain-ui-test/node_modules node --test tests/test_journey_browser.cjs
const {test}=require("node:test");
const assert=require("node:assert/strict");
const fs=require("node:fs");
const path=require("node:path");
const {JSDOM}=require("jsdom");
const html=fs.readFileSync(path.join(__dirname,"../rtt_app/ui/journey.html"),"utf8");
const id="gb-nr:G01162:2026-09-19";
const url="https://rail.mikegtn.net/mcp/progress/"+"a".repeat(32)+".png";
const staticLinkText="View this information as a static image";
const response={
 structuredContent:{uniqueIdentity:id,state:"between_calls",evaluatedAt:"2026-09-19T19:35:00Z",latenessMinutes:13,from:{callIndex:0,name:"Taunton"},to:{callIndex:1,name:"Tiverton Parkway"},imageUrl:url},
 _meta:{trainbrainSchematic:{uniqueIdentity:id,operator:"GWR",headcode:"1C00",replay:true,stops:[
  {callIndex:0,name:"Taunton",calling:true,platform:"4 · Booked",bookedPlatform:null,times:{arrival:{booked:"20:20:00",actual:"20:29:15",delaySeconds:555},departure:{booked:"20:20:00",actual:"20:30:30",delaySeconds:630}}},
  {callIndex:1,name:"Tiverton Parkway",calling:true,platform:"2 · Booked",bookedPlatform:null,times:{arrival:{booked:"20:40:00",actual:null,delaySeconds:null},departure:{booked:"20:42:00",actual:null,delaySeconds:null}}}
 ]}}
};
const turn=()=>new Promise(resolve=>setImmediate(resolve));
async function setup({result=response,asOf="2026-09-19T20:35:00+01:00",initialArgs=null,toolHandler=null,hostCapabilities={serverTools:{},openLinks:{}},openLinkResult={}}={}){
 const messages=[];let deliver,refreshResult=result;
 const dom=new JSDOM(html,{runScripts:"dangerously",url:"https://sandbox.example",beforeParse(w){
  w.ResizeObserver=class{observe(){}disconnect(){}};
  const parent={postMessage(msg){
   messages.push(JSON.parse(JSON.stringify(msg)));
   if(msg.method==="ui/initialize")queueMicrotask(()=>deliver({id:msg.id,result:{protocolVersion:"2026-01-26",hostCapabilities,hostContext:{theme:"dark",availableDisplayModes:["inline","fullscreen"],displayMode:"inline"}}}));
   if(msg.method==="ui/notifications/initialized")queueMicrotask(()=>{deliver({method:"ui/notifications/tool-input",params:{arguments:initialArgs||{unique_identity:id,...(asOf?{as_of:asOf}:{})}}});deliver({method:"ui/notifications/tool-result",params:result})});
   if(msg.method==="tools/call")queueMicrotask(()=>deliver({id:msg.id,result:toolHandler?toolHandler(msg.params):refreshResult}));
   if(msg.method==="ui/request-display-mode")queueMicrotask(()=>deliver({id:msg.id,result:{mode:msg.params.mode}}));
   if(msg.method==="ui/open-link")queueMicrotask(()=>deliver({id:msg.id,result:openLinkResult}));
  }};
  Object.defineProperty(w,"parent",{value:parent});
  deliver=payload=>w.dispatchEvent(new w.MessageEvent("message",{source:parent,data:{jsonrpc:"2.0",...payload}}));
 }});
 await turn();await turn();
 const get=k=>dom.window.document.getElementById(k);
 return {dom,get,messages,deliver,setRefreshResult:r=>refreshResult=r}
}
test("handshake, station details, exact historical refresh, fullscreen and teardown",async()=>{
 const h=await setup();const {dom,get,messages,deliver}=h;
 try{
  assert.equal(messages[0].method,"ui/initialize");
  assert.match(get("title").textContent,/Taunton → Tiverton Parkway/);
  assert.equal(dom.window.document.documentElement.dataset.theme,"dark");
  assert.equal(get("stops").querySelectorAll("li").length,2);
  assert.match(get("stops").textContent,/4 · Booked/);
  assert.match(get("stops").textContent,/Actual 20:30:30/);
  assert.match(get("stops").textContent,/Actual —/);
  const details=get("stops").querySelector("details");details.open=true;
  assert.match(details.textContent,/9¼ min late/);
  assert.match(details.textContent,/10½ min late/);
  assert.doesNotMatch(details.textContent,/\b(?:555|630)s late/);
  assert.equal(get("stops").hidden,false);
  get("refresh").click();await turn();assert.deepEqual(messages.find(m=>m.method==="tools/call").params,{name:"getServiceSchematic",arguments:{unique_identity:id,as_of:"2026-09-19T20:35:00+01:00"}});
  assert.equal(get("stops").querySelector("details").open,true);
  get("expand").click();await turn();assert.equal(get("expand").textContent,"Return inline");
  h.setRefreshResult({...response,structuredContent:{...response.structuredContent,uniqueIdentity:"wrong"}});
  get("refresh").click();await turn();assert.match(get("notice").textContent,/identity mismatch/);assert.equal(get("identity").textContent,id);
  deliver({id:99,method:"ui/resource-teardown",params:{reason:"closed"}});assert.ok(messages.some(m=>m.id===99&&m.result));
 }finally{dom.window.close()}
});
test("lateness displays quarter-minute increments and preserves early, on-time and late status",async()=>{
 const h=await setup();
 try{
  const cases=[
   [12.76,"12¾ min late"],[-0.25,"¼ min early"],[0.5,"½ min late"],[1.25,"1¼ min late"],
   [1.99,"2 min late"],[0,"On time"],[0.1,"Under ¼ min late"],[-0.1,"Under ¼ min early"]
  ];
  for(const [latenessMinutes,expected] of cases){
   h.setRefreshResult({...response,structuredContent:{...response.structuredContent,latenessMinutes}});
   h.get("refresh").click();await turn();
   assert.equal(h.get("evaluated").textContent.split(" · ").at(-1),expected,`Lateness of ${latenessMinutes} minutes`);
  }
  h.setRefreshResult({...response,structuredContent:{...response.structuredContent,latenessMinutes:null}});
  h.get("refresh").click();await turn();
  assert.doesNotMatch(h.get("evaluated").textContent,/ · /);
 }finally{h.dom.window.close()}
});
test("native progress provides a final text link to the existing static image",async()=>{
 const h=await setup();
 try{
  const {document}=h.dom.window;
  const buttonLabels=[...document.querySelectorAll("button")].map(button=>button.textContent.trim());
  assert.ok(!buttonLabels.includes("Interactive")&&!buttonLabels.includes("Original PNG"));
  assert.equal(h.get("stops").hidden,false);
  assert.equal(h.get("png").hidden,true);
  const link=h.get("static-link");
  assert.equal(link?.tagName,"A");
  assert.equal(link.textContent.trim(),staticLinkText);
  assert.equal(link.hidden,false);
  assert.equal(link.tabIndex,0);
  assert.ok(document.querySelector("footer").contains(link));
  link.click();await turn();
  assert.deepEqual(h.messages.find(m=>m.method==="ui/open-link").params,{url});
  assert.equal(h.messages.filter(m=>m.method==="tools/call").length,0);
 }finally{h.dom.window.close()}
});
test("static image opens inline when the host cannot open links",async()=>{
 const h=await setup({hostCapabilities:{serverTools:{}}});
 try{
  const link=h.get("static-link");
  assert.equal(link?.hidden,false);
  link.click();await turn();
  assert.equal(h.get("png").hidden,false);
  assert.equal(h.get("png").src,url);
  assert.equal(h.messages.filter(m=>m.method==="ui/open-link").length,0);
  h.get("formation-tab").click();
  assert.equal(h.get("png").hidden,true);
 }finally{h.dom.window.close()}
});
test("static image opens inline when the host denies the open-link request",async()=>{
 const h=await setup({openLinkResult:{isError:true}});
 try{
  h.get("static-link").click();await turn();
  assert.deepEqual(h.messages.find(m=>m.method==="ui/open-link").params,{url});
  assert.equal(h.get("png").hidden,false);
  assert.equal(h.get("png").src,url);
 }finally{h.dom.window.close()}
});
test("PNG-only fallback and rejects external image URLs",async()=>{
 const h=await setup({result:{structuredContent:response.structuredContent},asOf:null});
 try{
  assert.equal(h.get("png").hidden,false);assert.equal(h.get("stops").hidden,true);
  h.setRefreshResult({structuredContent:{...response.structuredContent,imageUrl:"https://attacker.example/fake.png"}});
  h.get("refresh").click();await turn();
  assert.equal(h.get("png").hasAttribute("src"),false);
  assert.equal(h.dom.window.document.querySelector('a[href="https://attacker.example/fake.png"]'),null);
  assert.deepEqual(h.messages.find(m=>m.method==="tools/call").params.arguments,{unique_identity:id});
 }finally{h.dom.window.close()}
});

test("unified multi-leg journey, snapshot and exact service selection",async()=>{
 const second="gb-nr:OTHER:2026-09-19";
 const legs=[{unique_identity:id,origin:"TAU",destination:"TVP"},{unique_identity:second,origin:"TVP",destination:"PLY"}];
 const mapUrl="https://rail.mikegtn.net/mcp/assets/maps/"+"b".repeat(24);
 const warning="No intermediate route anchor for RDNGMLW.";
 const route={structuredContent:{origin:"Taunton",destination:"Plymouth",mileage:62,routeBasis:"Inferred topology",attribution:"OpenStreetMap contributors",routing_warnings:[warning],legs:[{uniqueIdentity:id,origin:{code:"TAU",name:"Taunton"},destination:{code:"TVP",name:"Tiverton Parkway"}},{uniqueIdentity:second,origin:{code:"TVP",name:"Tiverton Parkway"},destination:{code:"PLY",name:"Plymouth"}}],mapUrl},_meta:{trainbrainJourney:{legs}}};
 const service=JSON.parse(JSON.stringify(response));
 service.structuredContent.uniqueIdentity=second;service._meta.trainbrainSchematic.uniqueIdentity=second;
 service._meta.trainbrainSchematic.replay=false;service._meta.trainbrainSchematic.stops[0].allocationIndex=1;
 service._meta.trainbrainSchematic.allocations=[{index:1,leadingClass:"802",vehicles:9,units:[{identity:"802112",stockType:"unit",vehicles:9}]}];
 const h=await setup({result:route,initialArgs:{legs},toolHandler:({name})=>name==="getRailMapSnapshot"?{structuredContent:{mapUrl,mapImageUrl:mapUrl+".png"}}:service});
 try{
  assert.match(h.get("journey-title").textContent,/Taunton → Plymouth/);
  assert.equal(h.get("leg-select").options.length,2);
  assert.equal(h.get("map-panel").hidden,false);
  assert.equal(h.messages.filter(m=>m.method==="tools/call").length,0);
  assert.match(h.get("map-note").textContent,/Inferred topology · 62\.0 miles · OpenStreetMap contributors/);
  assert.doesNotMatch(h.get("map-note").textContent,/RDNGMLW/);
  const notes=h.get("map-panel").querySelector("details");
  assert.equal(notes?.open,false);
  const summary=notes.querySelector("summary");
  assert.equal(summary?.textContent.trim(),"Notes");
  assert.match(notes.textContent,/RDNGMLW/);
  summary.click();
  assert.equal(notes.open,true);
  h.get("load-map").click();await turn();
  assert.equal(h.get("map-image").src,mapUrl+".png");
  assert.equal(h.get("map-panel").querySelector("details").open,true);
  assert.doesNotMatch(h.get("map-note").textContent,/RDNGMLW/);
  assert.deepEqual(h.messages.find(m=>m.method==="tools/call").params,{name:"getRailMapSnapshot",arguments:{map_id:"b".repeat(24)}});
  h.get("leg-select").value="1";h.get("load-leg").click();await turn();
  assert.equal(h.get("identity").textContent,second);
  assert.match(h.get("journey-note").textContent,/Tiverton Parkway → Plymouth/);
  h.get("formation-tab").click();assert.match(h.get("formation-list").textContent,/802112/);
  h.get("refresh").click();await turn();assert.deepEqual(h.messages.filter(m=>m.method==="tools/call").at(-1).params.arguments,{unique_identity:second});
  h.get("map-tab").click();assert.equal(h.get("map-image").src,mapUrl+".png");
  h.get("open-map").click();await turn();assert.equal(h.messages.find(m=>m.method==="ui/open-link").params.url,mapUrl);
  h.get("map-tab").click();assert.equal(h.get("stops").hidden,false);
 }finally{h.dom.window.close()}
});
test("single-service map request preserves exact dated identity and returned endpoint codes",async()=>{
 const live=JSON.parse(JSON.stringify(response));live._meta.trainbrainSchematic.replay=false;
 live._meta.trainbrainSchematic.stops[0].code="TAU";live._meta.trainbrainSchematic.stops[1].code="TVP";
 const legs=[{unique_identity:id,origin:"TAU",destination:"TVP"}],mapUrl="https://rail.mikegtn.net/mcp/assets/maps/"+"c".repeat(24);
 const h=await setup({result:live,asOf:null,toolHandler:({name})=>name==="getJourneyRoute"?{structuredContent:{mapUrl,mileage:11},_meta:{trainbrainJourney:{legs}}}:{structuredContent:{mapUrl,mapImageUrl:"https://attacker.example/fake.png"}}});
 try{
  h.get("map-tab").click();h.get("load-map").click();await turn();await turn();
  assert.deepEqual(h.messages.find(m=>m.method==="tools/call").params,{name:"getJourneyRoute",arguments:{legs}});
  assert.equal(h.get("map-image").hasAttribute("src"),false);
  assert.match(h.get("map-note").textContent,/unavailable/);
  const notes=h.get("map-panel").querySelector("details");
  assert.ok(!notes||notes.hidden);
 }finally{h.dom.window.close()}
});

test("TIGER enrichment uses exact dated identity and station; renders only reported class and orientation",async()=>{
 const live=JSON.parse(JSON.stringify(response));live._meta.trainbrainSchematic.replay=false;
 const lookup={unique_identity:id,uid:"G01162",departure_date:"2026-09-19",stations:[{station:"TAU",tiploc:"TAUNTON",name:"Taunton",callIndex:0},{station:"TVP",tiploc:"TIVIPW",name:"Tiverton Parkway",callIndex:1}]};
 live._meta.trainbrainSchematic.tigerLookup=lookup;
 live._meta.trainbrainSchematic.allocations=[{index:0,leadingClass:"802",vehicles:3,units:[{identity:"802112",stockType:"unit",vehicles:3}]}];
 let tiger={structuredContent:{rtt:{scheduleMetadata:{uniqueIdentity:id}},coachEnrichmentApplied:true,conflicts:[],tiger:{source:"TIGER",uid:"G01162",station:"TAUNTON",departureDate:"2026-09-19",dateVerified:true,orientationKnown:true,totalCoaches:3,coaches:[{coachLetter:"K",coachNumber:1,firstClass:true,standardClass:false,position:"front"},{coachLetter:"J",coachNumber:2,firstClass:true,standardClass:true,position:"intermediate",wheelchairs:true},{coachLetter:"A",coachNumber:3,firstClass:null,standardClass:null,position:"rear"}]}}};
 const h=await setup({result:live,asOf:null,toolHandler:()=>tiger});
 try{
  h.get("formation-tab").click();assert.equal(h.get("coach-panel").hidden,false);
  assert.equal(h.messages.filter(m=>m.method==="tools/call").length,0);
  h.get("load-coaches").click();await turn();
  assert.deepEqual(h.messages.find(m=>m.method==="tools/call").params,{name:"getTigerServiceDetails",arguments:{unique_identity:id,uid:"G01162",departure_date:"2026-09-19",station:"TAU",tiploc:"TAUNTON"}});
  assert.match(h.get("coach-list").textContent,/KFirst reportedCoach 1Front/);
  assert.match(h.get("coach-list").textContent,/First \/ Standard/);
  assert.match(h.get("coach-list").textContent,/Class not indicated/);
  assert.match(h.get("coach-list").textContent,/Wheelchair/);
  assert.match(h.get("coach-note").textContent,/front to rear/);
  tiger.structuredContent.tiger.orientationKnown=false;
  h.get("load-coaches").click();await turn();
  assert.match(h.get("coach-note").textContent,/Direction unknown/);
  assert.doesNotMatch(h.get("coach-list").textContent,/Front|Rear/);
  tiger.structuredContent.tiger.departureDate="2026-09-20";
  h.get("load-coaches").click();await turn();assert.equal(h.get("coach-list").children.length,0);
  assert.match(h.get("coach-note").textContent,/not verified/);
  tiger.structuredContent.tiger.departureDate="2026-09-19";
  tiger.structuredContent.conflicts=[{field:"totalCoaches",rtt:9,tiger:3}];
  h.get("load-coaches").click();await turn();assert.match(h.get("coach-note").textContent,/disagree/);
  assert.match(h.get("formation-list").textContent,/802112/);
  tiger.structuredContent.conflicts=[];
  h.get("load-coaches").click();await turn();assert.equal(h.get("coach-list").children.length,3);
  h.get("coach-station").value="1";h.get("coach-station").dispatchEvent(new h.dom.window.Event("change"));
  assert.equal(h.get("coach-list").children.length,0);
 }finally{h.dom.window.close()}
});
test("TIGER lookup suppressed in historical replay",async()=>{
 const replay=JSON.parse(JSON.stringify(response));replay._meta.trainbrainSchematic.tigerLookup={unique_identity:id,stations:[{station:"TAU",tiploc:"TAUNTON",name:"Taunton",callIndex:0}]};
 const h=await setup({result:replay});
 try{h.get("formation-tab").click();assert.equal(h.get("coach-panel").hidden,true);h.get("load-coaches").click();await turn();assert.equal(h.messages.filter(m=>m.method==="tools/call").length,0)}
 finally{h.dom.window.close()}
});

test("native-first card refresh keeps progress native and loads a PNG only when requested",async()=>{
 const native=JSON.parse(JSON.stringify(response));delete native.structuredContent.imageUrl;native._meta.trainbrainNativeOnly=true;
 const h=await setup({result:native,toolHandler:({name})=>name==="showJourneyCard"?native:response});
 try{
  const args={unique_identity:id,as_of:"2026-09-19T20:35:00+01:00"};
  assert.equal(h.get("stops").hidden,false);
  assert.equal(h.messages.filter(m=>m.method==="tools/call").length,0);
  h.get("refresh").click();await turn();
  assert.deepEqual(h.messages.filter(m=>m.method==="tools/call").map(m=>m.params),[{name:"showJourneyCard",arguments:args}]);
  const link=h.get("static-link");
  assert.equal(link?.hidden,false);
  link.click();await turn();
  assert.deepEqual(h.messages.filter(m=>m.method==="tools/call").map(m=>m.params),[
   {name:"showJourneyCard",arguments:args},
   {name:"getServiceSchematic",arguments:args}
  ]);
  assert.deepEqual(h.messages.find(m=>m.method==="ui/open-link").params,{url});
  assert.equal(h.get("stops").hidden,false);
 }finally{h.dom.window.close()}
});
test("static image link is unavailable when there is no image and the host cannot request one",async()=>{
 const result={...response,structuredContent:{...response.structuredContent,imageUrl:undefined}};
 const h=await setup({result,hostCapabilities:{openLinks:{}}});
 try{
  assert.equal(h.get("stops").hidden,false);
  assert.ok(!h.get("static-link")||h.get("static-link").hidden);
 }finally{h.dom.window.close()}
});
test("on-demand static image rejects mismatched services and untrusted URLs",async()=>{
 const result={...response,structuredContent:{...response.structuredContent,imageUrl:undefined}};
 let imageResult;
 const h=await setup({result,toolHandler:()=>imageResult});
 try{
  const link=h.get("static-link");
  assert.equal(link?.hidden,false);
  for(const invalid of [
   {uniqueIdentity:"gb-nr:OTHER:2026-09-19",imageUrl:url},
   {uniqueIdentity:id,imageUrl:"https://attacker.example/fake.png"}
  ]){
   imageResult={structuredContent:invalid};
   link.click();await turn();
   assert.equal(h.get("png").hidden,true);
   assert.equal(h.get("identity").textContent,id);
   assert.ok(!h.messages.some(m=>m.method==="ui/open-link"));
  }
  assert.equal(h.messages.filter(m=>m.method==="tools/call").length,2);
 }finally{h.dom.window.close()}
});
