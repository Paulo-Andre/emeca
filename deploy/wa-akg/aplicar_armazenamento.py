#!/usr/bin/env python3
"""Aplica mídia sob demanda e indicadores a uma cópia de build do WA-AKG."""
import argparse
from hashlib import sha256
from pathlib import Path

from aplicar_correcoes import substitute


STORE = Path('src/modules/whatsapp/store/index.ts')
MEDIA = Path('src/app/api/media/[filename]/route.ts')
OVERLAYS = (
    Path('src/lib/emeca-storage.ts'),
    Path('src/lib/emeca-media-renewal.ts'),
    Path('src/app/api/sessions/[sessionId]/storage/route.ts'),
)


def changes(source, overrides, edits=None):
    edits = {} if edits is None else edits
    store = source / STORE
    value = edits.get(store) or store.read_text()
    value = substitute(value, 'import { onMessageReceived,',
        'import { storeDeferredMedia } from "@/lib/emeca-storage";\nimport { onMessageReceived,', 'importar armazenamento')
    if "fileUrl = await storeDeferredMedia(msg, sessionId);" not in value:
        value = substitute(value,
            'fileUrl = await downloadAndSaveMedia(msg, sessionId);',
            'fileUrl = triggerWebhook ? await downloadAndSaveMedia(msg, sessionId)\n'
            '            : await storeDeferredMedia(msg, sessionId);', 'armazenar mídia durante sincronização')
    value = substitute(value, 'select: { id: true, status: true }\n    });\n\n    if (existingMessage) {',
        'select: { id: true, status: true, mediaUrl: true }\n    });\n\n    if (existingMessage) {\n'
        '        // Atualizar o descritor se o telefone reenviar o histórico.\n'
        '        if (!triggerWebhook && (!existingMessage.mediaUrl || /-[a-f0-9]{64}\\.[a-z0-9]{2,5}$/.test(existingMessage.mediaUrl))) {\n'
        '            const mediaUrl = await storeDeferredMedia(msg, sessionId);\n'
        '            if (mediaUrl && existingMessage.mediaUrl !== mediaUrl) {\n'
        '                await prisma.message.updateMany({\n'
        '                    where: { id: existingMessage.id, mediaUrl: existingMessage.mediaUrl }, data: { mediaUrl },\n'
        '                });\n'
        '            }\n'
        '        }', 'recuperar descritor em histórico repetido')
    edits[store] = value

    route = source / MEDIA
    value = edits.get(route) or route.read_text()
    value = substitute(value, 'import { readFile } from "fs/promises";',
        'import { readFile } from "fs/promises";\n'
        'import { CACHE_SECONDS, deferredFilename, readDeferredMedia } from "@/lib/emeca-storage";', 'importar leitor de mídia')
    if 'fileBuffer = await readDeferredMedia(sessionId!, filename' not in value:
        value = substitute(value, '''        if (!existsSync(filePath)) {
            return NextResponse.json({ status: false, message: "File not found", error: "File not found" }, { status: 404 });
        }

        const fileBuffer = await readFile(filePath);''', '''        const deferred = Boolean(sessionId && deferredFilename(sessionId, filename));
        let fileBuffer: Buffer | null;
        if (deferred) {
            try {
                fileBuffer = await readDeferredMedia(sessionId!, filename);
            } catch {
                return NextResponse.json({ status: false,
                    error: "Mídia indisponível. Solicite novamente o histórico ao aparelho." }, { status: 502 });
            }
        } else {
            fileBuffer = existsSync(filePath) ? await readFile(filePath) : null;
        }
        if (!fileBuffer) {
            return NextResponse.json({ status: false, error: "Mídia não encontrada" }, { status: 404 });
        }''', 'carregar mídia mediante abertura')
    value = value.replace("'Cache-Control': `private, max-age=${CACHE_SECONDS}`,",
                          "'Cache-Control': 'private, max-age=3600',")
    value = substitute(value, "'Cache-Control': 'private, max-age=3600',",
        "'Cache-Control': 'private, no-store',", 'não gravar mídia no cache do navegador')
    value = substitute(value, 'return new NextResponse(fileBuffer, {',
        'return new NextResponse(new Uint8Array(fileBuffer), {', 'enviar bytes da mídia')
    base_import = 'import { CACHE_SECONDS, deferredFilename, readDeferredMedia } from "@/lib/emeca-storage";'
    value = substitute(value, base_import, base_import + '\n'
        'import { renewMediaPath } from "@/lib/emeca-media-renewal";', 'importar renovação da mídia')
    value = substitute(value, 'fileBuffer = await readDeferredMedia(sessionId!, filename);',
        'fileBuffer = await readDeferredMedia(sessionId!, filename, undefined,\n'
        '                    descriptor => renewMediaPath(sessionId!, filename, descriptor));', 'renovar mídia expirada')
    edits[route] = value

    for relative in OVERLAYS:
        target = source / relative
        updated = (overrides / relative).read_text()
        if target.exists() and target.read_text() != updated:
            anterior = sha256(target.read_bytes()).hexdigest()
            homologados = {
                OVERLAYS[0]: {
                    "70a28e255b433e5981a568965373a50a622e71c4b71c7d0c0776adafd323855b",
                    "d2cfad0c133909e8d76425509d649962c79d2f6b354620857581cb823179abd8",
                    "0943f10d8120a00603e019fadb8c6d9b0d77153f36d86c824fd479849a98d5b7",
                    "82b58a77e43fb5329ad25560332be3877c9d4ed9859eeec28ba26b538ea5d952",
                },
                OVERLAYS[2]: {"0564e1b307f5e9712d483e83535c2ac307307a630f863eecd1f7df8b8497417d"},
            }
            if anterior not in homologados.get(relative, set()):
                raise RuntimeError(f'Arquivo personalizado: {relative}')
        edits[target] = updated
    from aplicar_sincronizacao import changes as history_changes
    return history_changes(source, overrides, edits)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('source', type=Path)
    args = parser.parse_args()
    for target, content in changes(args.source, Path(__file__).parent / 'overrides').items():
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content)
