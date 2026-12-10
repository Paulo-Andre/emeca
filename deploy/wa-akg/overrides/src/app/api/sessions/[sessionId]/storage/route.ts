import { NextRequest, NextResponse } from 'next/server';
import { getAuthenticatedUser, isSessionOwner } from '@/lib/api-auth';
import { prisma } from '@/lib/prisma';
import { CACHE_SECONDS, RETENTION_HOURS, clearMediaCache, mediaCacheStats, mediaDiskStats, mediaRenewalStats } from '@/lib/emeca-storage';

type Context = { params: Promise<{ sessionId: string }> };

async function authorize(request: NextRequest, context: Context) {
    const { sessionId } = await context.params;
    if (!/^[A-Za-z0-9_-]{1,120}$/.test(sessionId)) return new NextResponse(null, { status: 400 });
    const user = await getAuthenticatedUser(request);
    if (!user) return new NextResponse(null, { status: 401 });
    if (!await isSessionOwner(user.id, user.role, sessionId)) return new NextResponse(null, { status: 403 });
    const session = await prisma.session.findUnique({ where: { sessionId }, select: { id: true } });
    if (!session) return new NextResponse(null, { status: 404 });
    return { sessionId, id: session.id };
}

async function inventory(request: NextRequest, dbSessionId: string, cutoff: string) {
    const corte = new Date(cutoff);
    const before = request.nextUrl.searchParams.get('before') || '';
    const beforeId = request.nextUrl.searchParams.get('beforeId') || '';
    const previous = before ? new Date(before) : null;
    if (!Number.isFinite(corte.getTime()) || corte.getTime() > Date.now() - RETENTION_HOURS * 3_600_000 ||
        Boolean(before) !== Boolean(beforeId) || (previous && (
            !Number.isFinite(previous.getTime()) || previous >= corte || !/^[a-zA-Z0-9_-]{1,120}$/.test(beforeId)
        ))) {
        return new NextResponse(null, { status: 400 });
    }
    const batchSize = 200;
    const rows = await prisma.message.findMany({
        where: {
            sessionId: dbSessionId, timestamp: { lt: corte },
            ...(previous ? { OR: [{ timestamp: { lt: previous } }, { timestamp: previous, id: { lt: beforeId } }] } : {}),
        },
        select: { id: true, timestamp: true },
        orderBy: [{ timestamp: 'desc' }, { id: 'desc' }],
        take: batchSize + 1,
    });
    const next = rows.length > batchSize ? rows[batchSize - 1] : undefined;
    return NextResponse.json({ status: true, data: {
        count: Math.min(batchSize, rows.length), before: next?.timestamp.toISOString() ?? null,
        beforeId: next?.id ?? null,
    } }, { headers: { 'Cache-Control': 'private, no-store' } });
}

async function databaseBytes() {
    try {
        const rows = await prisma.$queryRaw<Array<{ bytes: bigint }>>`
            SELECT COALESCE(SUM(data_length + index_length), 0) AS bytes
            FROM information_schema.tables WHERE table_schema = DATABASE()
        `;
        return Number(rows[0]?.bytes ?? 0);
    } catch {
        return null;
    }
}

export async function GET(request: NextRequest, context: Context) {
    const session = await authorize(request, context);
    if (session instanceof NextResponse) return session;
    const requestedCutoff = request.nextUrl.searchParams.get('inventory');
    if (requestedCutoff !== null) return inventory(request, session.id, requestedCutoff);
    const cutoff = new Date(Date.now() - RETENTION_HOURS * 3_600_000);
    const [messages, olderMessages, disk, bytes] = await Promise.all([
        prisma.message.count({ where: { sessionId: session.id } }),
        prisma.message.count({ where: { sessionId: session.id, timestamp: { lt: cutoff } } }),
        mediaDiskStats(session.sessionId),
        databaseBytes(),
    ]);
    return NextResponse.json({ status: true, data: {
        messages, olderMessages, databaseBytes: bytes, ...disk, cache: mediaCacheStats(session.sessionId),
        recovery: mediaRenewalStats(session.sessionId),
        retentionHours: RETENTION_HOURS, cacheSeconds: CACHE_SECONDS, automaticDeletion: false,
    } }, { headers: { 'Cache-Control': 'private, no-store' } });
}

export async function POST(request: NextRequest, context: Context) {
    const session = await authorize(request, context);
    if (session instanceof NextResponse) return session;
    const body = await request.json().catch(() => null);
    if (body?.action !== 'clear-media-cache') return new NextResponse(null, { status: 400 });
    return NextResponse.json({ status: true, data: clearMediaCache(session.sessionId) });
}
