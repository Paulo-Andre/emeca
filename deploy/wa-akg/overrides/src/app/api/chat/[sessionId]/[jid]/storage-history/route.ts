import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { createHash } from "node:crypto";
import { rememberMedia, watchHistory } from "@/lib/emeca-storage";
import { proto, normalizeMessageContent, type WAMessage } from "@whiskeysockets/baileys";
import { waManager } from "@/modules/whatsapp/manager";
import { getAuthenticatedUser, canAccessSession } from "@/lib/api-auth";

const PAGE = 50;
const JID = /^[0-9:-]{5,85}@(lid|s\.whatsapp\.net|c\.us|g\.us)$/;
const ID = /^[a-zA-Z0-9_-]{1,120}$/;
const recent = new Map<string, number>();
const PROBE_TTL = 15 * 60 * 1000;
type Entry = {
    id:string; keyId:string; remoteJid:string; senderJid:string|null; timestamp:Date;
    type:string; fromMe:boolean; pushName:string|null; content:string; mediaUrl:string|null;
};
function project(msg:WAMessage, session:string, expires:number, jid:string):Entry|null {
    const keyId=msg.key?.id;
    const seconds=Number(msg.messageTimestamp);
    if(!keyId || !Number.isFinite(seconds) || seconds<=0) return null;
    const body=normalizeMessageContent(msg.message);
    if(!body) return null;
    const type=body.imageMessage?"IMAGE":body.videoMessage?"VIDEO":body.audioMessage?"AUDIO":
        body.documentMessage?"DOCUMENT":body.stickerMessage?"STICKER":body.locationMessage?"LOCATION":
        body.contactMessage?"CONTACT":"TEXT";
    const content=body.conversation || body.extendedTextMessage?.text || body.imageMessage?.caption ||
        body.videoMessage?.caption || body.documentMessage?.caption || body.documentMessage?.fileName ||
        body.contactMessage?.displayName || body.locationMessage?.name || "";
    if(type==="TEXT" && !content) return null;
    const id="tmp_"+createHash("sha256").update(JSON.stringify([session,jid,keyId])).digest("hex");
    return {id,keyId,remoteJid:jid,senderJid:msg.key.participant||null,timestamp:new Date(seconds*1000),
        type,fromMe:Boolean(msg.key.fromMe),pushName:msg.pushName||null,content,
        mediaUrl:rememberMedia(msg,session,expires)};
}
type Probe = {
    session:string; rows:Map<string,Entry>; bytes:number;
    remoteJid: string; aliases: string[]; anchorKey: string; anchorAt: number; expires: number;
    requestId?: string; keys: Set<string>; pending: Map<string, WAMessage[]>;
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
    if(c.session.status==="LOGGED_OUT") return fail(409,"Sessão desvinculada");
    const rows = await prisma.message.findMany({
        where:{sessionId:c.session.id,remoteJid:{in:c.aliases},...(time?{OR:[{timestamp:{lt:time}},{timestamp:time,id:{lt:beforeId}}]}:{})},
        orderBy:[{timestamp:"desc"},{id:"desc"}],take:PAGE+1
    });
    const hasMore = rows.length>PAGE;
    if(hasMore) rows.pop();
    pruneProbes();
    const probe = beforeId ? probes.get(probeKey(c.session.id,beforeId)) : undefined;
    let recovery;
    const extra:Entry[]=[];
    if (probe && probe.session===c.sessionId && c.aliases.includes(probe.remoteJid)
            && time?.getTime()===probe.anchorAt) {
        const known=new Set(rows.map(row=>row.keyId));
        for(const entry of probe.rows.values()) if(!known.has(entry.keyId)) extra.push(entry);
        const keys = [...probe.keys];
        // Confirmar persistência dos IDs efetivamente retornados no evento
        // correlacionado, nunca confundir dados preexistentes ou ACK com prova.
        const persisted = keys.length ? await prisma.message.count({
            where:{sessionId:c.session.id,remoteJid:{in:probe.aliases},keyId:{in:keys}}
        }) : 0;
        recovery = {state:keys.length ? "received" : "requested", received:keys.length,
            persisted, temporary:extra.length, recoveryVerified:false}; // conteúdo e anexos exigem comparação em homologação
    }
    const merged=[...rows,...extra].sort((a,b)=>a.timestamp.getTime()-b.timestamp.getTime() ||
        (a.id===b.id?0:a.id<b.id?-1:1));
    return NextResponse.json({status:true,data:merged.slice(-PAGE),meta:{protocol:1,hasMore:hasMore||merged.length>PAGE,...(recovery?{recovery}:{})}}, {headers:{"Cache-Control":"private, no-store"}});
}

