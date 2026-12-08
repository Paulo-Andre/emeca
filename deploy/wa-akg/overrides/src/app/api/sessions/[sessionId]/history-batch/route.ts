import { NextRequest, NextResponse } from "next/server";
import { Prisma } from "@prisma/client";
import { unlink } from "node:fs/promises";
import path from "node:path";
import { prisma } from "@/lib/prisma";
import { waManager } from "@/modules/whatsapp/manager";
import { canAccessSession, getAuthenticatedUser } from "@/lib/api-auth";

const BATCH = 500;
type Tx = Prisma.TransactionClient;
class Conflict extends Error {}
class AwaitLogout extends Error {}

async function cleanFiles(tx: Tx, sessionId: string, id: string, rows: {mediaUrl: string | null}[]) {
    const prefix = "/api/media/" + sessionId + "-";
    const urls = [...new Set(rows.map(row => row.mediaUrl).filter((url): url is string =>
        !!url && url.startsWith(prefix) && /^[a-zA-Z0-9._-]+$/.test(url.slice(11))
    ))];
    if (!urls.length) return;
    const mediaUrl = { in: urls };
    const select = { mediaUrl: true };
    const shared = new Set((await Promise.all([
        tx.message.findMany({ where: { sessionId: { not: id }, mediaUrl }, select, distinct: ["mediaUrl"] }),
        tx.autoReply.findMany({ where: { mediaUrl }, select }),
        tx.story.findMany({ where: { mediaUrl }, select }),
        tx.scheduledMessage.findMany({ where: { mediaUrl }, select }),
        tx.broadcastLog.findMany({ where: { mediaUrl }, select }),
        tx.broadcastTemplate.findMany({ where: { mediaUrl }, select }),
    ])).flat().map(row => row.mediaUrl));
    const photos = await tx.contact.findMany({where: {sessionId: {not: id}, profilePic: mediaUrl}, select: {profilePic: true}});
    for (const row of photos) shared.add(row.profilePic);
    for (const url of urls) {
        if (shared.has(url)) continue;
        try {
            await unlink(path.join(process.cwd(), "data", "media", url.slice(11)));
        } catch (error) {
            if ((error as NodeJS.ErrnoException).code !== "ENOENT") throw error;
        }
    }
}

type RouteContext = { params: Promise<{sessionId: string}> };
const fail = (status: number, message: string) => NextResponse.json({status: false, message}, {status});

async function authorize(request: NextRequest, sessionId: string) {
    const user = await getAuthenticatedUser(request);
    if (!user) return fail(401, "Não autenticado");
    if (!/^[a-zA-Z0-9_-]{3,120}$/.test(sessionId)) return fail(400, "Sessão inválida");
    if (!["OWNER", "SUPERADMIN"].includes(user.role) || !await canAccessSession(user.id, user.role, sessionId))
        return fail(403, "Sem permissão");
    return null;
}

export async function GET(request: NextRequest, { params }: RouteContext) {
    const { sessionId } = await params;
    const denied = await authorize(request, sessionId);
    if (denied) return denied;
    const session = await prisma.session.findUnique({where: {sessionId}, select: {sessionId: true, status: true}});
    if (!session || session.sessionId !== sessionId) return fail(404, "Sessão ausente");
    return NextResponse.json({status: true, data: {protocol: 1, sessionId, batchSize: BATCH, state: session.status}});
}

export async function POST(request: NextRequest, { params }: RouteContext) {
    const { sessionId } = await params;
    const denied = await authorize(request, sessionId);
    if (denied) return denied;
    const body = await request.json().catch(() => null);
    if (body?.protocol !== 1 || !Number.isSafeInteger(body.offset) || body.offset < 0)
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
            const previous = config.emecaHistoryBatch;
            let total: number;
            let removed: number;
            if (previous === undefined) {
                total = await tx.message.count({where}) + await tx.contact.count({where});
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
                const rows = await tx.message.findMany({where, orderBy: {id: "asc"}, take: BATCH, select: {id: true, mediaUrl: true}});
                if (rows.length) {
                    await cleanFiles(tx, sessionId, id, rows);
                    removed += (await tx.message.deleteMany({where: {...where, id: {in: rows.map(r => r.id)}}})).count;
                } else {
                    const contacts = await tx.contact.findMany({where, orderBy: {id: "asc"}, take: BATCH, select: {id: true}});
                    const ids = contacts.map(r => r.id);
                    if (ids.length && await tx.message.count({where: {contactId: {in: ids}, sessionId: {not: id}}}))
                        throw new Conflict();
                    removed += (await tx.contact.deleteMany({where: {...where, id: {in: ids}}})).count;
                }
                if (removed > total) throw new Conflict();
                await tx.session.update({where: {id}, data: {config: {...config, emecaHistoryBatch: {total, removed}}}});
            }
            if (removed === total && (await tx.message.count({where}) || await tx.contact.count({where})))
                throw new Conflict();
            return {protocol: 1, sessionId, total, removed, done: total === removed};
        }, {timeout: 30000});
        return NextResponse.json({status: true, data: result});
    } catch (error) {
        if (error instanceof AwaitLogout) return fail(425, "Aguardando logout e revogação das credenciais.");
        return fail(error instanceof Conflict ? 409 : 503, "Lote não confirmado. Verifique sessão, autenticação e armazenamento.");
    }
}
