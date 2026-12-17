"""Crea data/lista_SD.xlsx: tutti i titoli con file sotto i 720p, da usare
per cercare versioni migliori (almeno 720p).

Uso:  python make_sd_list.py
"""
import re
from collections import defaultdict
from pathlib import Path

from openpyxl import Workbook
from openpyxl.comments import Comment
from openpyxl.formatting.rule import FormulaRule
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter
from openpyxl.worksheet.datavalidation import DataValidation

from analyze import load_all

ROOT = Path(__file__).resolve().parent
OUT = ROOT / "data" / "lista_SD.xlsx"
RANGE_DIR = re.compile(r"^[A-Z0-9#]{1,2}\s*-\s*[A-Z0-9]{1,2}$", re.I)
SEASON_DIR = re.compile(r"(stagione|season|serie\s*\d|^s\d{1,2}$|^\d{1,2}[a-z]?\s*stag)", re.I)

STATI = ["Da cercare", "Trovata 720p", "Trovata 1080p o superiore", "Non esiste: valutare upscaling", "Va bene così (SD)", "Da eliminare"]

FONT = "Arial"
HDR_FILL = PatternFill("solid", fgColor="1F3864")
HDR_FONT = Font(name=FONT, bold=True, color="FFFFFF")
INPUT_FILL = PatternFill("solid", fgColor="FFF2CC")
BODY = Font(name=FONT, size=10)
THIN = Side(style="thin", color="D9D9D9")


def title_of(r):
    """(titolo, sottocartella) a partire dal percorso."""
    p = Path(r["path"])
    root = Path(r.get("root") or "")
    rel = [x for x in p.parent.parts[len(root.parts):]] if root.parts else list(p.parent.parts[1:])
    rel = [x for x in rel if not RANGE_DIR.match(x) and not x.lower().startswith("z - ")]
    if r["library"] == "Film":
        # la libreria Film e' ordinata per genere: un titolo per file
        return p.stem, " / ".join(rel)
    if not rel:
        return p.stem, ""
    title = rel[0]
    sub = " / ".join(rel[1:])
    return title, sub


def style_header(ws, row, ncols):
    for c in range(1, ncols + 1):
        cell = ws.cell(row=row, column=c)
        cell.fill, cell.font = HDR_FILL, HDR_FONT
        cell.alignment = Alignment(vertical="center", wrap_text=True)
    ws.row_dimensions[row].height = 30


