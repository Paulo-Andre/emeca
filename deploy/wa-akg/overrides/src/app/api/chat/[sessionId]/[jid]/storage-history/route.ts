import { NextRequest, NextResponse } from "next/server";
import { prisma } from "@/lib/prisma";
import { waManager } from "@/modules/whatsapp/manager";
import { getAuthenticatedUser, canAccessSession } from "@/lib/api-auth";

const PAGE = 50;
const JID = /^[0-9:-]{5,85}@(lid|s\.whatsapp\.net|c\.us|g\.us)$/;
const ID = /^[a-zA-Z0-9_-]{1,120}$/;
const recent = new Map<string, number>();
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
    return NextResponse.json({status:true,data:rows.reverse(),meta:{protocol:1,hasMore}}, {headers:{"Cache-Control":"private, no-store"}});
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
    if(c.session.status!=="CONNECTED" || instance?.status!=="CONNECTED" || !sock || typeof sock.fetchMessageHistory!=="function") return fail(409,"Histórico remoto indisponível");
    const now=Date.now();
    for(const [key,expires] of recent) if(expires<=now) recent.delete(key);
    const key=c.session.id+":"+anchor.remoteJid;
    if(recent.has(key) || recent.size>=2000) return fail(429,"Solicitação recente");
    recent.set(key,now+60_000);
    try {
        // Aceite do pedido não é prova de retorno. O store existente recebe a
        // resposta assíncrona, se houver. Nunca excluir dados com base no aceite.
        await sock.fetchMessageHistory(PAGE,{remoteJid:anchor.remoteJid,id:anchor.keyId,fromMe:anchor.fromMe,...(anchor.remoteJid.endsWith("@g.us") && anchor.senderJid ? {participant:anchor.senderJid}:{})},anchor.timestamp.getTime());
        return NextResponse.json({status:true,data:{state:"requested",recoveryVerified:false}}, {status:202});
    } catch { return fail(502,"Não foi possível solicitar o histórico remoto"); }
}
