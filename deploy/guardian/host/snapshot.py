"""Snapshot local sem exclusão. Executado por stdin na aplicação, sem depender do Django."""
import fcntl
import hashlib
import json
import os
from pathlib import Path
import shutil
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
    with sqlite3.connect(db.as_uri()+"?mode=ro", uri=True, timeout=5) as source:
        if source.execute("pragma page_count").fetchone()[0] * source.execute(
                "pragma page_size").fetchone()[0] > 48*MIB:
            raise ValueError("limite")
        with sqlite3.connect(":memory:") as mem:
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
    if digest((folder/"school.sqlite3").read_bytes()) != manifest["db"]:
        raise ValueError("checksum SQLite")
    if inventory(folder/"media") != manifest["media"]:
        raise ValueError("checksum mídia")
    with sqlite3.connect((folder/"school.sqlite3").as_uri()+"?mode=ro&immutable=1",
                         uri=True) as copy:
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


if __name__ == "__main__":
    os.umask(0o077)
    try:
        print(backup(Path("/data/emeca.sqlite3"), Path("/data/media"),
                     Path("/backups/guardian")))
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(type(exc).__name__)
        raise SystemExit(1)

