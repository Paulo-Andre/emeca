import { createHash, randomUUID } from 'node:crypto';
import { mkdir, readFile, readdir, rename, stat, unlink, writeFile } from 'node:fs/promises';
import path from 'node:path';
import { downloadContentFromMessage, normalizeMessageContent, type WAMessage } from '@whiskeysockets/baileys';

export const CACHE_SECONDS = 900;
export const RETENTION_HOURS = 24;
const MEDIA_LIMIT = 25 * 1024 ** 2;
const CACHE_LIMIT = 64 * 1024 ** 2;
const kinds = ['image', 'video', 'audio', 'document', 'sticker'] as const;
type Kind = typeof kinds[number];
type Descriptor = { kind: Kind; directPath: string; mediaKey: string; sha256?: string };
const validSession = (id: string) => /^[A-Za-z0-9_-]{1,120}$/.test(id);
const validPath = (value: string) => /^\/v\/[\w./?%=&+~-]{1,2048}$/.test(value);
const missing = (error: unknown) => (error as NodeJS.ErrnoException)?.code === 'ENOENT';
const directory = (session: string) => path.resolve('data', 'emeca-media', session);
const digest = (value: string | Buffer) => createHash('sha256').update(value).digest('hex');
const extensions: Record<string, string> = {
    'application/pdf': 'pdf', 'image/jpeg': 'jpg', 'image/png': 'png', 'image/gif': 'gif',
    'image/webp': 'webp', 'video/mp4': 'mp4', 'audio/mpeg': 'mp3', 'audio/wav': 'wav',
    'audio/ogg': 'ogg', 'audio/mp4': 'm4a',
};

export function deferredFilename(session: string, filename: string) {
    return validSession(session) && filename.startsWith(session + '-') &&
        /^[a-f0-9]{64}\.[a-z0-9]{2,5}$/.test(filename.slice(session.length + 1));
}

export async function storeDeferredMedia(message: WAMessage, session: string) {
    if (!validSession(session) || !message.key.id) return null;
    const content = normalizeMessageContent(message.message);
    const kind = kinds.find(item => content?.[`${item}Message`]);
    if (!kind || !content) return null;
    const media = content[`${kind}Message`];
    if (!media?.directPath || !validPath(media.directPath) || media.mediaKey?.length !== 32 ||
        Number(media.fileLength || 0) > MEDIA_LIMIT) return null;
    const mime = 'mimetype' in media ? media.mimetype?.split(';')[0].toLowerCase() : undefined;
    const fallback = { image: 'jpg', video: 'mp4', audio: 'ogg', document: 'bin', sticker: 'webp' };
    const filename = session + '-' + digest(message.key.id) + '.' + ((mime && extensions[mime]) || fallback[kind]);
    const folder = directory(session);
    const target = path.join(folder, filename + '.json');
    const temporary = target + '.' + randomUUID() + '.tmp';
    const descriptor: Descriptor = {
        kind, directPath: media.directPath, mediaKey: Buffer.from(media.mediaKey).toString('base64'),
        sha256: media.fileSha256?.length === 32 ? Buffer.from(media.fileSha256).toString('hex') : undefined,
    };
    await mkdir(folder, { recursive: true, mode: 0o700 });
    try {
        await writeFile(temporary, JSON.stringify(descriptor), { mode: 0o600, flag: 'wx' });
        await rename(temporary, target);
    } finally {
        await unlink(temporary).catch(error => { if (!missing(error)) throw error; });
    }
    return '/api/media/' + filename;
}

function download(descriptor: Descriptor) {
    return downloadContentFromMessage({
        directPath: descriptor.directPath, mediaKey: Buffer.from(descriptor.mediaKey, 'base64'),
    }, descriptor.kind, { options: { signal: AbortSignal.timeout(20_000) } });
}

