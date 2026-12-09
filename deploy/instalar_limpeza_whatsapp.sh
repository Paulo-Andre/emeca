#!/usr/bin/env bash
# Executar no Mini PC a partir da revisão do EMECA que contém este instalador.
set -Eeuo pipefail
umask 077
cd /srv/projetos/emeca
mkdir -p -m 700 /srv/backups/emeca
exec 9>/srv/backups/emeca/.implantacao-limpeza.lock
flock -n 9 || { echo "Outra implantação está em andamento."; exit 1; }
ROOT=$PWD
WA=/srv/projetos/wa-akg
base='src/app/api/sessions/[sessionId]'
wa_project=$(docker inspect -f '{{ index .Config.Labels "com.docker.compose.project" }}' wa-akg-app)
wa=(docker compose -p "$wa_project" --env-file "$ROOT/deploy/wa-akg/.env" -f "$ROOT/deploy/wa-akg/compose.secure.yaml")
[[ $(docker inspect -f '{{.Id}}' wa-akg-app) == $("${wa[@]}" ps -a -q app) ]]
[[ $(docker inspect -f '{{.State.Running}}' wa-akg-app) == false ]] || {
  echo "WA-AKG antigo ainda está em execução. Pare somente wa-akg-app antes da implantação."; exit 1;
}
docker network inspect emeca_private >/dev/null
docker inspect -f '{{ index .NetworkSettings.Networks "emeca_private" }}' emeca-web-1 | grep -vq '<no value>'
git diff --quiet && git diff --cached --quiet || { echo "Alterações locais no EMECA. Implantação interrompida."; exit 1; }
release=$(git rev-parse --verify "${EMECA_REVISAO:-HEAD}^{commit}")
git merge-base --is-ancestor HEAD "$release" || { echo "A revisão não permite avanço seguro do checkout."; exit 1; }
stage=$(mktemp -d)
trap 'rm -rf -- "$stage"' EXIT

mkdir "$stage/release"
git archive "$release" deploy/wa-akg/overrides deploy/recuperar_limpeza_wa_em_lotes.py | tar -C "$stage/release" -xf -
export EMECA_BACKUP_MODULE="$stage/release/deploy"

export EMECA_IDENTIDADE="$stage/sessao"

# Conferência de identidade, autorização pendente, logout e ausência de credenciais e envios.
python3 - <<'PY'
import os, sys
sys.path.insert(0, os.environ["EMECA_BACKUP_MODULE"])
from recuperar_limpeza_wa_em_lotes import preflight
sid, dbid, total = preflight(include_count=False)
if not dbid:
    raise SystemExit("Sessão remota ausente: revisar antes da implantação.")
from pathlib import Path
Path(os.environ["EMECA_IDENTIDADE"]).write_text(sid + "\n" + dbid)
print("Pré-verificação concluída. Sessão desvinculada confirmada; contagem adiada para o worker.")
PY
check_queue() {
  docker exec wa-akg-db sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -uroot -N -B "$MYSQL_DATABASE" -e "SELECT (SELECT COUNT(*) FROM ScheduledMessage WHERE status IN (0x50454E44494E47,0x50524F43455353494E47)) + (SELECT COUNT(*) FROM BroadcastLog WHERE status=0x72756E6E696E67)"' | grep -qx 0
}
check_queue || { echo "Campanhas ou agendamentos ativos. Implantação interrompida."; exit 1; }

# Somente a versão anterior conhecida e a versão desejada podem ser substituídas.
for route in purge-history history-batch; do
  dest="$WA/$base/$route/route.ts"
  src="$stage/release/deploy/wa-akg/overrides/$base/$route/route.ts"
  if [[ -e "$dest" ]] && ! cmp -s "$src" "$dest"; then
    [[ "$route" == purge-history && $(sha256sum < "$dest" | cut -d' ' -f1) == b0e6d928725600c0a8f6c62a6b6aa31566c8136d0209efa624e89ec5035d909d ]] ||
      { echo "Rota personalizada: $route. Fonte preservado."; exit 1; }
  fi