export async function POST(request: NextRequest, ctx: Ctx) {
    const c = await context(request,ctx);
    if (c instanceof NextResponse) return c;
    const body = await request.json().catch(()=>null);
    if(typeof body?.anchor!=="string" || !ID.test(body.anchor)) return fail(400,"Âncora inválida");
    pruneProbes();
    let cached: Entry|undefined;
    if(body.anchor.startsWith("tmp_")) {
        for(const probe of probes.values()) {
            if(probe.session!==c.sessionId || !c.aliases.includes(probe.remoteJid)) continue;
            cached=Array.from(probe.rows.values()).find(row=>row.id===body.anchor);
            if(cached) break;
        }
    }
    const anchor = cached ?? await prisma.message.findFirst({where:{id:body.anchor,sessionId:c.session.id,remoteJid:{in:c.aliases}},select:{remoteJid:true,keyId:true,fromMe:true,senderJid:true,timestamp:true}});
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
    const probe:Probe={session:c.sessionId,rows:new Map(),bytes:0,remoteJid:anchor.remoteJid,aliases:c.aliases,
        anchorKey:anchor.keyId,anchorAt:anchor.timestamp.getTime(),expires:now+PROBE_TTL,
        keys:new Set(),pending:new Map(),dispose:()=>{}};
    const accept=(msg:WAMessage)=>{
        if(probe.keys.size>=PAGE || Date.now()>=probe.expires) return;
        const id=msg.key?.id;
        if(!id || probe.keys.has(id)) return;
        probe.keys.add(id);
        const row=project(msg,c.sessionId,probe.expires,probe.remoteJid);
        if(!row) return;
        const size=Buffer.byteLength(JSON.stringify(row));
        if(size+probe.bytes>256*1024) return;
        probe.bytes+=size;
        probe.rows.set(row.keyId,row);
    };
    // Às vezes o evento antecede o retorno do ID. Nunca gravar esses dados no MySQL.
    const onHistory = (event: unknown) => {
        const data=event as {syncType?:number,peerDataRequestSessionId?:string,messages?:WAMessage[]};
        if(data.syncType!==proto.HistorySync.HistorySyncType.ON_DEMAND ||
            !data.peerDataRequestSessionId || Date.now()>=probe.expires) return;
        const eventId=data.peerDataRequestSessionId;
        if(probe.requestId && probe.requestId!==eventId) return;
        if(!probe.requestId && !probe.pending.has(eventId) && probe.pending.size>=2) return;
        const early=probe.pending.get(eventId)||[];
        for(const msg of data.messages||[]) {
            const id=msg.key?.id;
            const seconds=Number(msg.messageTimestamp);
            if(!id || id===probe.anchorKey || !Number.isFinite(seconds) || seconds<=0 ||
                seconds*1000>probe.anchorAt || !(probe.aliases.includes(msg.key.remoteJid||"") ||
                    probe.aliases.includes(msg.key.remoteJidAlt||""))) continue;
            if(probe.requestId) accept(msg);
            else if(early.length<PAGE && Buffer.byteLength(JSON.stringify(msg))<=65536) early.push(msg);
        }
        if(!probe.requestId) probe.pending.set(eventId,early);
    };
    const timer=setTimeout(()=>probe.dispose(),PROBE_TTL);
    timer.unref?.();
    const unwatch=watchHistory(c.sessionId,()=>probe.dispose());
    probe.dispose=()=>{
        unwatch(); clearTimeout(timer); sock.ev.off("messaging-history.set",onHistory);
        probe.rows.clear(); probe.pending.clear(); probe.keys.clear(); probe.expires=0;
        if(probes.get(pkey)===probe) probes.delete(pkey);
    };
    sock.ev.on("messaging-history.set",onHistory);
    probes.set(pkey,probe);
    try {
        // Aceite do pedido não é prova de retorno. O store existente recebe a
        // resposta assíncrona, se houver. Nunca excluir dados com base no aceite.
        const requestId=await sock.fetchMessageHistory(PAGE,{remoteJid:anchor.remoteJid,id:anchor.keyId,fromMe:anchor.fromMe,...(anchor.remoteJid.endsWith("@g.us") && anchor.senderJid ? {participant:anchor.senderJid}:{})},anchor.timestamp.getTime());
        if(typeof requestId!=="string" || !requestId) throw new Error("Sem identificador do pedido");
        probe.requestId=requestId;
        for(const msg of probe.pending.get(requestId) || []) accept(msg);
        probe.pending.clear();
        return NextResponse.json({status:true,data:{state:"requested",recoveryVerified:false}}, {status:202});
    } catch {
        probe.dispose(); probes.delete(pkey);
        return fail(502,"Não foi possível solicitar o histórico remoto");
    }
}
