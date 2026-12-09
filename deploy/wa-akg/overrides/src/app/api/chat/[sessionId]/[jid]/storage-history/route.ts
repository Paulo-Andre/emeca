import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { proto } from "@whiskeysockets/baileys";
import { waManager } from "@/modules/whatsapp/manager";
import { getAuthenticatedUser, canAccessSession } from "@/lib/api-auth";

const PAGE = 50;
const JID = /^[0-9:-]{5,85}@(lid|s\.whatsapp\.net|c\.us|g\.us)$/;
const ID = /^[a-zA-Z0-9_-]{1,120}$/;
const recent = new Map<string, number>();
const PROBE_TTL = 15 * 60 * 1000;
type Probe = {
    remoteJid: string; aliases: string[]; anchorKey: string; anchorAt: number; expires: number;
    requestId?: string; keys: Set<string>; pending: Map<string, Set<string>>;
    dispose: () => void;
};
const probes = new Map<string, Probe>();
function pruneProbes() {
    const now = Date.now();
    for (const [key, probe] of probes) if (probe.expires <= now) {
        probe.dispose();
        probes.delete(key);
    }
}
function probeKey(sessionDbId:string, anchorId:string) { return sessionDbId + ":" + anchorId; }

type Ctx = { params: Promise<{ sessionId: string; jid: string }> };
const fail = (status: number, error: string) => NextResponse.json({status:false,error}, {status});
async function context(request: NextRequest, ctx: Ctx) {
    const { sessionId, jid } = await ctx.params;
    if (!ID.test(sessionId) || !JID.test(jid)) return fail(400,"Identificador inválido");
    const user = await getAuthenticatedUser(request);
    if (!user) return fail(401,"Não autenticado");
    if (!await canAccessSession(user.id,user.role,sessionId)) return fail(403,"Sem permissão");
    const session = await prisma.session.findUnique({where:{sessionId},select:{id:true,status:true}});
    if (!session) return fail(404,"Sessão não encontrada");
    const contact = await prisma.contact.findFirst({where:{sessionId:session.id,OR:[{jid},{lid:jid},{remoteJidAlt:jid}]},select:{jid:true,lid:true,remoteJidAlt:true}});
    const aliases = [...new Set([jid,contact?.jid,contact?.lid,contact?.remoteJidAlt].filter((v):v is string=>typeof v==="string" && JID.test(v)))];
    return {sessionId,session,aliases};
}

export async function GET(request: NextRequest, ctx: Ctx) {
    const c = await context(request,ctx);
    if (c instanceof NextResponse) return c;
    const before = request.nextUrl.searchParams.get("before") || "";
    const beforeId = request.nextUrl.searchParams.get("beforeId") || "";
    const time = before ? new Date(before) : null;
    if (Boolean(before)!==Boolean(beforeId) || (time && (!Number.isFinite(time.getTime()) || !ID.test(beforeId)))) return fail(400,"Cursor inválido");
    const rows = await prisma.message.findMany({
        where:{sessionId:c.session.id,remoteJid:{in:c.aliases},...(time?{OR:[{timestamp:{lt:time}},{timestamp:time,id:{lt:beforeId}}]}:{})},
        orderBy:[{timestamp:"desc"},{id:"desc"}],take:PAGE+1
    });
    const hasMore = rows.length>PAGE;
    if(hasMore) rows.pop();
    pruneProbes();
    const probe = beforeId ? probes.get(probeKey(c.session.id,beforeId)) : undefined;
    let recovery;
    if (probe && c.aliases.includes(probe.remoteJid)) {
        const keys = [...probe.keys];
        // Confirmar persistência dos IDs efetivamente retornados no evento
        // correlacionado, nunca confundir dados preexistentes ou ACK com prova.
        const persisted = keys.length ? await prisma.message.count({
            where:{sessionId:c.session.id,remoteJid:{in:probe.aliases},keyId:{in:keys}}
        }) : 0;
        recovery = {state:keys.length ? "received" : "requested", received:keys.length,
            persisted, recoveryVerified:false}; // conteúdo e anexos exigem comparação em homologação
    }
    return NextResponse.json({status:true,data:rows.reverse(),meta:{protocol:1,hasMore,...(recovery?{recovery}:{})}}, {headers:{"Cache-Control":"private, no-store"}});
}

