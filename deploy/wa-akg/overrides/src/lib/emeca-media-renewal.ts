import { createHash } from 'node:crypto';
import { normalizeMessageContent, type WAMessage } from '@whiskeysockets/baileys';
import { prisma } from '@/lib/prisma';
import { waManager } from '@/modules/whatsapp/manager';
import { type Descriptor } from '@/lib/emeca-storage';

export async function renewMediaPath(sessionId: string, filename: string, descriptor: Readonly<Descriptor>) {
    const instance = waManager.getInstance(sessionId);
    const socket = instance?.socket;
    if (instance?.status !== 'CONNECTED' || !socket) return null;

    // The session and exact media URL tie the old descriptor to its database row.
    const stored = await prisma.message.findFirst({
        where: { session: { sessionId }, mediaUrl: '/api/media/' + filename },
        select: { keyId: true, remoteJid: true, senderJid: true, fromMe: true },
    });
    if (!stored) return null;
    const hash = createHash('sha256').update(stored.keyId).digest('hex');
    if (!filename.startsWith(sessionId + '-' + hash + '.')) return null;

    const oldKey = descriptor.key;
    const key = oldKey?.id === stored.keyId && oldKey.remoteJid ? oldKey : {
        id: stored.keyId, remoteJid: stored.remoteJid, fromMe: stored.fromMe,
        participant: stored.remoteJid.endsWith('@g.us') ? stored.senderJid : undefined,
    };
    const mediaType = `${descriptor.kind}Message` as const;
    const message: WAMessage = {
        key,
        message: { [mediaType]: { mediaKey: Buffer.from(descriptor.mediaKey, 'base64'),
            directPath: descriptor.directPath } },
    };
    let timer: ReturnType<typeof setTimeout> | undefined;
    try {
        const deadline = new Promise<null>(resolve => { timer = setTimeout(() => resolve(null), 12_000); });
        const updated = await Promise.race([socket.updateMediaMessage(message), deadline]);
        return normalizeMessageContent(updated?.message)?.[mediaType]?.directPath ?? null;
    } catch {
        return null;
    } finally {
        if (timer) clearTimeout(timer);
    }
}
