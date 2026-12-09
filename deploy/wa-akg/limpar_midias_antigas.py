"""Remover somente mídia da conta antiga, sem referências literais nos snapshots."""
import argparse
import gzip
import re
import sqlite3
import stat
from pathlib import Path


def limpar(root, dump, sqlite, session):
    if not re.fullmatch(r"[A-Za-z0-9_-]{3,120}", session):
        raise ValueError("Sessão inválida")
    root = Path(root)
    if not root.is_dir() or root.is_symlink():
        raise ValueError("Diretório de mídia inválido")
    prefix = (session + "-").encode()
    pattern = re.compile(re.escape(prefix) + rb"[A-Za-z0-9._-]+")
    files = {
        p.name.encode(): p for p in root.iterdir()
        if p.name.encode().startswith(prefix)
        and re.fullmatch(r"[A-Za-z0-9._-]+", p.name)
        and stat.S_ISREG(p.lstat().st_mode)
    }
    keep = set()

    def observe(data):
        if isinstance(data, str):
            data = data.encode()
        if not isinstance(data, bytes):
            return
        for m in pattern.finditer(data):
            word = m.group()
            for i in range(len(prefix) + 1, len(word) + 1):
                if word[:i] in files:
                    keep.add(word[:i])

    # Percorrer as duas fontes integralmente ANTES de qualquer exclusão.
    # Falha de leitura, tabela ou compressão bloqueia a remoção.
    with gzip.open(dump, "rb") as f:
        for line in f:
            observe(line)
    with sqlite3.connect(Path(sqlite).resolve().as_uri() + "?mode=ro", uri=True) as c:
        if c.execute("PRAGMA integrity_check").fetchone() != ("ok",):
            raise ValueError("Snapshot escolar inválido")
        for (name,) in c.execute("SELECT name FROM sqlite_master WHERE type='table'"):
            for row in c.execute('SELECT * FROM "' + name.replace('"', '""') + '"'):
                for value in row:
                    observe(value)

    removed = size = 0
    for name, p in files.items():
        if name in keep:
            continue
        st = p.lstat()
        if not stat.S_ISREG(st.st_mode):
            raise RuntimeError("Arquivo mudou")
        p.unlink()
        size += st.st_size
        removed += 1
    return removed, size, len(keep)


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--root", required=True)
    p.add_argument("--dump", required=True)
    p.add_argument("--sqlite", required=True)
    p.add_argument("--session", required=True)
    a = p.parse_args()
    n, size, keep = limpar(a.root, a.dump, a.sqlite, a.session)
    print(f"Midias antigas sem referencia literal removidas: {n}; bytes: {size}; preservadas por referencia: {keep}")