done
backup=$(python3 - <<'PY'
import os, sys
from contextlib import redirect_stdout
sys.path.insert(0, os.environ["EMECA_BACKUP_MODULE"])
from recuperar_limpeza_wa_em_lotes import backup_all
with redirect_stdout(sys.stderr):
    path = backup_all()
print(path)
PY
)
docker exec emeca-web-1 tar -czf - -C /data media > "$backup/emeca-media.tar.gz"
# docker cp também funciona com o contêiner antigo parado.
docker cp wa-akg-app:/app/data - | gzip -1 > "$backup/wa-data.tar.gz"
docker cp wa-akg-app:/app/uploads - | gzip -1 > "$backup/wa-uploads.tar.gz"
for file in "$backup"/*.tar.gz; do tar -tzf "$file" >/dev/null; done
python3 - "$backup" <<'PY'
import gzip, pathlib, sqlite3, sys
p = pathlib.Path(sys.argv[1])
with sqlite3.connect(f"file:{p}/emeca.sqlite3?mode=ro", uri=True) as db:
    if db.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise SystemExit("Backup SQLite inválido.")
with gzip.open(p / "wa-akg.sql.gz", "rb") as f:
    tail = b""
    while chunk := f.read(1024 * 1024):
        tail = (tail + chunk)[-1024:]
    if b"-- Dump completed on " not in tail:
        raise SystemExit("Dump MySQL incompleto.")
PY
echo "Backups verificados em $backup"
git merge --ff-only "$release"
stamp=$(date -u +%Y%m%d%H%M%S)
for pair in 'wa-akg-app wa' 'emeca-web-1 web' 'emeca-whatsapp-worker-1 worker'; do
  read -r container label <<< "$pair"
  docker tag "$(docker inspect -f '{{.Image}}' "$container")" "emeca-backup-$label:$stamp"
done
# Construir com a árvore WA-AKG do servidor, sem incluir arquivos de dados ou backups.
mkdir "$stage/source"
tar -C "$WA" --exclude=.git --exclude='.emeca-backups' --exclude='.env*' --exclude=./data --exclude=./uploads --exclude=node_modules --exclude=.next -cf - . | tar -C "$stage/source" -xf -
for route in purge-history history-batch; do
  install -Dm644 "$ROOT/deploy/wa-akg/overrides/$base/$route/route.ts" "$stage/source/$base/$route/route.ts"
done
docker cp wa-akg-app:/app/package-lock.json "$stage/active-lock.json"
cmp -s "$stage/source/package-lock.json" "$stage/active-lock.json" || { echo "O lockfile WA-AKG diverge do contêiner ativo. Backup preservado."; exit 1; }
docker build -t "emeca-wa-build:$stamp" "$stage/source"
# Preservar correções de transporte/mídia aplicadas diretamente no Baileys ativo.
mkdir "$stage/runtime"
docker cp wa-akg-app:/app/node_modules/@whiskeysockets/baileys "$stage/runtime/baileys"
cat > "$stage/runtime/Dockerfile" <<DOCKER
FROM emeca-wa-build:$stamp
COPY --chown=node:node baileys /app/node_modules/@whiskeysockets/baileys
DOCKER
candidate="emeca-wa-limpeza:$stamp"
docker build -t "$candidate" "$stage/runtime"
printf 'services:\n  app:\n    image: %s\n' "$candidate" > "$stage/candidate.yml"
printf 'services:\n  app:\n    image: emeca-backup-wa:%s\n' "$stamp" > "$backup/wa-rollback.yml"
printf 'services:\n  web:\n    image: emeca-backup-web:%s\n  whatsapp-worker:\n    image: emeca-backup-worker:%s\n' "$stamp" "$stamp" > "$backup/emeca-rollback.yml"
# A imagem de rollback WA também precisa conter os hotfixes ativos.
sed "1cFROM emeca-backup-wa:$stamp" "$stage/runtime/Dockerfile" > "$stage/runtime/rollback.Dockerfile"
docker build -f "$stage/runtime/rollback.Dockerfile" -t "emeca-rollback-wa:$stamp" "$stage/runtime"
sed -i "s/emeca-backup-wa:/emeca-rollback-wa:/" "$backup/wa-rollback.yml"
docker compose build web whatsapp-worker
docker compose run --rm --no-deps -T -e SKIP_DJANGO_INIT=1 web python manage.py check
docker compose run --rm --no-deps -T -e SKIP_DJANGO_INIT=1 -e DJANGO_DB_ENGINE=sqlite -e DJANGO_DB_PATH=/tmp/qa.sqlite3 \
  -e DJANGO_DATA_DIR=/tmp/qa-data -e DJANGO_DEBUG=1 -e DJANGO_SECURE_SSL_REDIRECT=0 \
  -e DJANGO_RATE_LIMIT_ENABLED=0 -e WA_AKG_BASE_URL= -e WA_AKG_API_KEY= web python manage.py test usuarioSec.test_limpeza_sessao_whatsapp --noinput
# Ensaiar as migrações sobre uma cópia do snapshot, antes de trocar serviços.
cp -- "$backup/emeca.sqlite3" "$backup/ensaio.sqlite3"
docker compose run --rm --no-deps -T -e SKIP_DJANGO_INIT=1 \
  -e "DJANGO_DB_PATH=/backups/$(basename "$backup")/ensaio.sqlite3" web python manage.py migrate --noinput
python3 - "$backup/ensaio.sqlite3" <<'PY'
import sqlite3, sys
with sqlite3.connect(sys.argv[1]) as con:
    if con.execute("PRAGMA integrity_check").fetchone() != ("ok",):
        raise SystemExit("Falha no ensaio de migração.")
    if not con.execute("SELECT 1 FROM django_migrations WHERE app=? AND name=?",
                       ("usuarioSec", "0020_limpeza_whatsapp_lotes")).fetchone():
        raise SystemExit("Migração da limpeza não aplicada ao ensaio.")
PY
rm -- "$backup/ensaio.sqlite3"
# Resolver somente a imagem do serviço app antes de qualquer troca.
wa_default_image=$("${wa[@]}" config --format json | python3 -c '
import json, re, sys
c = json.load(sys.stdin)
image = c["services"]["app"].get("image") or c["name"] + "-app"
if not isinstance(image, str) or not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._/:-]*", image):
    raise SystemExit("Referência de imagem app inválida.")
print(image)
')
check_queue
# Revalidar identidade imediatamente antes da troca.
python3 - <<'PY'
import os, sys
from pathlib import Path
sys.path.insert(0, os.environ["EMECA_BACKUP_MODULE"])
from recuperar_limpeza_wa_em_lotes import preflight
sid, dbid, _ = preflight(include_count=False)
if [sid, dbid] != Path(os.environ["EMECA_IDENTIDADE"]).read_text().splitlines():
    raise SystemExit("Identidade da sessão mudou após o backup.")
PY
sid=$(head -n 1 "$EMECA_IDENTIDADE")
rollback() {
  trap - ERR
  echo "Falha antes da liberação. Restaurando EMECA anterior e mantendo WA-AKG desligado; backups em $backup." >&2
  # Nunca religar a API antiga de exclusão automática após uma falha.
  docker stop -t 10 wa-akg-app >/dev/null 2>&1 || true
  docker compose -f docker-compose.yml -f "$backup/emeca-rollback.yml" up -d --no-build --no-deps web whatsapp-worker
  exit 1
}
trap rollback ERR
docker compose stop whatsapp-worker
"${wa[@]}" -f "$stage/candidate.yml" up -d --no-deps --no-build app
docker compose up -d --no-deps --no-build web
ready=0
for _ in {1..45}; do
  if docker compose exec -T web python manage.py migrate --check >/dev/null 2>&1 &&
     docker compose exec -T -e "EMECA_SESSAO_ALVO=$sid" web python manage.py shell -c '
from usuarioSec.sessao_whatsapp import sessao_atual_id
from usuarioSec.whatsapp_gateway import _request
import os
sid=os.environ["EMECA_SESSAO_ALVO"]
if sid != sessao_atual_id(): raise SystemExit(1)
r=_request("GET", f"sessions/{sid}/history-batch")
if r.get("status") is not True or r.get("data") != {"protocol":1,"sessionId":sid,"batchSize":500,"state":"LOGGED_OUT"}:
    raise SystemExit(1)
' >/dev/null 2>&1; then ready=1; break; fi
  sleep 2
done
test "$ready" = 1
# Registrar as duas rotas na árvore persistente para reconstruções futuras.
for route in purge-history history-batch; do
  dest="$WA/$base/$route/route.ts"
  if [[ -f "$dest" ]]; then cp "$dest" "$backup/$route-antes.ts"; fi
  install -Dm644 "$stage/source/$base/$route/route.ts" "$dest"
done
docker compose up -d --no-deps --no-build whatsapp-worker
# Fixar a imagem no nome que o Compose já usa em reinícios posteriores.
docker tag "$candidate" "$wa_default_image"
trap - ERR
# Implantação e exclusão são autorizações distintas. Por padrão preservar
# todo o histórico e deixar a confirmação administrativa na interface.
if [[ "${EMECA_INICIAR_LIMPEZA:-0}" != "1" ]]; then
  echo "Implantação concluída. Nenhuma limpeza iniciada pelo instalador."
  echo "Backups: $backup"
  echo "Confirme a exclusão somente em WhatsApp → Gerenciamento."
  exit 0
fi
docker compose exec -T -e "EMECA_SESSAO_ALVO=$sid" web python manage.py shell -c '
from usuarioSec.limpeza_historico_whatsapp import enfileirar
from usuarioSec.sessao_whatsapp import sessao_atual_id
import os
job=enfileirar(os.environ["EMECA_SESSAO_ALVO"])
print("Limpeza registrada. Acompanhe em WhatsApp → Gerenciamento.")
'
# O worker continua processando se a conexão SSH cair.
docker compose exec -T -e "EMECA_SESSAO_ALVO=$sid" web python manage.py shell -c '
import time
from usuarioSec.models import LimpezaWhatsApp
from usuarioSec.sessao_whatsapp import sessao_atual_id
import os
sid = os.environ["EMECA_SESSAO_ALVO"]
while LimpezaWhatsApp.objects.filter(pk=sid).exists():
    job = LimpezaWhatsApp.objects.get(pk=sid)
    print(f"WA-AKG {job.removidos}/{job.total} | EMECA {job.locais} | {job.aviso}", flush=True)
    if job.concluida:
        print("Limpeza confirmada. Nova sessão disponível.")
        break
    if job.pausada:
        raise SystemExit("Limpeza pausada. Consulte WhatsApp → Gerenciamento.")
    time.sleep(15)
'
