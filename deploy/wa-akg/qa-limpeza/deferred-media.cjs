const assert = require('node:assert/strict');
const fs = require('node:fs/promises');
const { createHash } = require('node:crypto');
const os = require('node:os');
const path = require('node:path');
const { pathToFileURL } = require('node:url');

(async () => {
    const root = await fs.mkdtemp(path.join(os.tmpdir(), 'emeca-deferred-'));
    const original = process.cwd();
    try {
        process.chdir(root);
        const storage = await import(pathToFileURL(path.resolve(original, process.argv[2])));
        const sid = 'emeca-fixture';
        const data = Buffer.from('attachment fixture');
        const transient = {key:{id:'temporary'},message:{imageMessage:{
            directPath:'/v/temporary', mediaKey:Buffer.alloc(32,5),
            fileSha256:createHash('sha256').update(data).digest()
        }}};
        const temporary=storage.rememberMedia(transient,sid,Date.now()+900000).split('/').pop();
        assert.deepEqual(await fs.readdir(root),[]);
        assert.deepEqual(await storage.readDeferredMedia(sid,temporary,async()=>[data]),data);
        assert.deepEqual(await fs.readdir(root),[]);
        storage.endMediaSession(sid);
        assert.equal(await storage.readDeferredMedia(sid,temporary),null);
        const msg = { key: { id: 'key-123' }, message: { documentMessage: {
            mimetype: 'application/pdf', directPath: '/v/t62/test.enc?fixture=1',
            mediaKey: Buffer.alloc(32), fileLength: 4,
        } } };
        // The synchronization path receives no downloader and creates only metadata.
        const url = await storage.storeDeferredMedia(msg, sid);
        assert.match(url, /^\/api\/media\/emeca-fixture-[a-f0-9]{64}\.pdf$/);
        await assert.rejects(fs.stat(path.join(root, 'data/media')), { code: 'ENOENT' });
        assert.equal(await storage.storeDeferredMedia({ ...msg, message: { conversation: 'fixture' } }, sid), null);
        assert.equal(await storage.storeDeferredMedia({ ...msg, message: { documentMessage: {
            ...msg.message.documentMessage, directPath: '//fixture.invalid/private',
        } } }, sid), null);
        const filename = path.basename(url);
        let downloads = 0;
        const download = async function* () { downloads++; yield Buffer.from('%PDF'); };
        assert.equal(await storage.readDeferredMedia('foreign', filename, download), null);
        assert.equal(downloads, 0);
        const [first, second] = await Promise.all([
            storage.readDeferredMedia(sid, filename, download),
            storage.readDeferredMedia(sid, filename, download),
        ]);
        assert.equal(first.toString(), '%PDF');
        assert.deepEqual(first, second);
        assert.equal(downloads, 1);
        assert.deepEqual(storage.clearMediaCache('foreign'), { files: 0, bytes: 0 });
        assert.deepEqual(storage.clearMediaCache(sid), { files: 1, bytes: 4 });
        assert.equal((await storage.readDeferredMedia(sid, filename, download)).toString(), '%PDF');
        assert.equal(downloads, 2);
        const initialNow = Date.now;
        try {
            Date.now = () => initialNow() + 15 * 60_000 + 1;
            assert.equal((await storage.readDeferredMedia(sid, filename, download)).toString(), '%PDF');
            assert.equal(downloads, 3);
        } finally { Date.now = initialNow; }
        storage.clearMediaCache(sid);
        let attempts = 0, renewals = 0;
        const expired = async function* (descriptor) {
            attempts++;
            if (descriptor.directPath.endsWith('fixture=1')) {
                throw Object.assign(new Error('expired'), { output: { statusCode: 403 } });
            }
            assert.equal(descriptor.directPath, '/v/t62/fresh.enc?fixture=2');
            yield Buffer.from('%PDF');
        };
        const renew = async () => {
            renewals++;
            return '/v/t62/fresh.enc?fixture=2';
        };
        assert.equal((await storage.readDeferredMedia(sid, filename, expired, renew)).toString(), '%PDF');
        assert.equal(attempts, 2);
        assert.equal(renewals, 1);
        storage.clearMediaCache(sid);
        assert.equal((await storage.readDeferredMedia(sid, filename, expired, renew)).toString(), '%PDF');
        assert.equal(attempts, 3);
        assert.equal(renewals, 1);
        assert.deepEqual(storage.mediaRenewalStats(sid), { successes: 1, failures: 0 });
        assert.deepEqual(storage.mediaRenewalStats('foreign'), { successes: 0, failures: 0 });
        const originalBytes = Buffer.from('%PDF-restored');
        const protectedMessage = { key: { id: 'verified-copy' }, message: { documentMessage: {
            ...msg.message.documentMessage,
            fileSha256: createHash('sha256').update(originalBytes).digest(),
        } } };
        const restoredName = path.basename(await storage.storeDeferredMedia(protectedMessage, sid));
        await assert.rejects(storage.restoreDeferredMedia('foreign', restoredName, originalBytes), /sessão/);
        await assert.rejects(storage.restoreDeferredMedia(sid, filename, originalBytes), /hash/);
        await assert.rejects(storage.restoreDeferredMedia(sid, restoredName, Buffer.from('wrong')), /hash/);
        await storage.restoreDeferredMedia(sid, restoredName, originalBytes);
        storage.clearMediaCache(sid);
        const offline = async () => { throw new Error('CDN offline'); };
        assert.deepEqual(await storage.readDeferredMedia(sid, restoredName, offline), originalBytes);
        storage.clearMediaCache(sid);
        await fs.writeFile(path.join(root, 'data/media', restoredName), 'tampered');
        await assert.rejects(storage.readDeferredMedia(sid, restoredName, offline), /CDN offline/);
        console.log('Mídia sob demanda: metadados, limites de sessão, concorrência, cache e expiração aprovados.');
    } finally {
        process.chdir(original);
        await fs.rm(root, { recursive: true, force: true });
    }
})().catch(error => { console.error(error); process.exitCode = 1; });
