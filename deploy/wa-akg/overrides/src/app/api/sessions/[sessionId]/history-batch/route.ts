import { NextRequest, NextResponse } from "next/server";
import { Prisma } from "@prisma/client";
import { prisma } from "@/lib/prisma";
import { waManager } from "@/modules/whatsapp/manager";
import { canAccessSession, getAuthenticatedUser } from "@/lib/api-auth";

import { endMediaSession, mediaBusy } from "@/lib/emeca-storage";
import { lstat, readdir, realpath, unlink } from "node:fs/promises";
import path from "node:path";

const BATCH = 500;
type Tx = Prisma.TransactionClient;
class Conflict extends Error {}
class AwaitLogout extends Error {}


// A comprovação de envio (BroadcastLog/Recipient) é independente da caixa.
function auxiliary(tx: Tx, id: string, sid: string) {
    const where = {sessionId: id};
    const labels = {sessionId: {in: [sid, id]}};
    return [
        {count:()=>tx.chatLabel.count({where:{label:labels}}), run:async()=>{
            const rows=await tx.chatLabel.findMany({where:{label:labels},take:BATCH,select:{id:true}});
            return tx.chatLabel.deleteMany({where:{label:labels,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.label.count({where:labels}), run:async()=>{
            const rows=await tx.label.findMany({where:labels,take:BATCH,select:{id:true}});
            return tx.label.deleteMany({where:{...labels,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.group.count({where}), run:async()=>{
            const rows=await tx.group.findMany({where,take:BATCH,select:{id:true}});
            return tx.group.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.story.count({where}), run:async()=>{
            const rows=await tx.story.findMany({where,take:BATCH,select:{id:true}});
            return tx.story.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.autoReply.count({where}), run:async()=>{
            const rows=await tx.autoReply.findMany({where,take:BATCH,select:{id:true}});
            return tx.autoReply.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.scheduledMessage.count({where}), run:async()=>{
            const rows=await tx.scheduledMessage.findMany({where,take:BATCH,select:{id:true}});
            return tx.scheduledMessage.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.botConfig.count({where}), run:async()=>{
            const rows=await tx.botConfig.findMany({where,take:BATCH,select:{id:true}});
            return tx.botConfig.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.webhookLog.count({where:{webhook:where}}), run:async()=>{
            const rows=await tx.webhookLog.findMany({where:{webhook:where},take:BATCH,select:{id:true}});
            return tx.webhookLog.deleteMany({where:{webhook:where,id:{in:rows.map(row=>row.id)}}});
        }},
        {count:()=>tx.webhook.count({where}), run:async()=>{
            const rows=await tx.webhook.findMany({where,take:BATCH,select:{id:true}});
            return tx.webhook.deleteMany({where:{...where,id:{in:rows.map(row=>row.id)}}});
        }},
    ];
}
async function auxiliaryCount(tx: Tx, id:string, sid:string) {
    return (await Promise.all(auxiliary(tx,id,sid).map(table=>table.count()))).reduce((a,b)=>a+b,0);
}
async function auxiliaryBatch(tx: Tx, id:string, sid:string) {
    for (const table of auxiliary(tx,id,sid)) {
        const result=await table.run();
        if (result.count) return result.count;
    }
    return 0;
}

// Somente arquivos regulares de proprietário comprovado. Uma repetição
// após falha reenumera o diretório, sem avançar a fila em caso de dúvida.
async function removeFiles(tx:Tx, id:string, sid:string) {
    let budget=BATCH;
    for (const descriptor of [true,false]) {
        const dir=descriptor ? path.resolve("data","emeca-media",sid) : path.resolve("data","media");
        const actual=await realpath(dir).catch(error=>{
            if(error.code==="ENOENT") return null;
            throw error;
        });
        if (!actual) continue;
        if (actual!==dir) throw new Conflict();
        const files:string[]=[];
        for (const name of await readdir(dir)) {
            if (!name.startsWith(sid+"-")) {
                if(descriptor) throw new Conflict();
                continue;
            }
            const suffix=name.slice(sid.length+1);
            if (descriptor ? !/^[a-f0-9]{64}\.[a-z0-9]{2,5}\.json$/.test(suffix)
                           : !/^[a-zA-Z0-9]+\.[a-zA-Z0-9]{1,10}$/.test(suffix)) throw new Conflict();
            if(files.length===budget) break;
            files.push(name);
        }
        if(!files.length) continue;
        const urls=files.map(f=>"/api/media/"+(descriptor?f.slice(0,-5):f));
        const refs={sessionId:{not:id},mediaUrl:{in:urls}};
        if(await tx.message.count({where:refs}) || await tx.story.count({where:refs})
            || await tx.scheduledMessage.count({where:refs}) || await tx.autoReply.count({where:refs})) throw new Conflict();
        for(const name of files) {
            const file=path.join(dir,name);
            const stat=await lstat(file);
            if(!stat.isFile() || stat.nlink!==1) throw new Conflict();
            await unlink(file);
        }
        budget-=files.length;
        if(!budget) return true;
    }
    return false;
}

type RouteContext = { params: Promise<{sessionId: string}> };
const fail = (status: number, message: string) => NextResponse.json({status: false, message}, {status});

async function authorize(request: NextRequest, sessionId: string) {
    const user = await getAuthenticatedUser(request);
    if (!user) return fail(401, "Não autenticado");
    if (!/^[a-zA-Z0-9_-]{3,120}$/.test(sessionId)) return fail(400, "Sessão inválida");
    if (user.authMethod !== "apiKey" || !["OWNER", "SUPERADMIN"].includes(user.role) || !await canAccessSession(user.id, user.role, sessionId))
        return fail(403, "Sem permissão");
    return null;
}

export async function GET(request: NextRequest, { params }: RouteContext) {
    const { sessionId } = await params;
    const denied = await authorize(request, sessionId);
    if (denied) return denied;
    const session = await prisma.session.findUnique({where: {sessionId}, select: {sessionId: true, status: true}});
    if (!session || session.sessionId !== sessionId) return fail(404, "Sessão ausente");
    return NextResponse.json({status: true, data: {protocol: 1, cleanupProtocol: 2, sessionId, batchSize: BATCH, state: session.status}});
}

export async function POST(request: NextRequest, { params }: RouteContext) {
    const { sessionId } = await params;
    const denied = await authorize(request, sessionId);
    if (denied) return denied;
    const body = await request.json().catch(() => null);
    if (body?.protocol !== 2 || body.confirmSession !== sessionId)
        return fail(403, "Confirmação de sessão obrigatória.");
    if (!Number.isSafeInteger(body.offset) || body.offset < 0)
        return fail(400, "Protocolo ou posição inválidos");
    try {
        const result = await prisma.$transaction(async tx => {
            const locked = await tx.$queryRaw<{id: string}[]>`SELECT id FROM Session WHERE sessionId = ${sessionId} FOR UPDATE`;
            const session = await tx.session.findUnique({where: {sessionId}});
            const socket = waManager.getInstance(sessionId);
            if (!locked.length || !session || session.sessionId !== sessionId) throw new Conflict();
            if (session.status !== "LOGGED_OUT" ||
                (socket && !["LOGGED_OUT", "DISCONNECTED", "STOPPED"].includes(socket.status)) ||
                await tx.authState.count({where: {sessionId}})) throw new AwaitLogout();
            const id = session.id;
            const where = {sessionId: id};
            const config = session.config ?? {};
            if (typeof config !== "object" || Array.isArray(config)) throw new Conflict();
            if (config.emecaHistoryBatch !== undefined) throw new Conflict();
            if (await tx.scheduledMessage.count({where: {...where, status: "PENDING"}}) ||
                await tx.broadcastLog.count({where: {sessionId, status: "running"}}) ||
                mediaBusy(sessionId)) throw new Conflict();
            const previous = config.emecaCleanupV2;
            let total: number;
            let removed: number;
            if (previous === undefined) {
                total = await tx.message.count({where}) + await tx.contact.count({where})
                    + await auxiliaryCount(tx, id, sessionId);
                removed = 0;
            } else {
                if (!previous || typeof previous !== "object" || Array.isArray(previous) ||
                    typeof previous.total !== "number" || typeof previous.removed !== "number") throw new Conflict();
                total = previous.total;
                removed = previous.removed;
                if (!Number.isSafeInteger(total) || !Number.isSafeInteger(removed) ||
                    removed < 0 || removed > total) throw new Conflict();
            }
            // Resposta perdida: devolver o checkpoint confirmado, sem executar outro lote.
            if (body.offset > removed) throw new Conflict();
            if (body.offset === removed) {
                endMediaSession(sessionId);
                const rows = await tx.message.findMany({where, orderBy: {id: "asc"}, take: BATCH, select: {id: true}});
                if (rows.length) {
                    removed += (await tx.message.deleteMany({where: {...where, id: {in: rows.map(r => r.id)}}})).count;
                } else {
                    const contacts = await tx.contact.findMany({where, orderBy: {id: "asc"}, take: BATCH, select: {id: true}});
                    const ids = contacts.map(r => r.id);
                    if (ids.length && await tx.message.count({where: {contactId: {in: ids}, sessionId: {not: id}}}))
                        throw new Conflict();
                    if (ids.length) removed += (await tx.contact.deleteMany({where: {...where, id: {in: ids}}})).count;
                    else removed += await auxiliaryBatch(tx, id, sessionId);
                }
                if (removed > total) throw new Conflict();
                const checkpoint = {emecaCleanupV2: {total, removed}};
                await tx.session.update({where: {id}, data: removed === total
                    ? {config: checkpoint, qr: null, name: "Sessão encerrada"}
                    : {config: {...config, ...checkpoint}}});
            }
            if (removed === total) {
                if (await tx.message.count({where}) || await tx.contact.count({where})
                    || await auxiliaryCount(tx, id, sessionId)) throw new Conflict();
                if (await removeFiles(tx, id, sessionId)) {
                    return {protocol: 2, sessionId, total, removed, done:false, filesPending:true};
                }
            }
            return {protocol: 2, sessionId, total, removed, done: total === removed};
        }, {timeout: 30000});
        return NextResponse.json({status: true, data: result});
    } catch (error) {
        if (error instanceof AwaitLogout) return fail(425, "Aguardando logout e revogação das credenciais.");
        return fail(error instanceof Conflict ? 409 : 503, "Lote não confirmado. Verifique sessão, autenticação e armazenamento.");
    }
}