export async function POST(request: NextRequest, ctx: Ctx) {
    const c = await context(request,ctx);
    if (c instanceof NextResponse) return c;
    const body = await request.json().catch(()=>null);
    if(typeof body?.anchor!=="string" || !ID.test(body.anchor)) return fail(400,"Âncora inválida");
    const anchor = await prisma.message.findFirst({where:{id:body.anchor,sessionId:c.session.id,remoteJid:{in:c.aliases}},select:{remoteJid:true,keyId:true,fromMe:true,senderJid:true,timestamp:true}});
    if(!anchor) return fail(404,"Âncora não encontrada");
    const instance = waManager.getInstance(c.sessionId);
    const sock = instance?.socket;
    if(c.session.status!=="CONNECTED" || instance?.status!=="CONNECTED" || !sock || typeof sock.fetchMessageHistory!=="function") return fail(503,"Histórico remoto indisponível");
    const now=Date.now();
    for(const [key,expires] of recent) if(expires<=now) recent.delete(key);
    const key=c.session.id+":"+anchor.remoteJid;
    if(recent.has(key) || recent.size>=2000) return fail(429,"Solicitação recente");
    pruneProbes();
    if(probes.size>=100) return fail(429,"Limite de verificações temporárias");
    const pkey=probeKey(c.session.id,body.anchor);
    if(probes.has(pkey)) return fail(429,"Já existe uma solicitação em verificação");
    recent.set(key,now+60_000);
    const probe:Probe={remoteJid:anchor.remoteJid,aliases:c.aliases,
        anchorKey:anchor.keyId,anchorAt:anchor.timestamp.getTime(),expires:now+PROBE_TTL,
        keys:new Set(),pending:new Map(),dispose:()=>{}};
    // O evento pode chegar antes de fetchMessageHistory resolver. Guardar
    // somente identificadores, de forma limitada, até conhecer o request ID.
    const onHistory = (event: unknown) => {
        const data=event as {syncType?:number,peerDataRequestSessionId?:string,
            messages?:{key?:{id?:string|null,remoteJid?:string|null,remoteJidAlt?:string|null},messageTimestamp?:unknown}[]};
        if(data.syncType!==proto.HistorySync.HistorySyncType.ON_DEMAND ||
            typeof data.peerDataRequestSessionId!=="string" || Date.now()>=probe.expires) return;
        const eventId=data.peerDataRequestSessionId;
        if(probe.requestId && probe.requestId!==eventId) return;
        const target=probe.requestId===eventId ? probe.keys :
            probe.pending.get(eventId) || new Set<string>();
        if(!probe.requestId && !probe.pending.has(eventId) && probe.pending.size>=5) return;
        for(const msg of data.messages || []) {
            if(target.size>=PAGE) break;
            const id=msg.key?.id;
            const seconds=Number(msg.messageTimestamp);
            if(id && id!==probe.anchorKey && Number.isFinite(seconds) && seconds>0 &&
                seconds*1000<=probe.anchorAt &&
                (probe.aliases.includes(msg.key?.remoteJid || "") || probe.aliases.includes(msg.key?.remoteJidAlt || ""))) target.add(id);
        }
        if(!probe.requestId) probe.pending.set(eventId,target);
    };
    const timer=setTimeout(()=>{ probe.dispose(); if(probes.get(pkey)===probe) probes.delete(pkey); },PROBE_TTL);
    timer.unref?.();
    probe.dispose=()=>{ clearTimeout(timer); sock.ev.off("messaging-history.set",onHistory); };
    sock.ev.on("messaging-history.set",onHistory);
    probes.set(pkey,probe);
    try {
        // Aceite do pedido não é prova de retorno. O store existente recebe a
        // resposta assíncrona, se houver. Nunca excluir dados com base no aceite.
        const requestId=await sock.fetchMessageHistory(PAGE,{remoteJid:anchor.remoteJid,id:anchor.keyId,fromMe:anchor.fromMe,...(anchor.remoteJid.endsWith("@g.us") && anchor.senderJid ? {participant:anchor.senderJid}:{})},anchor.timestamp.getTime());
        if(typeof requestId!=="string" || !requestId) throw new Error("Sem identificador do pedido");
        probe.requestId=requestId;
        probe.keys=probe.pending.get(requestId)||new Set();
        probe.pending.clear();
        return NextResponse.json({status:true,data:{state:"requested",recoveryVerified:false}}, {status:202});
    } catch {
        probe.dispose(); probes.delete(pkey);
        return fail(502,"Não foi possível solicitar o histórico remoto");
    }
}
