#!/usr/bin/env python3
"""Diagnóstico e backup da sessão desvinculada. Exclusão delegada ao worker."""
import argparse
import gzip
import json
import os
from pathlib import Path
import re
import shlex
import shutil
import subprocess
from datetime import datetime, timezone

PAT = re.compile(r"[A-Za-z0-9_-]{3,120}\Z")

def run(args, timeout=60):
    p = subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    if p.returncode:
        raise RuntimeError("Comando falhou (%d); saída suprimida por privacidade." % p.returncode)
    return p.stdout.strip()

def db(sql, timeout=90):
    shell = ('MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysql -N -B -s '
             '-uroot "$MYSQL_DATABASE" -e ' + shlex.quote(sql))
    return run(["docker", "exec", "wa-akg-db", "sh", "-c", shell], timeout)

def count(sql):
    value = db(sql).strip()
    if not value.isdecimal():
        raise RuntimeError("Contagem MySQL inválida.")
    return int(value)

def literal(value):
    if not isinstance(value, str) or not PAT.fullmatch(value):
        raise RuntimeError("Identificador inválido; interrompido.")
    return "'" + value + "'"

def django(code, timeout=60):
    output = run(["docker", "exec", "emeca-web-1", "python",
                  "manage.py", "shell", "-c", code], timeout)
    for line in output.splitlines():
        if line.startswith("WA_RECUPERACAO:"):
            return json.loads(line.split(":", 1)[1])
    raise RuntimeError("Resposta do Django sem marcador.")

STATUS = """
import json
from django.db import connection
from usuarioSec.sessao_whatsapp import sessao_atual_id,limpeza_historico_pendente
from usuarioSec.models import EnvioBoletimWhatsApp
print('WA_RECUPERACAO:'+json.dumps({
  'sid':sessao_atual_id(),
  'pendente':limpeza_historico_pendente(),
  'lotes':EnvioBoletimWhatsApp.objects.filter(
    status__in=['PENDENTE','PROCESSANDO']).count(),
  'banco':connection.vendor,
}))
"""

def assert_no_writes():
    """Falha fechada antes de consultas caras, inclusive durante rollback."""
    active = db(
        "SELECT COUNT(*) FROM information_schema.innodb_trx "
        "WHERE trx_rows_modified > 0 OR trx_state = 'ROLLING BACK' "
        "OR UPPER(COALESCE(trx_query,'')) REGEXP '^[[:space:]]*(DELETE|UPDATE|INSERT|REPLACE|ALTER|TRUNCATE|DROP)[[:space:]]'",
        timeout=10,
    )
    if active != "0":
        raise RuntimeError("Existe transação de escrita ou reversão no MySQL. Implantação bloqueada.")


def preflight(include_count=True):
    assert_no_writes()
    state = django(STATUS)
    sid = state.get("sid")
    literal(sid)
    if not state.get("pendente"):
        raise RuntimeError("Não existe limpeza pendente: nada será alterado.")
    if state.get("lotes") != 0:
        raise RuntimeError("Há boletins na fila: não prosseguir.")
    if state.get("banco") != "sqlite":
        raise RuntimeError("Este recuperador somente aceita EMECA SQLite.")
    records = db("SELECT id,status FROM Session WHERE sessionId=" + literal(sid))
    parts = records.splitlines()
    if len(parts) > 1:
        raise RuntimeError("Identidade duplicada na tabela Session.")
    dbid = None
    if parts:
        row = parts[0].split("\t")
        if len(row) != 2 or not PAT.fullmatch(row[0]) or row[1] != "LOGGED_OUT":
            raise RuntimeError("A sessão remota não está LOGGED_OUT: bloqueado.")
        dbid = row[0]
    if count("SELECT COUNT(*) FROM AuthState WHERE sessionId="+literal(sid)) != 0:
        raise RuntimeError("Ainda há autenticação WA-AKG: exclusão bloqueada.")
    messages = (count("SELECT /*+ MAX_EXECUTION_TIME(60000) */ COUNT(*) FROM Message WHERE sessionId="+literal(dbid)) if dbid else 0) if include_count else None
    return sid, dbid, messages

def backup_all():
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    root = Path("/srv/backups/emeca") / ("wa-p2028-" + stamp)
    root.mkdir(parents=True, mode=0o700, exist_ok=False)
    os.chmod(root, 0o700)
    temporary = "/tmp/wa-emeca-backup-" + stamp + ".sqlite3"
    make = ("import sqlite3,json;"
            "from django.db import connection;"
            "src=sqlite3.connect(str(connection.settings_dict['NAME']));"
            "dst=sqlite3.connect("+repr(temporary)+");"
            "src.backup(dst);dst.close();src.close();"
            "print('WA_RECUPERACAO:'+json.dumps({'ok':True}))")
    django(make, timeout=180)
    try:
        run(["docker", "cp", "emeca-web-1:" + temporary, str(root / "emeca.sqlite3")], 180)
    finally:
        subprocess.run(["docker", "exec", "emeca-web-1", "rm", "-f", temporary],
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=15)
    if (root / "emeca.sqlite3").stat().st_size < 4096:
        raise RuntimeError("Backup SQLite incompleto. Nada apagado.")
    os.chmod(root / "emeca.sqlite3", 0o600)
    dump = root / "wa-akg.sql.gz"
    command = ('MYSQL_PWD="$MYSQL_ROOT_PASSWORD" mysqldump -uroot '
               '--single-transaction --quick --no-tablespaces '
               '--set-gtid-purged=OFF "$MYSQL_DATABASE"')
    print("Backups: SQLite concluído; gerando dump integral MySQL...", flush=True)
    p = subprocess.Popen(["docker", "exec", "wa-akg-db", "sh", "-c", command],
                         stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        with dump.open("wb") as f:
            os.chmod(dump, 0o600)
            with gzip.GzipFile(fileobj=f, mode="wb", compresslevel=2) as gz:
                shutil.copyfileobj(p.stdout, gz, length=1024*1024)
        p.stdout.close()
        code = p.wait(timeout=180)
    except BaseException:
        p.kill()
        p.wait()
        raise
    if code != 0 or dump.stat().st_size < 4096:
        raise RuntimeError("Dump MySQL falhou. Nada apagado.")
    print("BACKUPS CONCLUÍDOS:", root, flush=True)
    return root

def main():
    p = argparse.ArgumentParser()
    p.add_argument("--preflight", action="store_true")
    p.add_argument("--aplicar", action="store_true")
    p.add_argument("--confirmar", default="")
    args = p.parse_args()
    print("=== Recuperação P2028: exclusivamente sessão desvinculada ===")
    try:
        sid, dbid, total = preflight()
        print("Limpeza pendente: SIM; remoto:", "LOGGED_OUT" if dbid else "AUSENTE")
        print("Mensagens da sessão:",total)
        if not args.aplicar:
            print("SOMENTE LEITURA. Use a fila do EMECA.")
            return
        raise RuntimeError("Recuperador desativado. Use a fila de limpeza do EMECA.")
    except (RuntimeError, OSError, subprocess.TimeoutExpired) as exc:
        print("INTERROMPIDO:",str(exc))
        print("Em interrupções após o primeiro lote, a pendência permanece.")
        raise SystemExit(1)

if __name__ == "__main__":
    main()
