import { createHash, randomUUID } from 'node:crypto';
import { mkdir, open, readFile, readdir, rename, stat, unlink, writeFile } from 'node:fs/promises';
import { constants } from 'node:fs';
import path from 'node:path';
import { downloadContentFromMessage, normalizeMessageContent, type WAMessage } from '@whiskeysockets/baileys';

export const CACHE_SECONDS = 900;
export const RETENTION_HOURS = 24;
const MEDIA_LIMIT = 25 * 1024 ** 2;
const CACHE_LIMIT = 64 * 1024 ** 2;
const kinds = ['image', 'video', 'audio', 'document', 'sticker'] as const;
type Kind = typeof kinds[number];
export type Descriptor = {
    kind: Kind; directPath: string; mediaKey: string; sha256?: string; key?: WAMessage['key'];
};
type Renew = (descriptor: Readonly<Descriptor>) => Promise<string | null>;
const validSession = (id: string) => /^[A-Za-z0-9_-]{1,120}$/.test(id);
const validPath = (value: string) => /^\/v\/[\w./?%=&+~-]{1,2048}$/.test(value);
const missing = (error: unknown) => (error as NodeJS.ErrnoException)?.code === 'ENOENT';
const mediaDirectory = () => path.resolve('data', 'media');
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

function prepareMedia(message: WAMessage, session: string) {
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
    const descriptor: Descriptor = {
        kind, directPath: media.directPath, mediaKey: Buffer.from(media.mediaKey).toString('base64'),
        key: message.key,
        sha256: media.fileSha256?.length === 32 ? Buffer.from(media.fileSha256).toString('hex') : undefined,
    };
    return {filename, descriptor};
}

// As páginas remotas não criam descritores nem cópias no sistema de arquivos.
type Temporary = {session:string; descriptor:Descriptor; expires:number; timer:NodeJS.Timeout};
const volatile = globalThis as typeof globalThis & {
    emecaTemporaryMedia?: Map<string,Temporary>;
    emecaHistoryCleanup?: Map<string,Set<()=>void>>;
};
const temporary = volatile.emecaTemporaryMedia ??= new Map<string,Temporary>();
const cleanups = volatile.emecaHistoryCleanup ??= new Map<string,Set<()=>void>>();

export function watchHistory(session:string, dispose:()=>void) {
    const set = cleanups.get(session) ?? new Set<()=>void>();
    set.add(dispose);
    cleanups.set(session,set);
    return () => {
        set.delete(dispose);
        if(!set.size) cleanups.delete(session);
    };
}

export function rememberMedia(message:WAMessage, session:string, expires:number) {
    const item=prepareMedia(message,session);
    if(!item || !item.descriptor.sha256 || expires<=Date.now()) return null;
    const {filename,descriptor}=item;
    const existing=temporary.get(filename);
    if(!existing) {
        if(temporary.size>=500) return null;
        const timer=setTimeout(()=>{temporary.delete(filename);evict(filename)},expires-Date.now());
        timer.unref();
        temporary.set(filename,{session,descriptor,expires,timer});
    }
    return '/api/media/'+filename;
}

export async function storeDeferredMedia(message: WAMessage, session: string) {
    const item=prepareMedia(message,session);
    if(!item) return null;
    const {filename,descriptor}=item;
    await saveDescriptor(session, filename, descriptor);
    return '/api/media/' + filename;
}

async function saveDescriptor(session: string, filename: string, descriptor: Descriptor) {
    const folder = directory(session);
    const target = path.join(folder, filename + '.json');
    await savePrivateFile(folder, target, JSON.stringify(descriptor));
}

async function savePrivateFile(folder: string, target: string, data: string | Buffer) {
    const temporary = target + '.' + randomUUID() + '.tmp';
    await mkdir(folder, { recursive: true, mode: 0o700 });
    try {
        await writeFile(temporary, data, { mode: 0o600, flag: 'wx' });
        await rename(temporary, target);
    } finally {
        await unlink(temporary).catch(error => { if (!missing(error)) throw error; });
    }
}

function download(descriptor: Descriptor) {
    return downloadContentFromMessage({
        directPath: descriptor.directPath, mediaKey: Buffer.from(descriptor.mediaKey, 'base64'),
    }, descriptor.kind, { options: { signal: AbortSignal.timeout(20_000) } });
}

type Entry = { session: string; data: Buffer; until: number; timer: ReturnType<typeof setTimeout> };
type Memory = {
    cache: Map<string, Entry>; pending: Map<string, Promise<Buffer | null>>;
    renewals: Map<string, number>; renewalStats: Map<string, { successes: number; failures: number }>;
    bytes: number;
};
// The Next.js media and storage endpoints can be compiled into different bundles.
const processStorage = globalThis as typeof globalThis & { emecaMediaMemory?: Memory };
const memory = processStorage.emecaMediaMemory ??= { cache: new Map(), pending: new Map(), renewals: new Map(), renewalStats: new Map(), bytes: 0 };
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

export function mediaBusy(session:string) {
    return Array.from(pending.keys()).some(filename=>deferredFilename(session,filename));
}

export function clearMediaCache(session: string) {
    const result = mediaCacheStats(session);
    for (const [filename, entry] of cache) if (entry.session === session) evict(filename);
    return result;
}

export function endMediaSession(session:string) {
    clearMediaCache(session);
    for(const dispose of cleanups.get(session) ?? []) dispose();
    for(const [name,item] of temporary) if(item.session===session) {
        clearTimeout(item.timer);
        temporary.delete(name);
    }
    for(const key of memory.renewals.keys()) if(deferredFilename(session,key)) memory.renewals.delete(key);
    memory.renewalStats.delete(session);
}

