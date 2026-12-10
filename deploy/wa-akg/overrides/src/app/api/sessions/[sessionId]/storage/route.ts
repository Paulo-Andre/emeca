import { NextRequest, NextResponse } from 'next/server';
import { getAuthenticatedUser, isSessionOwner } from '@/lib/api-auth';
import { prisma } from '@/lib/prisma';
import { CACHE_SECONDS, RETENTION_HOURS, clearMediaCache, mediaCacheStats, mediaDiskStats } from '@/lib/emeca-storage';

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

export async function GET(request: NextRequest, context: Context) {
    const session = await authorize(request, context);
    if (session instanceof NextResponse) return session;
    const cutoff = new Date(Date.now() - RETENTION_HOURS * 3_600_000);
    const [messages, olderMessages, disk] = await Promise.all([
        prisma.message.count({ where: { sessionId: session.id } }),
        prisma.message.count({ where: { sessionId: session.id, timestamp: { lt: cutoff } } }),
        mediaDiskStats(session.sessionId),
    ]);
    return NextResponse.json({ status: true, data: {
        messages, olderMessages, ...disk, cache: mediaCacheStats(session.sessionId),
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
