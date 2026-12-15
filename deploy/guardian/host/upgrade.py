"""Atualização pontual e reversível do supervisor instalado na PR 70."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import pwd
import tempfile
import sys

SOURCE = Path(__file__).resolve().parent
OLD = "167462380ae4f3ac0409f07a36c77d9838f75a079cf7e4b8625d59652d4021e3"
HASH = {
    "guardian.py": "795db744d8f58b29a5a74e3ef32897eb1d1b6825264543ad64886fc35f94d0dc",
    "delegate.py": "60eb832c8e263510d1cf31e65597f81b136424a47162ceb2134701b8515707db",
}


def digest(data):
    return hashlib.sha256(data).hexdigest()


def replace(path, data):
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as tmp:
        tmp.write(data)
        tmp.flush()
        os.fsync(tmp.fileno())
    os.replace(tmp.name, path)


def migrate(code, config, uid, rollback=False):
    if type(uid) is not int or uid <= 0:
        raise ValueError("usuário inválido")
    for path in (code, config):
        if (path.is_symlink() or path.stat().st_uid != os.geteuid()
                or path.stat().st_mode & 0o077):
            raise PermissionError("diretório não privado")
    app = code/"guardian.py"
    helper = code/"delegate.py"
    options = config/"options.json"
    original = code/"guardian.pre73"
    saved = config/"options.pre73"
    if any(p.is_symlink() for p in (app, helper, options, original, saved)):
        raise ValueError("link inesperado")
    before = app.read_bytes()
    raw = options.read_bytes()
    settings = json.loads(raw)
    if rollback:
        if digest(before) != HASH["guardian.py"] or digest(original.read_bytes()) != OLD:
            raise ValueError("revisão divergente")
        if settings != {**json.loads(saved.read_bytes()), "delegate_uid":uid}:
            raise ValueError("configuração mudou desde a instalação")
        replace(app, original.read_bytes())
        replace(options, saved.read_bytes())
        return
    files = {name:(SOURCE/name).read_bytes() for name in HASH}
    if any(digest(files[name]) != expected for name, expected in HASH.items()):
        raise ValueError("pacote divergente")
    if digest(before) == HASH["guardian.py"] and settings.get("delegate_uid") == uid:
        if digest(helper.read_bytes()) != HASH["delegate.py"]:
            raise ValueError("delegação divergente")
        return
    if digest(before) != OLD or "delegate_uid" in settings:
        raise ValueError("revisão ou configuração local inesperada")
    if helper.exists() and digest(helper.read_bytes()) != HASH["delegate.py"]:
        raise ValueError("arquivo já existente")
    for file, data in ((original, before), (saved, raw)):
        if file.exists():
            if file.read_bytes() != data:
                raise ValueError("cópia anterior divergente")
        else:
            replace(file, data)
    replace(helper, files["delegate.py"])
    try:
        replace(options, json.dumps({**settings, "delegate_uid":uid}).encode())
        replace(app, files["guardian.py"])
    except Exception:
        replace(options, raw)
        raise


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--delegate", required=True)
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if os.geteuid() or not sys.flags.isolated:
        parser.error("Executar com sudo e python3 -IB")
    uid = pwd.getpwnam(args.delegate).pw_uid
    if str(uid) != os.environ.get("SUDO_UID") or uid < 1000:
        parser.error("O delegado deve ser o próprio operador local")
    os.umask(0o077)
    with Path("/run/emeca-guardian/lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        migrate(Path("/usr/local/lib/emeca-guardian"), Path("/etc/emeca-guardian"),
                uid, args.rollback)
    print("Reversão instalada." if args.rollback else "Atualização instalada.",
          "O timer fará a próxima passagem. Nenhum serviço reiniciado.")

