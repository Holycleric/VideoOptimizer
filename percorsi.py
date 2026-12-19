r"""Percorsi lunghi di Windows e nomi di file particolari.

Windows rifiuta i percorsi oltre 259 caratteri ("[WinError 3] Impossibile trovare il percorso")
se non hanno la forma estesa \\?\C:\... o \\?\UNC\server\condivisione\...
Regola: si lavora sui file con esteso(), si mostra e si salva sempre normale().
"""
import hashlib
import os
from pathlib import Path

PREFISSO = "\\\\?\\"
PREFISSO_UNC = "\\\\?\\UNC\\"
MAX_PERCORSO = 259   # limite di Windows senza forma estesa
MAX_NOME = 255       # limite del singolo nome (in byte UTF-8 su molti NAS)


def normale(p):
    """Percorso senza il prefisso esteso, da mostrare, salvare o passare alla shell di Windows."""
    s = str(p)
    if s.startswith(PREFISSO_UNC):
        return "\\\\" + s[len(PREFISSO_UNC):]
    return s[len(PREFISSO):] if s.startswith(PREFISSO) else s


def esteso(p):
    """Path in forma estesa: regge percorsi oltre 260 caratteri. I percorsi derivati la ereditano."""
    s = str(p)
    if os.name != "nt" or s.startswith(PREFISSO):
        return Path(s)
    s = os.path.abspath(s)
    return Path(PREFISSO_UNC + s[2:] if s.startswith("\\\\") else PREFISSO + s)


def temporaneo(p, suffisso):
    """File temporaneo accanto a p; se il nome supererebbe il limite se ne usa uno corto e stabile."""
    p = Path(p)
    nome = p.name + suffisso
    if len(nome.encode("utf-8", "surrogatepass")) > MAX_NOME:
        nome = "vo-" + hashlib.sha1(p.name.encode("utf-8", "surrogatepass")).hexdigest()[:16] + suffisso
    return p.with_name(nome)


def messaggio(e, percorso=False):
    """Testo di un errore per l'utente, senza prefisso esteso; con percorso=True aggiunge il file coinvolto."""
    if isinstance(e, OSError) and e.strerror:
        return f"{e.strerror}: {normale(e.filename)}" if percorso and e.filename else e.strerror
    return str(e).replace(PREFISSO_UNC, "\\\\").replace(PREFISSO, "")
