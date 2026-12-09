#!/usr/bin/env bash
# Atualização da fase segura e remoção autorizada de mídias antigas.
set -Eeuo pipefail
umask 077
cd /srv/projetos/emeca
ROOT=$PWD
WA=/srv/projetos/wa-akg
rev=$(git rev-parse --verify "${EMECA_REVISAO:?Informe a revisão}^{commit}")
exec 9>/srv/backups/emeca/.implantacao-limpeza.lock
flock -n 9
git diff --quiet
git diff --cached --quiet
git merge-base --is-ancestor HEAD "$rev"
test "$(docker inspect -f '{{.State.Running}}' wa-akg-app)" = false
test "$(docker inspect -f '{{.State.Running}}' emeca-whatsapp-worker-1)" = false
test "$(df -Pk / | awk 'NR==2 {print $4}')" -ge 26214400 || { echo "Menos de 25 GiB livres."; exit 1; }
stamp=$(date -u +%Y%m%dT%H%M%S)
tmp=$(mktemp -d)
trap 'rm -rf -- "$tmp"' EXIT
backup="/srv/backups/emeca/storage-limpo-$stamp"
mkdir -m 700 "$backup"
export EMECA_BACKUP="$backup"
export EMECA_OLD_SESSION="${EMECA_OLD_SESSION:?Informe a sessão antiga}"
export EMECA_OLD_DBID="${EMECA_OLD_DBID:?Informe o ID interno antigo}"
python3 - <<'PY'
import os,sys,sqlite3
from pathlib import Path
sys.path.insert(0,"deploy")
from recuperar_limpeza_wa_em_lotes import preflight, db, django, run, literal
sid,dbid,_=preflight(include_count=False)
assert sid==os.environ["EMECA_OLD_SESSION"] and dbid==os.environ["EMECA_OLD_DBID"]
assert db("SELECT COUNT(*) FROM Message")=="0"
assert db("SELECT COUNT(*) FROM Session")=="1"
assert db("SELECT COUNT(*) FROM ScheduledMessage WHERE status IN ('PENDING','PROCESSING')")=="0"
assert db("SELECT COUNT(*) FROM BroadcastLog WHERE status='running'")=="0"
state=django("import json; from usuarioSec.models import LimpezaWhatsApp; print('WA_RECUPERACAO:'+json.dumps({'ativos':LimpezaWhatsApp.objects.filter(concluida=False).count()}))")
assert state["ativos"]==0
target="/tmp/emeca-storage-snapshot.sqlite3"
django("import json,sqlite3; from django.db import connection; a=sqlite3.connect(str(connection.settings_dict['NAME'])); b=sqlite3.connect("+repr(target)+"); a.backup(b); b.close(); a.close(); print('WA_RECUPERACAO:'+json.dumps({'ok':True}))")
p=Path(os.environ["EMECA_BACKUP"])/"emeca.sqlite3"
try:
    run(["docker","cp","emeca-web-1:"+target,str(p)],180)
finally:
    run(["docker","exec","emeca-web-1","rm","-f",target])
with sqlite3.connect(f"file:{p}?mode=ro",uri=True) as c:
    assert c.execute("PRAGMA integrity_check").fetchone()==("ok",)
print("Sessão antiga vazia, filas vazias e snapshot escolar íntegro.")
PY
docker exec wa-akg-db sh -ec 'MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -uroot --single-transaction --quick --skip-extended-insert --no-tablespaces --set-gtid-purged=OFF "$MYSQL_DATABASE"' | gzip -2 > "$backup/wa-akg.sql.gz"
gzip -t "$backup/wa-akg.sql.gz"
python3 - "$backup/wa-akg.sql.gz" <<'PY'
import gzip,sys
with gzip.open(sys.argv[1],"rb") as f:
    tail=b""
    while chunk:=f.read(1024*1024):
        tail=(tail+chunk)[-1024:]
