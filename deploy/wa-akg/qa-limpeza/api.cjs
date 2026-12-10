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
        prisma, waManager: {getInstance: () => socket}, canAccessSession: () => access,
        getAuthenticatedUser: () => user, NextResponse: {json: (body, options = {}) => ({body, status: options.status || 200})},
    };
    const {GET, POST} = require(bundle);
    const sid = "qa-old";
    const params = {params: Promise.resolve({sessionId: sid})};
    const post = (offset, more = {}) => POST({json: async () => ({protocol: 1, offset, ...more})}, params);
    user = null;
    assert.equal((await post(0)).status, 401);
    user = {id: "qa", role: "STAFF"};
    assert.equal((await post(0)).status, 403);
    user.role = "SUPERADMIN";
    access = false;
    assert.equal((await post(0)).status, 403);
    access = true;
    delete process.env.WA_AKG_LIMPEZA_PESSOAL_SESSAO;
    assert.equal((await post(0)).status, 403);
    process.env.WA_AKG_LIMPEZA_PESSOAL_SESSAO = "qa-other";
    assert.equal((await post(0)).status, 403);
    process.env.WA_AKG_LIMPEZA_PESSOAL_SESSAO = sid;
    assert.equal((await post(-1)).status, 400);
    assert.equal((await post(0, {protocol: 2})).status, 400);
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
    // A limpeza de registros não deve tocar no sistema de arquivos: uma
    // referência externa pode existir em um esquema antigo não enumerado.
    await fs.unlink("data/media/" + media);
    await fs.mkdir("data/media/" + media);
    await fs.writeFile("data/media/" + media + "/preservar", "fixture");
    const concurrent = await Promise.all([post(0), post(0)]);
    for (const res of concurrent) assert.equal(res.body.data.removed, 500);
    assert.equal((await post(0)).body.data.removed, 500);
    assert.equal((await post(500)).body.data.removed, 501);
    assert.equal((await post(501)).body.data.done, true);
    assert.equal(await prisma.message.count({where: {sessionId: old.id}}), 0);
    assert.equal(await prisma.contact.count({where: {sessionId: old.id}}), 0);
    assert.equal(await prisma.message.count({where: {sessionId: other.id}}), 1);
    assert.equal(await prisma.contact.count({where: {sessionId: other.id}}), 1);
    assert.equal(await fs.readFile("data/media/" + shared, "utf8"), "fixture");
    assert.equal(await fs.readFile("data/media/" + media + "/preservar", "utf8"), "fixture");
    console.log("MySQL: 501 mensagens, contato, concorrência, replay e isolamento de mídia validados.");
}
main().catch(error => {console.error(error); process.exitCode = 1;}).finally(async () => prisma?.$disconnect());
