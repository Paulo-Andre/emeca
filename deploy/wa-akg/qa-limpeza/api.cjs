// Executar somente com o MySQL descartável do job de integração.
const assert = require("node:assert/strict");
const fs = require("node:fs/promises");
const path = require("node:path");
const { createRequire } = require("node:module");
const os = require("node:os");
const upstream = path.resolve(process.argv[2]);
const fromWA = createRequire(path.join(upstream, "package.json"));
const route = path.resolve(__dirname, "../overrides/src/app/api/sessions/[sessionId]/history-batch/route.ts");
const synthetic = "mysql://qa:qa-fixture@127.0.0.1:33306/emeca_batch_test";
const mysql = process.argv.includes("--mysql");
if (mysql && process.env.DATABASE_URL !== synthetic) throw Error("Banco de teste inesperado");
let user = {id: "qa", role: "SUPERADMIN"};
let access = true;
let socket;
let prisma;

async function main() {
    const tmp = await fs.mkdtemp(path.join(os.tmpdir(), "emeca-batch-"));
    const bundle = path.join(tmp, "route.cjs");
    await fromWA("esbuild").build({
        entryPoints: [route], bundle: true, platform: "node", format: "cjs", outfile: bundle,
        plugins: [{name: "fronteiras", setup(build) {
            build.onResolve({filter: /^(next\/server|@\/)/}, args => ({path: args.path, namespace: "fixture"}));
            build.onLoad({filter: /.*/, namespace: "fixture"}, () => ({contents:
                "module.exports = globalThis.waFixture", loader: "js"}));
        }}],
    });
    if (mysql) prisma = new (fromWA("@prisma/client").PrismaClient)();
    globalThis.waFixture = {
        mediaBusy:()=>false, endMediaSession:()=>{}, prisma, waManager: {getInstance: () => socket}, canAccessSession: () => access,
        getAuthenticatedUser: () => user, NextResponse: {json: (body, options = {}) => ({body, status: options.status || 200})},
    };
    const {GET, POST} = require(bundle);
    const sid = "qa-old";
    const params = {params: Promise.resolve({sessionId: sid})};
    const post = (offset, more = {}) => POST({json: async () => ({protocol: 2, confirmSession:sid, offset, ...more})}, params);
    user = null;
    assert.equal((await post(0)).status, 401);
    user = {id: "qa", role: "STAFF", authMethod:"apiKey"};
    assert.equal((await post(0)).status, 403);
    user.role = "SUPERADMIN";
    access = false;
    assert.equal((await post(0)).status, 403);
    access = true;
    user.authMethod="session";
    assert.equal((await post(0)).status, 403);
    user.authMethod="apiKey";
    assert.equal((await post(0,{confirmSession:"qa-other"})).status,403);
    assert.equal((await post(0,{protocol:1})).status,403);
    assert.equal((await post(-1)).status, 400);
    assert.equal((await post(0, {offset:0.5})).status, 400);
    assert.equal((await GET({}, {params: Promise.resolve({sessionId: "../qa"})})).status, 400);
    console.log("API: autenticação, permissão, sessão, protocolo e posição validados.");
    if (!mysql) return;
    process.chdir(tmp);
    await fs.mkdir("data/media", {recursive: true});
    const account = await prisma.user.create({data: {email: "qa@fixture.invalid", password: "fixture"}});
    const makeSession = sessionId => prisma.session.create({data: {userId: account.id, name: "Fixture", sessionId, status: "LOGGED_OUT"}});
    const old = await makeSession(sid);
    const other = await makeSession("qa-other");
    const media = "qa-old-owned.jpg";
    const shared = "qa-old-shared.jpg";
    for (const file of [media, shared]) await fs.writeFile("data/media/" + file, "fixture");
    function msg(sessionId, i, file) {
        return {id: sessionId + "-" + String(i).padStart(6, "0"), sessionId, fromMe: false, keyId: String(i), remoteJid: "qa", mediaUrl: file ? "/api/media/" + file : null};
    }
    await prisma.message.createMany({data: Array.from({length: 501}, (_, i) =>
        msg(old.id, i, [media, shared][i]))});
    await prisma.message.create({data: msg(other.id, 0, shared)});
    await prisma.contact.createMany({data: [old, other].map(s => ({sessionId: s.id, jid: "qa"}))});
    assert.equal((await GET({}, params)).body.data.batchSize, 500);
    socket = {status: "CONNECTED"};
    assert.equal((await post(0)).status, 425);
    socket = null;
    await prisma.authState.create({data: {sessionId: sid, key: "qa", value: "{}"}});
    assert.equal((await post(0)).status, 425);
    await prisma.authState.deleteMany({where: {sessionId: sid}});
    const descriptors="data/emeca-media/"+sid;
    await fs.mkdir(descriptors,{recursive:true});
    const descriptor=descriptors+"/"+sid+"-"+"a".repeat(64)+".jpg.json";
    await fs.writeFile(descriptor,"fixture");
    const label=await prisma.label.create({data:{sessionId:sid,name:"fixture",color:1}});
    await prisma.chatLabel.create({data:{labelId:label.id,chatJid:"fixture"}});
    const log=await prisma.broadcastLog.create({data:{sessionId:sid,total:0,message:"fixture",status:"completed"}});
    const concurrent = await Promise.all([post(0), post(0)]);
    for (const res of concurrent) assert.equal(res.body.data.removed, 500);
    assert.equal((await post(0)).body.data.removed, 500);
    assert.equal((await post(500)).body.data.removed, 501);
    assert.equal((await post(501)).body.data.removed,502);
    assert.equal((await post(502)).body.data.removed,503);
    // Uma referência de outra conta bloqueia a conclusão e preserva o arquivo.
    assert.equal((await post(503)).status,409);
    assert.equal(await fs.readFile("data/media/"+shared,"utf8"),"fixture");
    await fs.rename("data/media/"+shared,"data/media/qa-other-shared.jpg");
    assert.equal((await post(503)).body.data.done,true);
    assert.equal((await post(503)).body.data.done,true);
    await assert.rejects(fs.stat(descriptor),{code:"ENOENT"});
    await assert.rejects(fs.stat("data/media/"+media),{code:"ENOENT"});
    assert.equal(await prisma.label.count({where:{sessionId:sid}}),0);
    assert.equal(await prisma.broadcastLog.count({where:{id:log.id}}),1);
    assert.equal(await prisma.message.count({where: {sessionId: old.id}}), 0);
    assert.equal(await prisma.contact.count({where: {sessionId: old.id}}), 0);
    assert.equal(await prisma.message.count({where: {sessionId: other.id}}), 1);
    assert.equal(await prisma.contact.count({where: {sessionId: other.id}}), 1);
    assert.equal(await fs.readFile("data/media/qa-other-shared.jpg","utf8"),"fixture");
    console.log("MySQL: 501 mensagens, contato, concorrência, replay e isolamento de mídia validados.");
}
main().catch(error => {console.error(error); process.exitCode = 1;}).finally(async () => prisma?.$disconnect());