assert b"-- Dump completed on " in tail
PY
webold="emeca-storage-old-web:$stamp"
workerold="emeca-storage-old-worker:$stamp"
waold="emeca-storage-old-wa:$stamp"
docker tag "$(docker inspect -f '{{.Image}}' emeca-web-1)" "$webold"
docker tag "$(docker inspect -f '{{.Image}}' emeca-whatsapp-worker-1)" "$workerold"
docker tag "$(docker inspect -f '{{.Image}}' wa-akg-app)" "$waold"
mkdir "$tmp/emeca" "$tmp/wa" "$tmp/runtime"
git archive "$rev" usuarioSec | tar -C "$tmp/emeca" -xf -
printf 'FROM %s\nCOPY usuarioSec /app/usuarioSec\n' "$webold" > "$tmp/emeca/Dockerfile"
docker build -t "emeca-storage-web:$stamp" "$tmp/emeca"
tar -C "$WA" --exclude=.git --exclude=.emeca-backups --exclude='.env*' --exclude=./data --exclude=./uploads --exclude=node_modules --exclude=.next -cf - . | tar -C "$tmp/wa" -xf -
docker cp wa-akg-app:/app/package-lock.json "$tmp/wa/package-lock.json"
docker cp wa-akg-app:/app/package.json "$tmp/active-package.json"
python3 - "$tmp" <<'PY'
import json,sys
from pathlib import Path
p=Path(sys.argv[1])
assert json.loads((p/"wa/package.json").read_text())==json.loads((p/"active-package.json").read_text())
PY
route='src/app/api/chat/[sessionId]/[jid]/storage-history/route.ts'
mkdir -p "$tmp/wa/$(dirname "$route")"
git show "$rev:deploy/wa-akg/overrides/$route" > "$tmp/wa/$route"
if [[ -e "$WA/$route" ]]; then cmp "$WA/$route" "$tmp/wa/$route"; fi
for endpoint in purge-history history-batch; do
    path="src/app/api/sessions/[sessionId]/$endpoint/route.ts"
    git show "$rev:deploy/wa-akg/overrides/$path" > "$tmp/check"
    cmp "$tmp/wa/$path" "$tmp/check"
done
docker build -t "emeca-storage-wa-build:$stamp" "$tmp/wa"
docker cp wa-akg-app:/app/node_modules/@whiskeysockets/baileys "$tmp/runtime/baileys"
printf 'FROM emeca-storage-wa-build:%s\nCOPY --chown=node:node baileys /app/node_modules/@whiskeysockets/baileys\n' "$stamp" > "$tmp/runtime/Dockerfile"
docker build -t "emeca-storage-wa:$stamp" "$tmp/runtime"
printf 'services:\n  web:\n    image: emeca-storage-web:%s\n  whatsapp-worker:\n    image: emeca-storage-web:%s\n' "$stamp" "$stamp" > "$tmp/emeca.yml"
ec=(docker compose -f docker-compose.yml -f "$tmp/emeca.yml")
"${ec[@]}" run --rm --no-deps -T -e SKIP_DJANGO_INIT=1 web python manage.py check
"${ec[@]}" run --rm --no-deps -T -e SKIP_DJANGO_INIT=1 -e DJANGO_DB_ENGINE=sqlite -e DJANGO_DB_PATH=/tmp/qa.sqlite3 -e DJANGO_DATA_DIR=/tmp/qa-data -e DJANGO_DEBUG=1 -e DJANGO_SECURE_SSL_REDIRECT=0 -e DJANGO_RATE_LIMIT_ENABLED=0 -e WA_AKG_BASE_URL= -e WA_AKG_API_KEY= web python manage.py test usuarioSec.test_whatsapp_storage usuarioSec.test_limpeza_sessao_whatsapp --noinput
# A mídia fica no volume WA-AKG, não no volume escolar. Só arquivos regulares
# com o prefixo da conta pessoal antiga e sem referência literal nos snapshots.
test "$(docker inspect -f '{{.State.Running}}' wa-akg-app)" = false
test "$(docker inspect -f '{{.State.Running}}' emeca-whatsapp-worker-1)" = false
python3 - <<'PY'
import os,sys
sys.path.insert(0,"deploy")
from recuperar_limpeza_wa_em_lotes import preflight,db
sid,dbid,_=preflight(include_count=False)
assert sid==os.environ["EMECA_OLD_SESSION"] and dbid==os.environ["EMECA_OLD_DBID"]
assert db("SELECT COUNT(*) FROM Message")=="0"
assert db("SELECT COUNT(*) FROM ScheduledMessage WHERE status IN ('PENDING','PROCESSING')")=="0"
assert db("SELECT COUNT(*) FROM BroadcastLog WHERE status='running'")=="0"
PY
if [[ "${EMECA_APAGAR_MIDIAS_ANTIGAS:-0}" == 1 ]]; then
    docker run --rm -i --network none -e EMECA_OLD_SESSION --volumes-from wa-akg-app --mount "type=bind,src=$backup,dst=/safe,readonly" --entrypoint python "$webold" - <<'PY'
