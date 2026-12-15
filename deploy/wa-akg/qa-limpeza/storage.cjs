// Integração em MySQL descartável. O socket é simulado: NÃO comprova retorno do telefone.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const {createRequire} = require("node:module");
const {EventEmitter} = require("node:events");
const os = require("node:os");
const upstream=path.resolve(process.argv[2]);
const fromWA=createRequire(path.join(upstream,"package.json"));
const route=path.resolve(__dirname,"../overrides/src/app/api/chat/[sessionId]/[jid]/storage-history/route.ts");
if(process.env.DATABASE_URL!=="mysql://qa:qa-fixture@127.0.0.1:33306/emeca_batch_test") throw Error("Banco não descartável");
const prisma=new (fromWA("@prisma/client").PrismaClient)();
let user={id:"qa",role:"SUPERADMIN"}, access=true, socket=null;
class NextResponse {
  constructor(body,options={}) {this.body=body;this.status=options.status||200;}
  static json(body,options) {return new NextResponse(body,options);}
}
globalThis.storageFixture={normalizeMessageContent:m=>m,watchHistory:()=>()=>{},rememberMedia:()=>null,proto:{HistorySync:{HistorySyncType:{ON_DEMAND:6}}},prisma,NextResponse,waManager:{getInstance:()=>socket},getAuthenticatedUser:()=>user,canAccessSession:()=>access};
(async()=>{
 const tmp=await fs.mkdtemp(path.join(os.tmpdir(),"wa-storage-"));
 try{
  const bundle=path.join(tmp,"route.cjs");
  await fromWA("esbuild").build({entryPoints:[route],bundle:true,platform:"node",format:"cjs",outfile:bundle,plugins:[{name:"fixtures",setup(b){
   b.onResolve({filter:/^(next\/server|@\/|@whiskeysockets\/baileys$)/},a=>({path:a.path,namespace:"fixture"}));
   b.onLoad({filter:/.*/,namespace:"fixture"},()=>({contents:"module.exports=globalThis.storageFixture",loader:"js"}));
  }}]});
  const {GET,POST}=require(bundle);
  const sid="qa-storage",jid="5511999999999@s.whatsapp.net",other="5511888888888@s.whatsapp.net";
  const ctx={params:Promise.resolve({sessionId:sid,jid})};
  const get=(p={})=>GET({nextUrl:new URL("https://fixture.invalid/?"+new URLSearchParams(p))},ctx);
  const post=(anchor)=>POST({json:async()=>({anchor})},ctx);
  user=null;assert.equal((await get()).status,401);
  user={id:"qa",role:"SUPERADMIN"};access=false;assert.equal((await get()).status,403);access=true;
  const account=await prisma.user.create({data:{email:"storage@fixture.invalid",password:"fixture"}});
  const session=await prisma.session.create({data:{sessionId:sid,userId:account.id,name:"Fixture",status:"CONNECTED"}});
  const time=new Date("2026-01-01T12:00:00.000Z");
  const row=(id,remoteJid)=>({id,sessionId:session.id,fromMe:false,keyId:id,remoteJid,timestamp:time,content:"fixture"});
  await prisma.message.createMany({data:[...Array.from({length:105},(_,i)=>row("storage-"+String(i).padStart(3,"0"),jid)),row("storage-other",other)]});
  assert.equal((await get({before:"invalid",beforeId:"test"})).status,400);
  const first=(await get()).body;assert.equal(first.data.length,50);assert.equal(first.meta.hasMore,true);
  const second=(await get({before:time.toISOString(),beforeId:first.data[0].id})).body;
  const third=(await get({before:time.toISOString(),beforeId:second.data[0].id})).body;
  assert.equal(second.data.length,50);assert.equal(third.data.length,5);assert.equal(third.meta.hasMore,false);
  const ids=[...first.data,...second.data,...third.data].map(x=>x.id);
  assert.equal(new Set(ids).size,105);assert.ok(!ids.includes("storage-other"));
  assert.equal((await post("storage-other")).status,404);
  assert.equal((await post("storage-000")).status,503);
  const ev=new EventEmitter();
  let args;socket={status:"CONNECTED",socket:{ev,fetchMessageHistory:async(...a)=>{args=a;return "accepted-only";}}};
  const requested=await post("storage-000");
  assert.equal(requested.status,202);assert.equal(requested.body.data.recoveryVerified,false);
  assert.equal(args[0],50);assert.equal(args[1].remoteJid,jid);assert.equal(args[2],time.getTime());
  assert.equal((await post("storage-000")).status,429);
  const cursor={before:time.toISOString(),beforeId:"storage-000"};
  ev.emit("messaging-history.set",{syncType:6,peerDataRequestSessionId:"wrong",messages:[{key:{id:"wrong",remoteJid:jid},messageTimestamp:time.getTime()/1000-1}]});
  assert.equal((await get(cursor)).body.meta.recovery.received,0);
  ev.emit("messaging-history.set",{syncType:6,peerDataRequestSessionId:"accepted-only",messages:[{key:{id:"newly-recovered",remoteJid:jid},message:{conversation:"synthetic content"},messageTimestamp:time.getTime()/1000-1},{key:{id:"other",remoteJid:other},messageTimestamp:time.getTime()/1000-1}]});
  const page=(await get(cursor)).body;
  assert.equal(page.data.length,1);
  assert.equal(page.data[0].content,"synthetic content");
  assert.equal(page.data[0].keyId,"newly-recovered");
  assert.equal(page.data[0].timestamp.getTime(),time.getTime()-1000);
  assert.equal(await prisma.message.count({where:{sessionId:session.id}}),106);
  const evidence=page.meta.recovery;
  assert.equal(evidence.received,1);assert.equal(evidence.persisted,0);assert.equal(evidence.recoveryVerified,false);
  await prisma.message.create({data:{...row("newly-recovered",jid),timestamp:new Date(time.getTime()-1000)}});
  const stored=(await get(cursor)).body.meta.recovery;
  assert.equal(stored.persisted,1);assert.equal(stored.recoveryVerified,false);
  assert.equal(await prisma.message.count({where:{sessionId:session.id}}),107);
  console.log("Storage QA: 105 mensagens paginadas com empate; isolamento, autenticação, pedido/evento simulado correlacionado, persistência e preservação confirmados.");
 }finally{await fs.rm(tmp,{recursive:true,force:true});}
})().catch(e=>{console.error(e);process.exitCode=1;}).finally(()=>prisma.$disconnect());