def main():
    import sqlite3
    con = sqlite3.connect(ROOT / "data" / "inventory.db")
    roots = dict(con.execute("SELECT path, root FROM files").fetchall())
    con.close()

    rows = [r for r in load_all() if r.get("vcodec")]
    for r in rows:
        r["root"] = roots.get(r["path"], "")
    all_by_title = defaultdict(list)
    for r in rows:
        all_by_title[(r["library"], title_of(r)[0])].append(r)
    sd = [r for r in rows if r["res"] == "SD"]

    groups = defaultdict(list)
    for r in sd:
        groups[(r["library"], title_of(r)[0])].append(r)

    wb = Workbook()

    # ------------------------------------------------------------ Istruzioni
    ws0 = wb.active
    ws0.title = "Istruzioni"
    ws0.column_dimensions["A"].width = 26
    ws0.column_dimensions["B"].width = 95
    lines = [
        ("Lista dei video SD", None),
        ("", None),
        ("A cosa serve", "Elenca tutti i titoli dell'archivio che hanno file sotto i 720p, per cercare versioni migliori (almeno 720p)."),
        ("Foglio \"Titoli SD\"", "Una riga per serie o film. Qui si lavora: compila le colonne gialle."),
        ("Foglio \"File SD\"", "Una riga per ogni file SD, per vedere i dettagli tecnici (risoluzione, codec, audio)."),
        ("Foglio \"Riepilogo\"", "Conteggi automatici per stato e libreria, si aggiornano da soli."),
        ("", None),
        ("Colonne da compilare (gialle)", "Stato · Fonte / link · Note"),
        ("Stato: valori possibili", " · ".join(STATI)),
        ("", None),
        ("Esempio di riga compilata", "Stato = \"Trovata 1080p o superiore\" · Fonte / link = \"Blu-ray ITA, release 2019\" · Note = \"manca la stagione 3\""),
        ("", None),
        ("Origine dei dati", f"Scansione ffprobe dell'archivio (data/inventory.db). \"SD\" = larghezza sotto 1100 px e altezza sotto 650 px. Totale file SD: {len(sd)}."),
    ]
    for i, (a, b) in enumerate(lines, 1):
        ws0.cell(row=i, column=1, value=a).font = Font(name=FONT, bold=True, size=14 if i == 1 else 10)
        if b:
            c = ws0.cell(row=i, column=2, value=b)
            c.font = BODY
            c.alignment = Alignment(wrap_text=True, vertical="top")
    ws0["A8"].fill = INPUT_FILL

    # ------------------------------------------------------------ Titoli SD
    ws = wb.create_sheet("Titoli SD")
    head = ["Libreria", "Titolo", "File SD", "File totali del titolo", "% SD", "Spazio SD (GB)", "Ore SD",
            "Risoluzione tipica", "Codec prevalente", "Sottocartelle (stagioni / genere)", "Cartella",
            "Stato", "Fonte / link", "Note"]
    widths = [16, 42, 9, 11, 8, 11, 8, 13, 16, 40, 55, 26, 34, 34]
    ws.append(head)
    style_header(ws, 1, len(head))
    order = sorted(groups.items(), key=lambda kv: (kv[0][0], kv[0][1].lower()))
    for (lib, title), items in order:
        tot = len(all_by_title[(lib, title)])
        res = max(set(f"{r['width']}x{r['height']}" for r in items), key=lambda k: sum(1 for r in items if f"{r['width']}x{r['height']}" == k))
        codec = max(set(r["vfamily"] for r in items), key=lambda k: sum(1 for r in items if r["vfamily"] == k))
        subs = sorted({title_of(r)[1] for r in items if title_of(r)[1]})
        parent_parts = Path(items[0]["path"]).parent.parts
        folder = str(Path(*parent_parts[:parent_parts.index(title) + 1])) if title in parent_parts \
            else str(Path(items[0]["path"]).parent)
        n = ws.max_row + 1
        home = "amatorial" in folder.lower()
        ws.append([lib, title, len(items), tot, None, round(sum(r["size"] for r in items) / 2**30, 2),
                   round(sum(r["duration"] for r in items) / 3600, 1), res, codec,
                   ", ".join(subs)[:300], folder, "Va bene così (SD)" if home else "Da cercare", None,
                   "Video personali: non esistono altre versioni" if home else None])
        ws.cell(row=n, column=5, value=f"=IF(D{n}=0,0,C{n}/D{n})")
    last = ws.max_row
    for row in ws.iter_rows(min_row=2, max_row=last):
        for c in row:
            c.font = BODY
            c.border = Border(bottom=THIN)
        for c in row[11:14]:
            c.fill = INPUT_FILL
    for r in range(2, last + 1):
        ws.cell(row=r, column=5).number_format = "0%"
        ws.cell(row=r, column=6).number_format = "#,##0.00"
        ws.cell(row=r, column=7).number_format = "#,##0.0"
    for i, w in enumerate(widths, 1):
        ws.column_dimensions[get_column_letter(i)].width = w
    ws.freeze_panes = "C2"
    ws.auto_filter.ref = f"A1:{get_column_letter(len(head))}{last}"
    dv = DataValidation(type="list", formula1='"' + ",".join(STATI) + '"', allow_blank=True)
    dv.error, dv.errorTitle = "Scegli uno degli stati dell'elenco", "Stato non valido"
    ws.add_data_validation(dv)
    dv.add(f"L2:L{max(last, 2)}")  # anche senza video SD (solo intestazione)
    # colori per stato
    colors = {"Trovata": "E2EFDA", "Non esiste": "FCE4D6", "Va bene": "EDEDED", "Da eliminare": "EDEDED"}
    for key, col in colors.items():
        ws.conditional_formatting.add(f"A2:K{max(last, 2)}", FormulaRule(formula=[f'LEFT($L2,{len(key)})="{key}"'],
                                                               fill=PatternFill("solid", fgColor=col)))
    ws["E1"].comment = Comment("Quota di file SD sul totale dei file di quel titolo (formula).", "VideoOptimizer")
    ws["L1"].comment = Comment("Scegli dal menu a tendina. Valori: " + "; ".join(STATI), "VideoOptimizer")

    # ------------------------------------------------------------ File SD
    wf = wb.create_sheet("File SD")
    head2 = ["Libreria", "Titolo", "Sottocartella", "File", "Risoluzione", "Codec", "Durata (min)", "Dimensione (MB)",
             "Video kbps", "Audio", "Sottotitoli", "Compatibilità TV", "Percorso completo"]
    widths2 = [16, 36, 26, 60, 12, 10, 11, 13, 10, 36, 26, 16, 90]
    wf.append(head2)
    style_header(wf, 1, len(head2))
    for r in sorted(sd, key=lambda r: (r["library"], title_of(r)[0].lower(), r["path"].lower())):
        t, sub = title_of(r)
        wf.append([r["library"], t, sub, Path(r["path"]).name, f"{r['width']}x{r['height']}", r["vcodec"],
                   round(r["duration"] / 60, 1), round(r["size"] / 2**20), r["video_kbps"], r["audio"], r["subs"],
                   r["status"], r["path"]])
    for row in wf.iter_rows(min_row=2, max_row=wf.max_row):
        for c in row:
            c.font = BODY
    for i, w in enumerate(widths2, 1):
        wf.column_dimensions[get_column_letter(i)].width = w
    wf.freeze_panes = "E2"
    wf.auto_filter.ref = f"A1:{get_column_letter(len(head2))}{wf.max_row}"

    # ------------------------------------------------------------ Riepilogo
    wr = wb.create_sheet("Riepilogo", 1)
    libs = sorted({k[0] for k in groups})
    wr.append(["Stato"] + libs + ["Totale titoli", "Spazio (GB)"])
    style_header(wr, 1, len(libs) + 3)
    rng = f"'Titoli SD'!$L$2:$L${last}"
    for i, st in enumerate(STATI, 2):
        wr.cell(row=i, column=1, value=st)
        for j, lib in enumerate(libs, 2):
            wr.cell(row=i, column=j, value=f"=COUNTIFS({rng},$A{i},'Titoli SD'!$A$2:$A${last},{get_column_letter(j)}$1)")
        wr.cell(row=i, column=len(libs) + 2, value=f"=COUNTIF({rng},$A{i})")
        wr.cell(row=i, column=len(libs) + 3, value=f"=SUMIF({rng},$A{i},'Titoli SD'!$F$2:$F${last})").number_format = "#,##0.0"
    tr = len(STATI) + 2
    wr.cell(row=tr, column=1, value="Totale")
    for j in range(2, len(libs) + 4):
        col = get_column_letter(j)
        c = wr.cell(row=tr, column=j, value=f"=SUM({col}2:{col}{tr - 1})")
        if j == len(libs) + 3:
            c.number_format = "#,##0.0"
    for row in wr.iter_rows(min_row=2, max_row=tr):
        for c in row:
            c.font = Font(name=FONT, size=10, bold=(c.row == tr))
    wr.column_dimensions["A"].width = 32
    for j in range(2, len(libs) + 4):
        wr.column_dimensions[get_column_letter(j)].width = 16

    wb.save(OUT)
    print(f"{OUT}: {len(groups)} titoli, {len(sd)} file SD, {sum(r['size'] for r in sd)/2**30:.0f} GB")


if __name__ == "__main__":
    main()
