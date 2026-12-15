"""Atualização atômica do controle de energia no supervisor da PR 73."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import stat
import sys
import tempfile

SOURCE = Path(__file__).resolve().parent
OLD = "394944ee27625fe8e0fb61153a68e6b0be199674777642a6281174073223f9ca"
NEW = "919930df019ab311aa8be535d7b8948280604efa850aa5800a6f502231e93a6d"
PINS = {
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
    fd = os.open(path.parent, os.O_DIRECTORY | os.O_RDONLY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def private(folder):
    meta = folder.lstat()
    if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid()
            or meta.st_mode & 0o077):
        raise PermissionError("diretório não privado")


def migrate(code, config, uid, rollback=False):
    private(code)
    private(config)
    options = config/"options.json"
    active = code/"energy.py"
    saved = code/"energy.pre75"
    for path in (options, active, saved, *(code/name for name in PINS)):
        if path == saved and not path.exists() and not path.is_symlink():
            continue
        meta = path.lstat()
        if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                or meta.st_mode & 0o022 or meta.st_nlink != 1):
            raise PermissionError("arquivo inseguro")
    delegate = json.loads(options.read_bytes()).get("delegate_uid")
    if type(delegate) is not int or delegate < 1000 or uid != delegate:
        raise PermissionError("operador divergente")
    if any(digest((code/name).read_bytes()) != pin for name, pin in PINS.items()):
        raise ValueError("supervisor divergente")
    before = active.read_bytes()
    if saved.exists() and digest(saved.read_bytes()) != OLD:
        raise ValueError("cópia anterior divergente")
    if rollback:
        if digest(before) != NEW or not saved.exists():
            raise ValueError("reversão indisponível")
        replace(active, saved.read_bytes())
        return
    if digest(before) == NEW:
        return
    if digest(before) != OLD:
        raise ValueError("revisão local inesperada")
    data = (SOURCE/"energy.py").read_bytes()
    if digest(data) != NEW:
        raise ValueError("pacote divergente")
    if not saved.exists():
        replace(saved, before)
    replace(active, data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--rollback", action="store_true")
    args = parser.parse_args()
    if os.geteuid() or not sys.flags.isolated or not sys.flags.dont_write_bytecode:
        parser.error("Usar sudo e python3 -IB")
    os.umask(0o077)
    runtime = Path("/run/emeca-guardian")
    private(runtime)
    with (runtime/"lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        migrate(Path("/usr/local/lib/emeca-guardian"), Path("/etc/emeca-guardian"),
                int(os.environ["SUDO_UID"]), args.rollback)
    print("Reversão concluída." if args.rollback else "Controle de energia atualizado.",
          "Aguardar o próximo ciclo do timer.")