import gzip,os,re,sqlite3,stat
from pathlib import Path
root=Path("/app/data/media")
assert root.is_dir() and not root.is_symlink()
prefix=os.environ["EMECA_OLD_SESSION"]+"-"
pattern=re.compile(re.escape(prefix.encode())+rb"[A-Za-z0-9._-]+")
files={p.name.encode():p for p in root.iterdir() if p.name.startswith(prefix) and re.fullmatch(r"[A-Za-z0-9._-]+",p.name) and stat.S_ISREG(p.lstat().st_mode)}
keep=set()
def observe(data):
    if isinstance(data,str): data=data.encode()
    if not isinstance(data,bytes): return
    for m in pattern.finditer(data):
        word=m.group()
        for i in range(len(prefix)+1,len(word)+1):
            if word[:i] in files: keep.add(word[:i])
with gzip.open("/safe/wa-akg.sql.gz","rb") as f:
    for line in f: observe(line)
with sqlite3.connect("file:/safe/emeca.sqlite3?mode=ro",uri=True) as c:
    for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'"):
        for row in c.execute('SELECT * FROM "'+name.replace('"','""')+'"'):
            for value in row: observe(value)
removed=0
size=0
for name,p in files.items():
    if name in keep: continue
    st=p.lstat()
    if not stat.S_ISREG(st.st_mode): raise RuntimeError("Arquivo mudou")
    size+=st.st_size
    p.unlink()
    removed+=1
print(f"Midias pessoais sem referencias literais excluidas: {removed}; bytes: {size}; preservadas por referencia: {len(keep)}")
PY
fi
project=$(docker inspect -f '{{index .Config.Labels "com.docker.compose.project"}}' wa-akg-app)
wa=(docker compose -p "$project" --env-file deploy/wa-akg/.env -f deploy/wa-akg/compose.secure.yaml)
waimage=$("${wa[@]}" config --format json | python3 -c 'import json,sys;c=json.load(sys.stdin);print(c["services"]["app"].get("image") or c["name"]+"-app")')
test "$waimage" = wa-akg-app
git merge --ff-only "$rev"
rollback() {
    trap - ERR
    docker stop -t 10 wa-akg-app emeca-whatsapp-worker-1 || true
    docker tag "$webold" emeca-web
    docker tag "$workerold" emeca-whatsapp-worker
    docker compose up -d --no-build --no-deps web || true
    echo "Falha na ativação. WhatsApp e worker mantidos parados; snapshots em $backup."
    exit 1
}
trap rollback ERR
docker tag "emeca-storage-web:$stamp" emeca-web
docker tag "emeca-storage-web:$stamp" emeca-whatsapp-worker
docker tag "emeca-storage-wa:$stamp" "$waimage"
docker compose up -d --no-build --no-deps web
"${wa[@]}" up -d --no-build --no-deps app
ready=0
for _ in {1..45}; do
    if docker compose exec -T web python manage.py migrate --check >/dev/null 2>&1 &&
       docker compose exec -T web python manage.py shell -c '
from usuarioSec.sessao_whatsapp import sessao_atual_id
from usuarioSec.whatsapp_gateway import _request
sid=sessao_atual_id()
r=_request("GET",f"sessions/{sid}/history-batch")
assert r.get("status") is True and r.get("data",{}).get("state")=="LOGGED_OUT"
' >/dev/null 2>&1; then ready=1; break; fi
    sleep 2
done
test "$ready" = 1
install -Dm644 "$tmp/wa/$route" "$WA/$route"
# Criar um identificador novo sem a rotina destrutiva de limpeza local.
docker compose exec -T -e EMECA_OLD_SESSION web python manage.py shell -c '
import os
from django.db import transaction
from usuarioSec.sessao_whatsapp import sessao_atual_id, limpeza_historico_pendente, criar_sessao_isolada
from usuarioSec.models import LimpezaWhatsApp, EnvioBoletimWhatsApp
with transaction.atomic():
    assert sessao_atual_id()==os.environ["EMECA_OLD_SESSION"]
    assert limpeza_historico_pendente()
    assert not LimpezaWhatsApp.objects.filter(concluida=False).exists()
    assert not EnvioBoletimWhatsApp.objects.filter(status__in=["PENDENTE","PROCESSANDO"]).exists()
    criar_sessao_isolada()
print("Nova sessao institucional isolada. Registros anteriores preservados.")
'
docker compose up -d --no-build --no-deps whatsapp-worker
trap - ERR
echo "Atualização instalada. Retenção automática desativada. Conecte o telefone institucional pelo painel."
docker compose ps
df -h /