async function readBytes(descriptor: Descriptor, open: typeof download) {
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
    return data;
}

function expiredLink(error: unknown) {
    const value = error as { output?: { statusCode?: number }; response?: { status?: number }; statusCode?: number };
    return [403, 404, 410].includes(value?.output?.statusCode ?? value?.response?.status ?? value?.statusCode ?? 0);
}

export function mediaRenewalStats(session: string) {
    return memory.renewalStats.get(session) ?? { successes: 0, failures: 0 };
}

function recordRenewal(session: string, success: boolean) {
    if (!memory.renewalStats.has(session) && memory.renewalStats.size >= 128) {
        const oldest = memory.renewalStats.keys().next();
        if (!oldest.done) memory.renewalStats.delete(oldest.value);
    }
    const stats = mediaRenewalStats(session);
    stats[success ? 'successes' : 'failures']++;
    memory.renewalStats.set(session, stats);
}

function claimRenewal(filename: string) {
    const now = Date.now();
    for (const [name, expires] of memory.renewals) if (expires <= now) memory.renewals.delete(name);
    if (memory.renewals.has(filename) || memory.renewals.size >= 128) return false;
    memory.renewals.set(filename, now + 60_000);
    return true;
}

async function readVerifiedCopy(filename: string, sha256?: string) {
    if (!sha256 || !/^[a-f0-9]{64}$/.test(sha256)) return null;
    const file = await open(path.join(mediaDirectory(), filename),
        constants.O_RDONLY | constants.O_NOFOLLOW | constants.O_NONBLOCK).catch(error => {
        if (missing(error) || (error as NodeJS.ErrnoException)?.code === 'ELOOP') return null;
        throw error;
    });
    if (!file) return null;
    try {
        const info = await file.stat();
        if (!info.isFile() || !info.size || info.size > MEDIA_LIMIT) return null;
        const data = Buffer.allocUnsafe(info.size);
        const { bytesRead } = await file.read(data, 0, data.length, 0);
        return bytesRead === info.size && digest(data) === sha256 ? data : null;
    } finally {
        await file.close();
    }
}

export async function restoreDeferredMedia(session: string, filename: string, data: Buffer) {
    if (!deferredFilename(session, filename)) throw new Error('Mídia fora da sessão');
    const descriptor: Descriptor = JSON.parse(
        await readFile(path.join(directory(session), filename + '.json'), 'utf8'),
    );
    if (!data.length || data.length > MEDIA_LIMIT || digest(data) !== descriptor.sha256) {
        throw new Error('Cópia sem o hash esperado da mensagem original');
    }
    await savePrivateFile(mediaDirectory(), path.join(mediaDirectory(), filename), data);
    evict(filename);
}

async function fetchDeferredMedia(session: string, filename: string, open: typeof download, renew?: Renew) {
    const temp=temporary.get(filename);
    if(temp && (temp.session!==session || temp.expires<=Date.now())) return null;
    let raw;
    try {
        raw = temp ? JSON.stringify(temp.descriptor) : await readFile(path.join(directory(session), filename + '.json'), 'utf8');
    } catch (error) {
        if (missing(error)) return null;
        throw error;
    }
    const descriptor: Descriptor = JSON.parse(raw);
    if (!kinds.includes(descriptor.kind) || !validPath(descriptor.directPath) ||
        Buffer.from(descriptor.mediaKey, 'base64').length !== 32) throw new Error('Mídia inválida');
    let data = await readVerifiedCopy(filename, descriptor.sha256);
    try {
        data ??= await readBytes(descriptor, open);
    } catch (error) {
        if (!renew || !expiredLink(error) || !claimRenewal(filename)) throw error;
        try {
            const directPath = await renew(descriptor);
            if (!directPath || directPath === descriptor.directPath || !validPath(directPath)) throw error;
            const refreshed = { ...descriptor, directPath };
            data = await readBytes(refreshed, open);
            if(temp) temp.descriptor=refreshed;
            else await saveDescriptor(session, filename, refreshed);
            recordRenewal(session, true);
        } catch (renewalError) {
            recordRenewal(session, false);
            throw renewalError;
        }
    }
    const size = data.length;
    while (memory.bytes + size > CACHE_LIMIT || cache.size >= 128) {
        const oldest = cache.keys().next();
        if (oldest.done) break;
        evict(oldest.value);
    }
    const duration = temp ? temp.expires-Date.now() : CACHE_SECONDS * 1000;
    if(duration<=0 || (temp && temporary.get(filename)!==temp)) return null;
    const timer = setTimeout(() => evict(filename), duration);
    timer.unref();
    cache.set(filename, { session, data, until: Date.now() + duration, timer });
    memory.bytes += size;
    return data;
}

export async function readDeferredMedia(
    session: string, filename: string, open: typeof download = download, renew?: Renew,
) {
    if (!deferredFilename(session, filename)) return null;
    pruneCache();
    const entry = cache.get(filename);
    if (entry) return entry.data;
    const inProgress = pending.get(filename);
    if (inProgress) return inProgress;
    if (pending.size >= 2) throw new Error('Muitos downloads simultâneos');
    const task = fetchDeferredMedia(session, filename, open, renew);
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
        diskUsage(mediaDirectory(), filename => filename.startsWith(session + '-') &&
            /^[a-zA-Z0-9]+\.[a-zA-Z0-9]+$/.test(filename.slice(session.length + 1))),
        diskUsage(directory(session), filename => filename.endsWith('.json')),
    ]);
    return { media, descriptors };
}
