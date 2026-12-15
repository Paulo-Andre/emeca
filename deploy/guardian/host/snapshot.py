"""Snapshot local sem exclusão. Executado por stdin na aplicação, sem depender do Django."""
from contextlib import closing
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import sys
import sqlite3
import tempfile

MIB = 1024**2


def digest(data):
    return hashlib.sha256(data).hexdigest()


def inventory(media):
    if media.is_symlink():
        raise ValueError("media")
    result = {}
    size = 0
    for path in sorted(media.rglob("*")):
        if path.is_symlink() or not (path.is_dir() or path.is_file()):
            raise ValueError("arquivo especial")
        if path.is_file():
            size += path.stat().st_size
            if size > 32*MIB or len(result) >= 4096:
                raise ValueError("limite de mídia")
            result[path.relative_to(media).as_posix()] = digest(path.read_bytes())
    return result


def database(db):
    if not db.is_file() or db.is_symlink() or db.stat().st_size > 48*MIB:
        raise ValueError("origem")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=5)) as source:
        if source.execute("pragma page_count").fetchone()[0] * source.execute(
                "pragma page_size").fetchone()[0] > 48*MIB:
            raise ValueError("limite")
        with closing(sqlite3.connect(":memory:")) as mem:
            source.backup(mem, pages=128, sleep=0.05)
            if mem.execute("pragma integrity_check").fetchall() != [("ok",)] or \
                    mem.execute("pragma foreign_key_check").fetchone():
                raise ValueError("integridade")
            return mem.serialize()


def verify(folder, manifest):
    if folder.is_symlink() or (folder/"manifest.json").is_symlink():
        raise ValueError("destino")
    if json.loads((folder/"manifest.json").read_bytes()) != manifest:
        raise ValueError("manifesto")
    db = folder/"school.sqlite3"
    if db.is_symlink() or not db.is_file() or db.stat().st_size > 48*MIB:
        raise ValueError("arquivo SQLite inválido")
    if digest(db.read_bytes()) != manifest["db"]:
        raise ValueError("checksum SQLite")
    if inventory(folder/"media") != manifest["media"]:
        raise ValueError("checksum mídia")
    with closing(sqlite3.connect(db.as_uri()+"?mode=ro&immutable=1", uri=True)) as copy:
        if copy.execute("pragma quick_check").fetchone() != ("ok",):
            raise ValueError("reabertura")


def backup(db, media, target):
    if target.is_symlink():
        raise ValueError("destino")
    target.mkdir(mode=0o700, exist_ok=True)
    if target.stat().st_mode & 0o077 or target.stat().st_uid != os.geteuid():
        raise PermissionError("diretório privado necessário")
    with os.fdopen(os.open(target/".lock",
            os.O_CREAT | os.O_RDWR | os.O_NOFOLLOW, 0o600), "r+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        files = inventory(media)
        image = database(db)
        if files != inventory(media):
            raise ValueError("alteração concorrente")
        manifest = dict(db=digest(image), media=files)
        encoded = json.dumps(manifest, sort_keys=True).encode()
        folder = target / digest(encoded)
        if folder.exists():
            verify(folder, manifest)
            return "unchanged"
        if shutil.disk_usage(target).free < 5*1024*MIB:
            raise OSError("espaço insuficiente")
        existing = [p for p in target.iterdir() if p.is_dir() and not p.is_symlink()]
        if len(existing) >= 32 or sum(p.stat().st_size for p in target.rglob("*")
                                      if p.is_file()) + len(image) + 32*MIB > 512*MIB:
            raise OSError("revisar arquivo externo")
        previous = max((p for p in existing if (p/"manifest.json").is_file()),
                       key=lambda p: p.stat().st_mtime, default=None)
        tmp = Path(tempfile.mkdtemp(dir=target, prefix=".partial-"))
        (tmp/"media").mkdir()
        def save(name, checksum, data):
            path = tmp/name
            path.parent.mkdir(exist_ok=True, parents=True)
            old = previous/name if previous else None
            if old and old.is_file() and not old.is_symlink() and digest(old.read_bytes()) == checksum:
                os.link(old, path)
                return
            with path.open("xb") as dest:
                dest.write(data)
                dest.flush()
                os.fsync(dest.fileno())
        save("school.sqlite3", manifest["db"], image)
        for name, checksum in files.items():
            save("media/"+name, checksum, (media/name).read_bytes())
        save("manifest.json", digest(encoded), encoded)
        verify(tmp, manifest)
        tmp.rename(folder)
        fd = os.open(target, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)
        return "created"


def verify_latest(target):
    """Restauração de ensaio em memória, sem abrir a base ativa."""
    if target.is_symlink() or not target.is_dir() or target.stat().st_mode & 0o077:
        raise ValueError("diretório inválido")
    copies = [p for p in target.iterdir() if re.fullmatch("[0-9a-f]{64}", p.name)]
    if not copies:
        raise ValueError("sem cópia")
    if any(p.is_symlink() or not p.is_dir() for p in copies):
        raise ValueError("diretório suspeito")
    folder = max(copies, key=lambda p:p.stat().st_mtime_ns)
    path = folder/"manifest.json"
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 4*MIB:
        raise ValueError("manifesto inválido")
    encoded = path.read_bytes()
    if digest(encoded) != folder.name:
        raise ValueError("identidade da cópia")
    manifest = json.loads(encoded)
    verify(folder, manifest)
    uri = (folder/"school.sqlite3").as_uri()+"?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as src, closing(sqlite3.connect(":memory:")) as dest:
        src.backup(dest)
        if dest.execute("pragma integrity_check").fetchall() != [("ok",)] or \
                dest.execute("pragma foreign_key_check").fetchone():
            raise ValueError("cópia inconsistente")
    return "verified"



if __name__ == "__main__":
    os.umask(0o077)
    try:
        target = Path("/backups/guardian")
        if sys.argv[1:] == ["verify"]:
            print(verify_latest(target))
        elif sys.argv[1:] in ([], ["backup"]):
            print(backup(Path("/data/emeca.sqlite3"), Path("/data/media"), target))
        else:
            raise ValueError("ação inválida")
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(type(exc).__name__)
        raise SystemExit(1)

