#!/usr/bin/env bash
set -euo pipefail

if [[ $# != 3 || ! -f "$3" || ! -r "$3" ]]; then
    printf 'Uso: %s ID_DA_SESSAO NOME_DO_ANEXO ARQUIVO_ORIGINAL\n' "$0" >&2
    exit 2
fi

docker exec -i --workdir /app wa-akg-app node --experimental-strip-types --input-type=module -e '
import { restoreDeferredMedia } from "./src/lib/emeca-storage.ts";
const [session, filename] = process.argv.slice(1);
const chunks = [];
let size = 0;
try {
    for await (const chunk of process.stdin) {
        size += chunk.length;
        if (size > 25 * 1024 * 1024) throw new Error("Limite de 25 MiB excedido");
        chunks.push(chunk);
    }
    await restoreDeferredMedia(session, filename, Buffer.concat(chunks, size));
    console.log("Cópia verificada pelo SHA-256 da mensagem e restaurada.");
} catch {
    console.error("Restauração recusada. Confira a sessão, o descritor e o arquivo original.");
    process.exitCode = 1;
}
' -- "$1" "$2" < "$3"