type Entry = { session: string; data: Buffer; until: number; timer: ReturnType<typeof setTimeout> };
type Memory = { cache: Map<string, Entry>; pending: Map<string, Promise<Buffer | null>>; bytes: number };
// The Next.js media and storage endpoints can be compiled into different bundles.
const processStorage = globalThis as typeof globalThis & { emecaMediaMemory?: Memory };
const memory = processStorage.emecaMediaMemory ??= { cache: new Map(), pending: new Map(), bytes: 0 };
const { cache, pending } = memory;

function evict(filename: string) {
    const entry = cache.get(filename);
    if (!entry) return;
    clearTimeout(entry.timer);
    memory.bytes -= entry.data.length;
    cache.delete(filename);
}

function pruneCache() {
    const now = Date.now();
    for (const [filename, entry] of cache) if (entry.until <= now) evict(filename);
}

export function mediaCacheStats(session: string) {
    pruneCache();
    let files = 0, bytes = 0;
    for (const entry of cache.values()) if (entry.session === session) {
        files++;
        bytes += entry.data.length;
    }
    return { files, bytes };
}

export function clearMediaCache(session: string) {
    const result = mediaCacheStats(session);
    for (const [filename, entry] of cache) if (entry.session === session) evict(filename);
    return result;
}

async function fetchDeferredMedia(session: string, filename: string, open: typeof download) {
    let raw;
    try {
        raw = await readFile(path.join(directory(session), filename + '.json'), 'utf8');
    } catch (error) {
        if (missing(error)) return null;
        throw error;
    }
    const descriptor: Descriptor = JSON.parse(raw);
    if (!kinds.includes(descriptor.kind) || !validPath(descriptor.directPath) ||
        Buffer.from(descriptor.mediaKey, 'base64').length !== 32) throw new Error('Mídia inválida');
    const chunks: Buffer[] = [];
    let size = 0;
    for await (const chunk of await open(descriptor)) {
        size += chunk.length;
        if (size > MEDIA_LIMIT) throw new Error('Mídia excede o limite');
        chunks.push(chunk);
    }
    const data = Buffer.concat(chunks, size);
    if (!size || (descriptor.sha256 && digest(data) !== descriptor.sha256)) {
        throw new Error('Integridade da mídia não confirmada');
    }
    while (memory.bytes + size > CACHE_LIMIT || cache.size >= 128) {
        const oldest = cache.keys().next();
        if (oldest.done) break;
        evict(oldest.value);
    }
    const duration = CACHE_SECONDS * 1000;
    const timer = setTimeout(() => evict(filename), duration);
    timer.unref();
    cache.set(filename, { session, data, until: Date.now() + duration, timer });
    memory.bytes += size;
    return data;
}

export async function readDeferredMedia(session: string, filename: string, open: typeof download = download) {
    if (!deferredFilename(session, filename)) return null;
    pruneCache();
    const entry = cache.get(filename);
    if (entry) return entry.data;
    const inProgress = pending.get(filename);
    if (inProgress) return inProgress;
    if (pending.size >= 2) throw new Error('Muitos downloads simultâneos');
    const task = fetchDeferredMedia(session, filename, open);
    pending.set(filename, task);
    try { return await task; } finally { pending.delete(filename); }
}

async function diskUsage(folder: string, include: (filename: string) => boolean) {
    const entries = await readdir(folder, { withFileTypes: true }).catch(error => {
        if (missing(error)) return [];
        throw error;
    });
    let files = 0, bytes = 0;
    for (const entry of entries) if (entry.isFile() && include(entry.name)) {
        const info = await stat(path.join(folder, entry.name)).catch(error => {
            if (missing(error)) return undefined;
            throw error;
        });
        if (info?.isFile()) { files++; bytes += info.size; }
    }
    return { files, bytes };
}

export async function mediaDiskStats(session: string) {
    if (!validSession(session)) throw new Error('Sessão inválida');
    const [media, descriptors] = await Promise.all([
        diskUsage(path.resolve('data', 'media'), filename => filename.startsWith(session + '-') &&
            /^[a-zA-Z0-9]+\.[a-zA-Z0-9]+$/.test(filename.slice(session.length + 1))),
        diskUsage(directory(session), filename => filename.endsWith('.json')),
    ]);
    return { media, descriptors };
}
