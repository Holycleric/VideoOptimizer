"""VideoOptimizer: interfaccia grafica.

Ciclo di lavoro su una cartella, mostrato in alto come quattro passaggi:
  1. Analizza origine: legge i video con ffprobe e li elenca nella scheda Analisi;
  2. Converti: da A a B (processo separato, sopravvive alla chiusura della finestra);
  3. Verifica destinazione: controlla i file prodotti e aggiorna la scheda Analisi;
  4. Sostituisci originali: manda gli originali nel Cestino e mette al loro posto i file convertiti;
poi la rilettura dell'origine mostra i file come gia' ottimizzati.
"""
import ctypes
import json
import os
import queue
import subprocess
import sys
import threading
import time
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk

VERSION = "1.1"
ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT))
import settings  # noqa: E402  (config.json personale, creato da config.example.json)
STATE = ROOT / "stato"
STATE.mkdir(exist_ok=True)
SETTINGS = STATE / "gui_settings.json"
PY = str(Path(sys.executable).with_name("python.exe"))
NOWIN = getattr(subprocess, "CREATE_NO_WINDOW", 0)
POLL_MS = 1000


# ------------------------------------------------------------------ utilita'
def pid_alive(pid):
    if not pid:
        return False
    h = ctypes.windll.kernel32.OpenProcess(0x1000, False, int(pid))  # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ctypes.windll.kernel32.GetExitCodeProcess(h, ctypes.byref(code))
    ctypes.windll.kernel32.CloseHandle(h)
    return code.value == 259  # STILL_ACTIVE


def read_json(p):
    try:
        return json.loads(Path(p).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def size(b):
    if b is None:
        return ""
    return f"{b / 2**30:.2f} GB".replace(".", ",") if b >= 2**30 else f"{b / 2**20:.0f} MB"


def dur(s):
    if s is None or s < 0:
        return "–"
    s = int(s)
    h, m = divmod(s // 60, 60)
    return f"{h} h {m:02d} min" if h else f"{m} min {s % 60:02d} s"


def pct(new, old):
    return f"{1 - new / old + 0.0:.0%}".replace("-0%", "0%") if new and old else ""


def same_path(a, b):
    try:
        return bool(a and b) and Path(a).resolve() == Path(b).resolve()
    except OSError:
        return False


def start_job(name, args):
    out = open(STATE / f"{name}.out", "w", encoding="utf-8")
    p = subprocess.Popen([PY, "-u", *args], cwd=ROOT, stdout=out, stderr=subprocess.STDOUT,
                         creationflags=NOWIN | subprocess.CREATE_NEW_PROCESS_GROUP)
    (STATE / f"{name}.pid").write_text(str(p.pid))
    return p.pid


def job_pid(name):
    st = read_json(STATE / f"{name}_status.json")
    for pid in (st.get("pid"), (STATE / f"{name}.pid").read_text().strip() if (STATE / f"{name}.pid").exists() else None):
        if pid and pid_alive(pid):
            return int(pid)
    return None


def kill_job(name):
    pid = job_pid(name)
    if pid:
        subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)
    p = STATE / f"{name}_status.json"
    st = read_json(p)
    if st:
        st.update(state="interrotto", current=None, currents=[],
                  message="Interrotto dall'utente. Riavviando riprende dai file non completati.")
        p.write_text(json.dumps(st, ensure_ascii=False), encoding="utf-8")


def tail(p, n=12):
    try:
        return "\n".join(Path(p).read_text(encoding="utf-8", errors="replace").splitlines()[-n:])
    except OSError:
        return ""


class Operation:
    """Lavoro breve eseguito in un thread della finestra (analisi, verifica, sostituzione)."""

    def __init__(self):
        self.name = None
        self.text = ""
        self.frac = 0.0
        self.results = queue.Queue()

    @property
    def busy(self):
        return self.name is not None

    def run(self, name, fn, on_done):
        if self.busy:
            return False
        self.name, self.text, self.frac = name, f"{name}…", 0.0

        def progress(done, total, label):
            self.frac = done / total if total else 0
            self.text = f"{name}: {label}"

        def body():
            try:
                res, err = fn(progress), None
            except Exception as e:
                res, err = None, e
            self.results.put((on_done, res, err))
        threading.Thread(target=body, daemon=True).start()
        return True

    def poll(self):
        while not self.results.empty():
            on_done, res, err = self.results.get()
            self.name = None
            on_done(res, err)


# ------------------------------------------------------------------- stile
# Due palette con gli stessi nomi (token): i widget usano solo i nomi, mai i colori diretti.
# Contrasto del testo normale >= 4,5:1 su sfondo e riquadri in entrambi i temi.
THEMES = {
    "light": {
        "bg": "#f3f3f3", "card": "#ffffff", "border": "#d9d9d9", "text": "#1b1b1b", "muted": "#5c5c5c",
        "accent": "#0f6cbd", "accent_hover": "#115ea3", "accent_bg": "#e8f1fb", "bar": "#79b4ea",
        "success": "#0e700e", "success_bg": "#e5f3e2", "success_border": "#9ccf96",
        "danger": "#c42b1c", "danger_bg": "#fdecee", "danger_pressed": "#f9d6da",
        "warn_bg": "#fff4ce", "tile": "#ececec", "disabled": "#9a9a9a",
        "on_accent": "#ffffff", "accent_disabled": "#b9d0e8", "on_accent_disabled": "#ffffff",
        "hover": "#f4f4f4", "pressed": "#e3e3e3", "chip_hover": "#e7e7e7", "tab_hover": "#eaeaea",
        "select": "#cfe3f7", "heading": "#f7f7f7", "heading_hover": "#eeeeee",
    },
    "dark": {
        "bg": "#202020", "card": "#2b2b2b", "border": "#454545", "text": "#f3f3f3", "muted": "#b8b8b8",
        "accent": "#60cdff", "accent_hover": "#4fb6e6", "accent_bg": "#1d3646", "bar": "#2f6fa3",
        "success": "#6ccb5f", "success_bg": "#1e3a1c", "success_border": "#3f7a38",
        "danger": "#ff99a4", "danger_bg": "#43262a", "danger_pressed": "#5a3036",
        "warn_bg": "#433519", "tile": "#333333", "disabled": "#7a7a7a",
        "on_accent": "#002233", "accent_disabled": "#2b4a5e", "on_accent_disabled": "#8fa9ba",
        "hover": "#323232", "pressed": "#3a3a3a", "chip_hover": "#383838", "tab_hover": "#2a2a2a",
        "select": "#2c4c66", "heading": "#262626", "heading_hover": "#303030",
    },
}
C = dict(THEMES["light"])  # palette attiva: si aggiorna sul posto quando cambia il tema
FONT = ("Segoe UI", 10)


def system_theme():
    """Tema delle app scelto in Windows (Impostazioni > Personalizzazione > Colori)."""
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize") as k:
            return "light" if winreg.QueryValueEx(k, "AppsUseLightTheme")[0] else "dark"
    except OSError:
        return "light"


def dark_titlebar(win, dark):
    """Barra del titolo scura o chiara (Windows 10 20H1+ e 11)."""
    try:
        win.update_idletasks()
        hwnd = ctypes.windll.user32.GetParent(win.winfo_id())
        val = ctypes.c_int(1 if dark else 0)
        ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val))
    except Exception:
        pass


def apply_theme(root, name):
    """Cambia la palette attiva, ridisegna gli stili ttk e ricolora i widget tk classici."""
    old = dict(C)
    C.clear()
    C.update(THEMES[name])
    setup_style(root)
    rev = {}
    for k, v in old.items():  # colore vecchio -> token (il primo vince: "card" prima di "on_accent")
        rev.setdefault(v.lower(), k)
    stack = [root]
    while stack:
        w = stack.pop()
        stack.extend(w.winfo_children())
        if isinstance(w, ttk.Combobox):
            try:  # elenco a discesa gia' creato
                lb = f"{w.tk.call('ttk::combobox::PopdownWindow', w)}.f.l"
                w.tk.call(lb, "configure", "-background", C["card"], "-foreground", C["text"],
                          "-selectbackground", C["select"], "-selectforeground", C["text"])
            except tk.TclError:
                pass
        if hasattr(w, "retheme"):
            w.retheme()
        if isinstance(w, ttk.Widget) or w is root:  # la finestra principale la colora gia' setup_style
            continue
        for opt in ("background", "foreground", "highlightbackground", "highlightcolor", "insertbackground"):
            try:
                tok = rev.get(str(w.cget(opt)).lower())
            except tk.TclError:
                continue
            if tok:
                w.configure({opt: C[tok]})
    for w in [root] + [x for x in root.winfo_children() if isinstance(x, tk.Toplevel)]:
        dark_titlebar(w, name == "dark")


def setup_style(root):
    """Tema chiaro coerente con Windows 11: superfici neutre, un solo colore d'accento, rosso solo per le azioni distruttive."""
    import tkinter.font as tkfont
    for name in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont"):
        tkfont.nametofont(name).configure(family="Segoe UI", size=10)
    s = ttk.Style(root)
    if s.theme_use() != "clam":
        s.theme_use("clam")
    root.configure(background=C["bg"])
    s.configure(".", background=C["bg"], foreground=C["text"], bordercolor=C["border"], lightcolor=C["bg"],
                darkcolor=C["bg"], troughcolor=C["tile"], focuscolor=C["accent"], font=FONT,
                arrowcolor=C["muted"], indicatorbackground=C["card"], indicatorforeground=C["text"],
                selectbackground=C["select"], selectforeground=C["text"], insertcolor=C["text"])
    s.configure("Card.TFrame", background=C["card"], relief="solid", borderwidth=1)
    s.configure("Card.TLabel", background=C["card"])
    s.configure("CardMuted.TLabel", background=C["card"], foreground=C["muted"])
    # il tema clam ha colori propri per la casella: senza questi la crocetta resta nera anche sul fondo scuro
    # stati del tema clam (chiari di fabbrica): passaggio del mouse, disattivato, selezione senza focus
    s.map(".", background=[("disabled", C["bg"]), ("active", C["hover"])], foreground=[("disabled", C["disabled"])],
          selectbackground=[("!focus", C["select"])], selectforeground=[("!focus", C["text"])])
    s.configure("TCheckbutton", indicatorbackground=C["card"], indicatorforeground=C["text"],
                upperbordercolor=C["muted"], lowerbordercolor=C["muted"])
    s.map("TCheckbutton", indicatorbackground=[("pressed", C["pressed"]), ("disabled", C["bg"])],
          indicatorforeground=[("disabled", C["disabled"])])
    s.configure("Card.TCheckbutton", background=C["card"])
    s.map("Card.TCheckbutton", background=[("active", C["card"])])
    s.configure("Muted.TLabel", foreground=C["muted"])
    s.configure("Section.TLabel", font=("Segoe UI", 10, "bold"))
    s.configure("CardSection.TLabel", background=C["card"], font=("Segoe UI", 10, "bold"))
    s.configure("Status.TLabel", font=("Segoe UI", 10, "bold"))
    s.configure("Tile.TFrame", background=C["tile"])
    s.configure("TileKey.TLabel", background=C["tile"], foreground=C["muted"], font=("Segoe UI", 9))
    s.configure("TileVal.TLabel", background=C["tile"], font=("Segoe UI", 14, "bold"))
    s.configure("TButton", padding=(12, 5), background=C["card"], lightcolor=C["card"], darkcolor=C["card"])
    s.map("TButton", background=[("disabled", C["bg"]), ("pressed", C["pressed"]), ("active", C["hover"])],
          foreground=[("disabled", C["disabled"])], lightcolor=[("disabled", C["bg"])], darkcolor=[("disabled", C["bg"])])
    s.configure("Primary.TButton", background=C["accent"], foreground=C["on_accent"], bordercolor=C["accent"],
                lightcolor=C["accent"], darkcolor=C["accent"], font=("Segoe UI", 10, "bold"))
    s.map("Primary.TButton", background=[("disabled", C["accent_disabled"]), ("pressed", C["accent_hover"]), ("active", C["accent_hover"])],
          foreground=[("disabled", C["on_accent_disabled"])], bordercolor=[("disabled", C["accent_disabled"])],
          lightcolor=[("disabled", C["accent_disabled"]), ("active", C["accent_hover"])],
          darkcolor=[("disabled", C["accent_disabled"]), ("active", C["accent_hover"])])
    s.configure("Danger.TButton", foreground=C["danger"], bordercolor=C["danger"])
    s.map("Danger.TButton", background=[("disabled", C["bg"]), ("pressed", C["danger_pressed"]), ("active", C["danger_bg"])],
          foreground=[("disabled", C["disabled"])], bordercolor=[("disabled", C["border"])])
    s.configure("Link.TButton", background=C["card"], foreground=C["accent"], borderwidth=0, padding=(0, 2),
                lightcolor=C["card"], darkcolor=C["card"], bordercolor=C["card"])
    s.map("Link.TButton", background=[("active", C["card"]), ("pressed", C["card"])], foreground=[("active", C["accent_hover"])])
    s.configure("Chip.Toolbutton", padding=(10, 3), background=C["bg"], bordercolor=C["border"], relief="solid", borderwidth=1)
    s.map("Chip.Toolbutton", background=[("selected", C["accent_bg"]), ("active", C["chip_hover"])],
          foreground=[("selected", C["accent"])], bordercolor=[("selected", C["accent"])])
    s.configure("TNotebook", background=C["bg"], borderwidth=0, tabmargins=(10, 8, 10, 0))
    s.configure("TNotebook.Tab", padding=(16, 6), background=C["bg"], lightcolor=C["bg"], bordercolor=C["border"])
    s.map("TNotebook.Tab", background=[("selected", C["card"]), ("active", C["tab_hover"])],
          lightcolor=[("selected", C["card"])], font=[("selected", ("Segoe UI", 10, "bold"))])
    s.configure("Treeview", background=C["card"], fieldbackground=C["card"], rowheight=26, bordercolor=C["border"],
                lightcolor=C["card"], darkcolor=C["card"])
    s.map("Treeview", background=[("selected", C["select"])], foreground=[("selected", C["text"])])
    s.configure("Treeview.Heading", background=C["heading"], foreground=C["muted"], padding=(6, 4), relief="flat",
                lightcolor=C["heading"], darkcolor=C["border"])
    s.map("Treeview.Heading", background=[("active", C["heading_hover"])])
    for w in ("TEntry", "TCombobox", "TSpinbox"):
        s.configure(w, fieldbackground=C["card"], padding=4, lightcolor=C["card"], darkcolor=C["card"],
                    arrowcolor=C["muted"], background=C["card"])
        s.map(w, bordercolor=[("focus", C["accent"])], lightcolor=[("focus", C["accent"])],
              background=[("pressed", C["pressed"]), ("active", C["hover"]), ("readonly", C["card"])],
              arrowcolor=[("disabled", C["disabled"])])
    s.map("TCombobox", fieldbackground=[("readonly", C["card"])], selectbackground=[("readonly", C["card"])],
          selectforeground=[("readonly", C["text"])])
    s.configure("Horizontal.TProgressbar", background=C["bar"], troughcolor=C["tile"], bordercolor=C["tile"],
                lightcolor=C["bar"], darkcolor=C["bar"])
    s.configure("TLabelframe", background=C["bg"])
    s.configure("TLabelframe.Label", background=C["bg"], font=("Segoe UI", 10, "bold"))
    s.configure("Theme.TButton", padding=(10, 3))
    root.option_add("*TCombobox*Listbox.background", C["card"])
    root.option_add("*TCombobox*Listbox.foreground", C["text"])
    root.option_add("*TCombobox*Listbox.selectBackground", C["select"])
    root.option_add("*TCombobox*Listbox.selectForeground", C["text"])


def card(master, padding=(14, 10)):
    """Riquadro bianco con bordo sottile, contenuto in un frame interno con margini."""
    outer = ttk.Frame(master, style="Card.TFrame")
    inner = ttk.Frame(outer, style="Card.TFrame", padding=padding, borderwidth=0)
    inner.pack(fill="both", expand=True, padx=1, pady=1)
    return outer, inner


class Tiles(ttk.Frame):
    """Riga di riquadri con un numero grande e la sua etichetta."""

    def __init__(self, master, items):
        super().__init__(master)
        self.vals = {}
        for k, (key, label) in enumerate(items):
            f = ttk.Frame(self, style="Tile.TFrame", padding=(12, 6))
            f.grid(row=0, column=k, sticky="we", padx=(0 if k == 0 else 8, 0))
            self.columnconfigure(k, weight=1, uniform="tile")
            ttk.Label(f, text=label, style="TileKey.TLabel").pack(anchor="w")
            v = ttk.Label(f, text="–", style="TileVal.TLabel")
            v.pack(anchor="w")
            self.vals[key] = v

    def set(self, **values):
        for k, v in values.items():
            if self.vals[k]["text"] != v:
                self.vals[k]["text"] = v


# ------------------------------------------------------------------ widget
class TextBar(tk.Canvas):
    """Barra di avanzamento con la percentuale scritta sopra."""

    def __init__(self, master, height=22, background=None):
        super().__init__(master, height=height, highlightthickness=0, background=C["tile"], bd=0)
        self.frac, self.text = 0.0, ""
        self.bind("<Configure>", lambda e: self._draw())

    def retheme(self):
        self.configure(background=C["tile"])
        self._draw()

    def set(self, frac, text=None):
        frac = max(0.0, min(1.0, frac or 0.0))
        text = f"{frac:.0%}" if text is None else text
        if (frac, text) != (self.frac, self.text):
            self.frac, self.text = frac, text
            self._draw()

    def _draw(self):
        self.delete("all")
        w, h = self.winfo_width(), self.winfo_height()
        if self.frac > 0:
            self.create_rectangle(0, 0, int(w * self.frac), h, fill=C["bar"], width=0)
        self.create_text(w // 2, h // 2, text=self.text, font=("Segoe UI", 9, "bold"), fill=C["text"])


class FileTable(ttk.Frame):
    """Treeview che aggiorna solo le righe cambiate (regge migliaia di righe)."""

    def __init__(self, master, columns, widths, anchors=None, height=12, stretch=None):
        super().__init__(master, style="Card.TFrame")
        self.tree = ttk.Treeview(self, columns=columns, show="headings", height=height)
        stretch = stretch or {columns[1]}
        for c, w in zip(columns, widths):
            self.tree.heading(c, text=c, anchor=(anchors or {}).get(c, "w"))
            self.tree.column(c, width=w, minwidth=40, anchor=(anchors or {}).get(c, "w"), stretch=c in stretch)
        sb = ttk.Scrollbar(self, orient="vertical", command=self.tree.yview)
        self.tree.configure(yscrollcommand=sb.set)
        self.tree.pack(side="left", fill="both", expand=True, padx=(1, 0), pady=1)
        sb.pack(side="right", fill="y", pady=1, padx=(0, 1))
        self.rows = {}
        self.retheme()

    def retheme(self):
        for tag, bg, fg in (("in corso", C["accent_bg"], C["text"]), ("errore", C["danger_bg"], C["danger"]),
                            ("interrotto", C["danger_bg"], C["danger"]), ("ok", C["card"], C["text"]),
                            ("completato", C["card"], C["text"]), ("ricodificare", C["card"], C["text"]),
                            ("neutro", C["card"], C["text"]), ("grigio", C["card"], C["muted"]),
                            ("già presente", C["card"], C["muted"]), ("in attesa", C["card"], C["muted"])):
            self.tree.tag_configure(tag, background=bg, foreground=fg)

    def update_rows(self, rows):
        """rows: lista di (iid, valori, tag)."""
        seen = set()
        for iid, values, tag in rows:
            seen.add(iid)
            if iid not in self.rows:
                self.tree.insert("", "end", iid=iid, values=values, tags=(tag,))
            elif self.rows[iid] != (values, tag):
                self.tree.item(iid, values=values, tags=(tag,))
            self.rows[iid] = (values, tag)
        for iid in list(self.rows):
            if iid not in seen:
                self.tree.delete(iid)
                del self.rows[iid]
        order = [r[0] for r in rows]
        if list(self.tree.get_children()) != order:
            for k, iid in enumerate(order):
                self.tree.move(iid, "", k)

    def see_tag(self, tag):
        for iid, (_, t) in self.rows.items():
            if t == tag:
                self.tree.see(iid)
                return


class WorkerBox(ttk.Frame):
    """Una coda di lavoro: titolo, barra con %, nome del file e fase."""

    def __init__(self, master):
        super().__init__(master, style="Card.TFrame", padding=(10, 6))
        self.title = ttk.Label(self, text="", style="CardSection.TLabel")
        self.title.pack(anchor="w")
        self.bar = TextBar(self, height=20)
        self.bar.pack(fill="x", pady=(4, 3))
        self.name = ttk.Label(self, text="", width=1, style="Card.TLabel")
        self.name.pack(fill="x")
        self.detail = ttk.Label(self, text="", width=1, style="CardMuted.TLabel")
        self.detail.pack(fill="x")

    def set(self, title, c):
        self.title["text"] = title
        if c:
            self.bar.set(c.get("frac", 0))
            self.name["text"] = Path(c.get("name", "")).name
            self.detail["text"] = f"{c.get('detail', '')} · da {dur(time.time() - c.get('file_started', time.time()))}"
        else:
            self.bar.set(0, "")
            self.name["text"] = "in attesa"
            self.detail["text"] = ""


class Steps(ttk.Frame):
    """I quattro passaggi del ciclo, ciascuno con il suo stato; un clic avvia il passaggio."""

    @staticmethod
    def look(state):  # stato -> (sfondo del numero, colore del numero, bordo, simbolo)
        return {
            "done": (C["success_bg"], C["success"], C["success_border"], "✓"),
            "current": (C["accent"], C["on_accent"], C["accent"], None),
            "running": (C["accent_bg"], C["accent"], C["accent"], None),
            "error": (C["danger_bg"], C["danger"], C["danger"], "!"),
            "todo": (C["tile"], C["muted"], C["border"], None),
        }[state]

    def retheme(self):
        old, self.state = self.state, [None] * len(self.cells)
        for k, st in enumerate(old):
            if st:
                self.set(k, *st)

    def __init__(self, master, names, on_click):
        super().__init__(master)
        self.cells = []
        for k, name in enumerate(names):
            box = tk.Frame(self, background=C["card"], highlightthickness=1, highlightbackground=C["border"],
                           padx=10, pady=7, cursor="hand2")
            box.grid(row=0, column=k, sticky="we", padx=(0 if k == 0 else 8, 0))
            self.columnconfigure(k, weight=1, uniform="step")
            badge = tk.Label(box, text=str(k + 1), width=2, font=("Segoe UI", 10, "bold"))
            badge.pack(side="left", padx=(0, 10))
            txt = tk.Frame(box, background=C["card"])
            txt.pack(side="left", fill="x", expand=True)
            title = tk.Label(txt, text=name, background=C["card"], foreground=C["text"], font=("Segoe UI", 10, "bold"), anchor="w")
            title.pack(fill="x")
            sub = tk.Label(txt, text="", background=C["card"], foreground=C["muted"], font=("Segoe UI", 9), anchor="w")
            sub.pack(fill="x")
            for w in (box, badge, txt, title, sub):
                w.bind("<Button-1>", lambda e, k=k: on_click(k))
            self.cells.append((box, badge, sub, k + 1))
        self.state = [None] * len(names)

    def set(self, k, state, text):
        box, badge, sub, num = self.cells[k]
        if self.state[k] != (state, text):
            bg, fg, border, sym = self.look(state)
            badge.configure(background=bg, foreground=fg, text=sym or str(num))
            box.configure(highlightbackground=border, highlightthickness=2 if state == "current" else 1)
            sub.configure(text=text)
            self.state[k] = (state, text)


# ---------------------------------------------------------- scheda converti
ESITO = {  # (stato, operazione) -> testo della colonna Esito; icona e testo, non solo il colore
    "in corso": "◔ In corso", "in attesa": "○ In attesa", "errore": "✕ Errore", "già presente": "= Già presente",
    "interrotto": "✕ Interrotto",
}
FILTERS = (("tutti", "Tutti"), ("ricod", "Ricodificati"), ("remux", "Remux e copie"), ("altri", "Invariati"),
           ("err", "Errori"))


def esito(f):
    st = f.get("state", "")
    if st != "completato":
        return ESITO.get(st, st)
    a = f.get("action", "")
    if a.startswith("ricodificato"):
        return "✓ Ricodificato"
    if a.startswith("remux"):
        return "→ Solo remux"
    if a.startswith("copiato"):
        return "→ Copiato"
    return "– Invariato"


def gruppo(f):
    if f.get("state") in ("in corso", "in attesa"):
        return "attesa"  # compare solo in "Tutti"
    e = esito(f)
    if e.startswith("✕"):
        return "err"
    if e.startswith("✓"):
        return "ricod"
    if e.startswith("→"):
        return "remux"
    return "altri"


class ConvertTab(ttk.Frame):
    NAME = "convert"
    STEP_NAMES = ("Analizza origine", "Converti", "Verifica destinazione", "Sostituisci originali")

    def __init__(self, master, app, settings):
        super().__init__(master, padding=(14, 12))
        self.app, self.settings = app, settings
        self.next_step = 0

        # 1. passaggi
        self.steps = Steps(self, self.STEP_NAMES, self.run_step)
        self.steps.pack(fill="x")

        # 2. cartelle e opzioni essenziali
        outer, form = card(self)
        outer.pack(fill="x", pady=(12, 0))
        self.src = tk.StringVar(value=settings.get("src", ""))
        self.dst = tk.StringVar(value=settings.get("dst", ""))
        for r, (lbl, var) in enumerate((("Origine (A)", self.src), ("Destinazione (B)", self.dst))):
            ttk.Label(form, text=lbl, style="CardMuted.TLabel").grid(row=r, column=0, sticky="w", pady=3, padx=(0, 10))
            ttk.Entry(form, textvariable=var).grid(row=r, column=1, columnspan=3, sticky="we", pady=3)
            ttk.Button(form, text="Sfoglia…", command=lambda v=var: self.browse(v)).grid(row=r, column=4, padx=(8, 0), pady=3)
        form.columnconfigure(3, weight=1)

        self.recursive = tk.BooleanVar(value=settings.get("recursive", True))
        self.extras = tk.BooleanVar(value=settings.get("extras", True))
        self.fullvmaf = tk.BooleanVar(value=settings.get("fullvmaf", False))
        self.efficient = tk.StringVar(value=settings.get("efficient", "Remux in MKV"))
        self.content = tk.StringVar(value=settings.get("content", "Automatico (dal percorso)"))
        self.target = tk.StringVar(value=settings.get("target", "95"))
        self.minsav = tk.StringVar(value=settings.get("minsav", "10"))
        self.parallel = tk.StringVar(value=settings.get("parallel", "4"))
        self.qsv = tk.BooleanVar(value=settings.get("qsv", True))

        ttk.Label(form, text="Contenuto", style="CardMuted.TLabel").grid(row=2, column=0, sticky="w", pady=(6, 3))
        row = ttk.Frame(form, style="Card.TFrame", borderwidth=0)
        row.grid(row=2, column=1, columnspan=4, sticky="we", pady=(6, 3))
        ttk.Combobox(row, textvariable=self.content, state="readonly", width=24,
                     values=("Automatico (dal percorso)", "Animazione", "Live action")).pack(side="left")
        ttk.Label(row, text="File già efficienti", style="CardMuted.TLabel").pack(side="left", padx=(20, 8))
        ttk.Combobox(row, textvariable=self.efficient, state="readonly", width=18,
                     values=("Remux in MKV", "Copia così com'è", "Salta")).pack(side="left")
        self.b_adv = ttk.Button(row, style="Link.TButton", command=self.toggle_advanced)
        self.b_adv.pack(side="right")

        self.adv = ttk.Frame(form, style="Card.TFrame", borderwidth=0)
        checks = ttk.Frame(self.adv, style="Card.TFrame", borderwidth=0)
        checks.grid(row=0, column=0, columnspan=6, sticky="w")
        for text, var in (("Includi sottocartelle", self.recursive), ("Copia sottotitoli esterni e locandine", self.extras),
                          ("Usa anche la GPU Intel (Quick Sync)", self.qsv),
                          ("Verifica VMAF sul file intero (più lento)", self.fullvmaf)):
            ttk.Checkbutton(checks, text=text, variable=var, style="Card.TCheckbutton").pack(side="left", padx=(0, 18))
        for k, (lbl, w) in enumerate((
                ("Qualità minima (VMAF)", ttk.Spinbox(self.adv, from_=90, to=99, increment=0.5, textvariable=self.target, width=6)),
                ("Risparmio minimo (%)", ttk.Spinbox(self.adv, from_=0, to=50, increment=5, textvariable=self.minsav, width=6)),
                ("Codifiche NVENC in parallelo", ttk.Spinbox(self.adv, from_=1, to=4, increment=1, textvariable=self.parallel,
                                                             width=4, state="readonly")))):
            ttk.Label(self.adv, text=lbl, style="CardMuted.TLabel").grid(row=1, column=k * 2, sticky="w", pady=(8, 0),
                                                                        padx=(0 if k == 0 else 20, 8))
            w.grid(row=1, column=k * 2 + 1, sticky="w", pady=(8, 0))
        self.show_adv = bool(settings.get("advanced", False))
        self._place_advanced()

        # 3. azioni: un solo pulsante principale, la sostituzione separata e in rosso
        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(12, 0))
        self.b_main = ttk.Button(bar, style="Primary.TButton", command=lambda: self.run_step(self.next_step))
        self.b_main.pack(side="left")
        self.b_stop = ttk.Button(bar, text="Ferma dopo i file in corso", command=lambda: (STATE / "convert.stop").touch())
        self.b_kill = ttk.Button(bar, text="Interrompi subito", command=self.kill)
        ttk.Button(bar, text="Apri destinazione", command=self.open_dst).pack(side="left", padx=(8, 0))
        self.b_replace = ttk.Button(bar, text="Sostituisci originali…", style="Danger.TButton", command=self.replace)
        self.b_replace.pack(side="right")
        self._stop_shown = False

        # 4. stato e riepilogo
        self.state_lbl = ttk.Label(self, text="", style="Status.TLabel")
        self.state_lbl.pack(anchor="w", pady=(12, 4))
        self.overall = TextBar(self, height=22)
        self.overall.pack(fill="x")
        self.tiles = Tiles(self, (("files", "File"), ("orig", "Originali"), ("saved", "Risparmiato"),
                                  ("time", "Tempo"), ("err", "Errori")))
        self.tiles.pack(fill="x", pady=(8, 0))
        self.wframe = ttk.Frame(self)
        self.wframe.pack(fill="x", pady=(8, 0))
        self.workers = [WorkerBox(self.wframe) for _ in range(5)]
        self._shown_workers = 0

        # 5. filtri e tabella
        chips = ttk.Frame(self)
        chips.pack(fill="x", pady=(10, 6))
        self.filter = tk.StringVar(value="tutti")
        self.chips = {}
        for key, label in FILTERS:
            b = ttk.Radiobutton(chips, text=label, value=key, variable=self.filter, style="Chip.Toolbutton",
                                command=lambda: self.refresh(force_table=True))
            b.pack(side="left", padx=(0, 6))
            self.chips[key] = (b, label)
        cols = ("#", "File", "Esito", "Encoder", "Originale", "Nuovo", "Risparmio", "Note")
        self.table = FileTable(self, cols, (44, 330, 130, 120, 85, 85, 80, 330),
                               {c: "e" for c in ("#", "Originale", "Nuovo", "Risparmio")}, stretch={"File", "Note"})
        self.table.pack(fill="both", expand=True)

    # ---------------------------------------------------------- opzioni
    def _place_advanced(self):
        if self.show_adv:
            self.adv.grid(row=3, column=0, columnspan=5, sticky="we", pady=(8, 2))
        else:
            self.adv.grid_remove()
        self.b_adv["text"] = ("▾ Nascondi opzioni avanzate" if self.show_adv else "▸ Opzioni avanzate")

    def toggle_advanced(self):
        self.show_adv = not self.show_adv
        self._place_advanced()
        self.save_settings()

    # ---------------------------------------------------------- azioni
    def run_step(self, k):
        if k is None:
            return
        if self.app.op.busy or job_pid(self.NAME):
            if k != 1:
                messagebox.showinfo("Attendi", "C'è già un'operazione in corso.")
            return
        (self.analyze_src, self.start, self.verify_dst, self.replace)[k]()

    def browse(self, var):
        d = filedialog.askdirectory(initialdir=var.get() or None)
        if d:
            var.set(os.path.normpath(d))

    def open_dst(self):
        if self.dst.get() and Path(self.dst.get()).exists():
            os.startfile(self.dst.get())

    def save_settings(self):
        self.settings.update(src=self.src.get(), dst=self.dst.get(), recursive=self.recursive.get(), extras=self.extras.get(),
                             fullvmaf=self.fullvmaf.get(), efficient=self.efficient.get(), content=self.content.get(),
                             target=self.target.get(), minsav=self.minsav.get(), parallel=self.parallel.get(),
                             qsv=self.qsv.get(), advanced=self.show_adv)
        SETTINGS.write_text(json.dumps(self.settings, ensure_ascii=False, indent=1), encoding="utf-8")

    def content_mode(self):
        return {"Automatico (dal percorso)": "auto", "Animazione": "animation", "Live action": "live"}[self.content.get()]

    def analyze_src(self):
        src = self.src.get().strip()
        if not src or not Path(src).is_dir():
            messagebox.showerror("Cartella di origine", "Scegli una cartella di origine esistente.")
            return
        self.save_settings()
        import ciclo
        rec, mode = self.recursive.get(), self.content_mode()
        self.app.op.run("Analisi dell'origine", lambda pr: ciclo.analizza_origine(src, rec, mode, pr), self.app.after_analysis)

    def verify_dst(self):
        import ciclo
        dst = self.dst.get().strip()
        if not dst or not Path(dst).is_dir():
            messagebox.showerror("Cartella di destinazione", "La cartella di destinazione non esiste ancora: prima converti.")
            return
        an = ciclo.carica()
        if not same_path(an.get("src"), self.src.get().strip()):
            # analisi assente o di un'altra cartella: si rilegge prima l'origine (i file sono ancora gli originali)
            if not messagebox.askyesno("Analisi", "Per verificare serve l'analisi dell'origine attuale. La eseguo ora insieme alla verifica?"):
                return
            src, rec, mode = self.src.get().strip(), self.recursive.get(), self.content_mode()

            def both(pr):
                a = ciclo.analizza_origine(src, rec, mode, pr)
                return ciclo.verifica_destinazione(a, dst, read_json(STATE / "convert_status.json"), pr)
            self.app.op.run("Verifica della destinazione", both, self.app.after_verify)
            return
        self.app.op.run("Verifica della destinazione",
                        lambda pr: ciclo.verifica_destinazione(an, dst, read_json(STATE / "convert_status.json"), pr),
                        self.app.after_verify)

    def replace(self):
        import ciclo
        an = ciclo.carica()
        todo = ciclo.da_sostituire(an)
        if not (an.get("verify_ok") and todo and same_path(an.get("src"), self.src.get().strip())
                and same_path(an.get("dst"), self.dst.get().strip())):
            messagebox.showinfo("Sostituisci originali", "Si attiva dopo una verifica della destinazione senza errori.")
            return
        old = sum(f["size"] for f in todo)
        new = sum(f["out_size"] for f in todo)
        nas = an["src"].startswith("\\\\")
        msg = (f"Sostituisco {len(todo)} file in\n{an['src']}\n\n"
               f"Originali: {size(old)} → convertiti: {size(new)} (risparmio {size(old - new)}).\n\n"
               "Gli originali vanno nel Cestino"
               + (" di rete del NAS (@Recycle), se è attivo nella condivisione; altrimenti vengono eliminati definitivamente."
                  if nas else " di Windows.")
               + "\nI file convertiti prendono il loro posto e vengono tolti dalla cartella di destinazione.")
        if not messagebox.askyesno("Sostituisci originali", msg + "\n\nSostituisco i file?", icon="warning", default="no"):
            return
        self.app.op.run("Sostituzione", lambda pr: ciclo.sostituisci(an, pr), self.app.after_replace)

    def start(self):
        src, dst = Path(self.src.get().strip()), Path(self.dst.get().strip())
        if not self.src.get().strip() or not src.is_dir():
            messagebox.showerror("Cartella di origine", "Scegli una cartella di origine esistente.")
            return
        if not self.dst.get().strip():
            messagebox.showerror("Cartella di destinazione", "Scegli la cartella di destinazione.")
            return
        s, d = src.resolve(), dst.resolve()
        if s == d or s in d.parents:
            messagebox.showerror("Cartelle", "La destinazione non può essere la stessa cartella dell'origine o stare al suo interno.")
            return
        try:
            target, minsav = float(self.target.get().replace(",", ".")), float(self.minsav.get().replace(",", ".")) / 100
        except ValueError:
            messagebox.showerror("Opzioni", "Qualità e risparmio minimo devono essere numeri.")
            return
        self.save_settings()
        args = ["convert.py", "--src", str(s), "--dst", str(d), "--target", str(target), "--min-saving", str(minsav),
                "--efficient", {"Remux in MKV": "remux", "Copia così com'è": "copy", "Salta": "skip"}[self.efficient.get()],
                "--content", self.content_mode(), "--parallel", self.parallel.get()]
        if self.qsv.get():
            args.append("--qsv")
        if not self.recursive.get():
            args.append("--no-recursive")
        if not self.extras.get():
            args.append("--no-extras")
        if self.fullvmaf.get():
            args.append("--full-vmaf")
        start_job(self.NAME, args)

    def kill(self):
        if job_pid(self.NAME) and messagebox.askyesno("Interrompi", "Interrompo subito la conversione? I file in corso verranno rifatti al prossimo avvio."):
            kill_job(self.NAME)

    # ---------------------------------------------------------- refresh
    def _steps_state(self, st, an, running, busy):
        """Stato dei 4 passaggi e passaggio successivo per le cartelle scelte."""
        src, dst = self.src.get().strip(), self.dst.get().strip()
        a_ok = bool(an) and same_path(an.get("src"), src)
        conv_rel = bool(st) and same_path(st.get("src"), src) and same_path(st.get("dst"), dst)
        conv_done = (conv_rel and not running and st.get("state") in ("completato", "fermato", "interrotto")
                     and (not a_ok or (st.get("started") or 0) >= (an.get("scanned_at") or 0) - 5))
        ver = a_ok and an.get("verified_at") and same_path(an.get("dst"), dst) and conv_done
        files = an.get("files", []) if a_ok else []
        n_enc = sum(1 for f in files if f.get("category") == "da ricodificare")

        s = []
        s.append(("done", f"{len(files)} file, {n_enc} da ricodificare") if a_ok else ("todo", "legge i video e stima il risparmio"))
        if running and conv_rel:
            s.append(("running", f"in corso · {st.get('done_count', 0)} di {st.get('total', 0)}"))
        elif conv_done:
            err = sum(1 for f in st.get("files", []) if f.get("state") == "errore")
            s.append(("error", f"{err} errori") if err else ("done", "completata" if st.get("state") == "completato" else "fermata"))
        else:
            s.append(("todo", "da A a B, gli originali restano"))
        if ver:
            e = an.get("verify_errors", 0)
            s.append(("error", f"{e} errori") if e else ("done", f"{an.get('verify_ok_count', 0)} file ok"))
        else:
            s.append(("todo", "durata e leggibilità di ogni file"))
        todo = ciclo_da_sostituire(an) if ver else []
        if a_ok and an.get("replaced_at"):
            s.append(("done", f"{an.get('replaced_count', 0)} file sostituiti"))
        elif ver and an.get("verify_ok") and todo:
            s.append(("todo", f"{len(todo)} file pronti · originali nel Cestino"))
        else:
            s.append(("todo", "dopo una verifica senza errori"))

        if running or busy:
            nxt = None
        elif not a_ok and not conv_done:
            nxt = 0
        elif not conv_done:
            nxt = 1
        elif not ver:
            nxt = 2
        elif an.get("verify_ok") and todo:
            nxt = 3
        else:
            nxt = 0
        return s, nxt, bool(ver and an.get("verify_ok") and todo)

    def refresh(self, force_table=False):
        st = read_json(STATE / f"{self.NAME}_status.json")
        running = job_pid(self.NAME) is not None
        stopping = (STATE / f"{self.NAME}.stop").exists() and running
        busy = self.app.op.busy
        if running and st.get("src"):  # mostra le cartelle del lavoro in corso
            self.src.set(st["src"])
            self.dst.set(st.get("dst", ""))
        an = read_json(STATE / "analisi.json")

        steps, nxt, can_replace = self._steps_state(st, an, running, busy)
        for k, (state, text) in enumerate(steps):
            if k == nxt and state == "todo" and nxt != 3:
                state = "current"
            self.steps.set(k, state, text)
        self.next_step = nxt
        labels = {0: "Analizza origine", 1: "Avvia conversione", 2: "Verifica destinazione"}
        if nxt in labels:
            self.b_main.configure(text=labels[nxt], state="normal")
            if nxt == 0 and steps[0][0] == "done":
                self.b_main["text"] = "Analizza di nuovo"
        else:
            self.b_main.configure(text="Conversione in corso…" if running else ("Sostituzione pronta" if nxt == 3 else self.app.op.text or "Attendi…"),
                                  state="disabled")
        self.b_replace["state"] = "normal" if can_replace and not running and not busy else "disabled"
        if running != self._stop_shown:
            if running:
                self.b_stop.pack(side="left", padx=(8, 0), after=self.b_main)
                self.b_kill.pack(side="left", padx=(8, 0), after=self.b_stop)
            else:
                self.b_stop.pack_forget()
                self.b_kill.pack_forget()
            self._stop_shown = running
        self.b_stop["state"] = "disabled" if stopping else "normal"

        if busy:
            self.state_lbl["text"] = self.app.op.text
        elif not st:
            self.state_lbl["text"] = "Scegli le cartelle e premi «Analizza origine»."
        else:
            state = st.get("state", "")
            if state == "in corso" and not running:
                state = "interrotto"
            if stopping:
                state = "in chiusura (finisce i file in corso)"
            self.state_lbl["text"] = f"Conversione: {state}" + (f" · {st['message']}" if st.get("message") else "")

        files = st.get("files", [])
        curs = (st.get("currents") or ([st["current"]] if st.get("current") else [])) if running else []
        tb = st.get("total_bytes") or 0
        sizes = {f["name"]: f["size"] for f in files}
        done_b = (st.get("done_bytes") or 0) + sum(c.get("frac", 0) * sizes.get(c.get("name"), 0) for c in curs)
        self.overall.set(self.app.op.frac if busy else (done_b / tb if tb else 0), None if (busy or tb) else "")
        saved = st.get("saved_bytes") or 0
        done_size = sum(f["size"] for f in files if f.get("out_size"))
        if running:
            # la stima e' affidabile solo dopo qualche file: all'inizio la ricerca della qualita' la falsa
            t = f"resta {dur(st.get('eta'))}" if st.get("eta") and tb and done_b / tb >= 0.15 else "stima in corso…"
        elif st.get("finished") and st.get("started"):
            t = dur(st["finished"] - st["started"])
        else:
            t = "–"
        self.tiles.set(files=f"{st.get('done_count', 0)} / {st.get('total', 0)}" if st else "–",
                       orig=size(tb) if tb else "–",
                       saved=(size(saved) + (f"  ({saved / done_size:.0%})" if done_size else "")) if st else "–",
                       time=t, err=str(sum(1 for f in files if f.get("state") == "errore")) if st else "–")

        # code di lavoro affiancate in colonna, una per lavoratore (posizione stabile)
        names = st.get("workers") or [f"Coda {k + 1}" for k in range(st.get("parallel") or 1)]
        n = len(names) if running else 0
        if n != self._shown_workers:
            for k, w in enumerate(self.workers):
                if k < n:
                    w.grid(row=0, column=k, sticky="we", padx=(0 if k == 0 else 8, 0))
                    self.wframe.columnconfigure(k, weight=1, uniform="w")
                else:
                    w.grid_remove()
                    self.wframe.columnconfigure(k, weight=0, uniform="")
            if n == 0:  # senza code il riquadro non deve lasciare spazio vuoto
                self.wframe.configure(height=1)
            self._shown_workers = n
        by_slot = {c.get("slot", i): c for i, c in enumerate(curs)}
        for k in range(n):
            self.workers[k].set(f"{names[k]}", by_slot.get(k))

        counts = {key: 0 for key, _ in FILTERS}
        counts["attesa"] = 0
        rows = []
        flt = self.filter.get()
        for i, f in enumerate(files, 1):
            g = gruppo(f)
            counts[g] += 1
            counts["tutti"] += 1
            if flt != "tutti" and g != flt:
                continue
            enc = f"{f['encoder']} q{f['q']}" if f.get("encoder") and f.get("q") is not None else ""
            rows.append((str(i), (i, f["name"], esito(f), enc, size(f["size"]), size(f.get("out_size")),
                                  pct(f.get("out_size"), f.get("size")), f.get("detail", "")),
                         "errore" if g == "err" else f["state"] if f["state"] in ("in corso", "in attesa", "già presente") else
                         ("grigio" if g in ("remux", "altri") else "completato")))
        for key, (b, label) in self.chips.items():
            txt = f"{label}  {counts[key]}"
            if b["text"] != txt:
                b["text"] = txt
        self.table.update_rows(rows)
        if running and flt == "tutti":
            self.table.see_tag("in corso")


def ciclo_da_sostituire(an):
    import ciclo
    return ciclo.da_sostituire(an)


# ----------------------------------------------------------- scheda analisi
class AnalysisTab(ttk.Frame):
    def __init__(self, master, app):
        super().__init__(master, padding=(14, 12))
        self.app = app
        self.head = ttk.Label(self, text="", style="Section.TLabel")
        self.head.pack(anchor="w")
        self.sub = ttk.Label(self, text="", style="Muted.TLabel")
        self.sub.pack(anchor="w", pady=(2, 8))
        self.bar = TextBar(self)
        cols = ("#", "File", "Video", "Dimensione", "Analisi", "Risparmio stimato", "Verifica / esito", "Nuovo", "Risparmio")
        self.table = FileTable(self, cols, (44, 320, 160, 95, 130, 135, 200, 90, 90),
                               {c: "e" for c in ("#", "Dimensione", "Risparmio stimato", "Nuovo", "Risparmio")}, height=20)
        self.table.pack(fill="both", expand=True)
        self._mtime = None

    def refresh(self):
        if self.app.op.busy:
            if not self.bar.winfo_ismapped():
                self.bar.pack(fill="x", before=self.table, pady=(0, 6))
            self.bar.set(self.app.op.frac)
            self.sub["text"] = self.app.op.text
        elif self.bar.winfo_ismapped():
            self.bar.pack_forget()
        f = STATE / "analisi.json"
        mt = f.stat().st_mtime if f.exists() else None
        if mt == self._mtime and not self.app.op.busy:
            return
        self._mtime = mt
        an = read_json(f)
        if not an:
            self.head["text"] = "Nessuna analisi: scegli la cartella di origine e premi \"Analizza\"."
            return
        files = an.get("files", [])
        cats = {}
        for x in files:
            cats[x["category"]] = cats.get(x["category"], 0) + 1
        est = sum(x.get("est_saving") or 0 for x in files)
        self.head["text"] = (f"{an['src']} · {len(files)} video · {size(sum(x['size'] for x in files))} · "
                             f"risparmio stimato {size(est)}")
        parts = [f"letta il {time.strftime('%d/%m/%Y %H:%M', time.localtime(an['scanned_at']))}",
                 " · ".join(f"{k}: {v}" for k, v in sorted(cats.items()))]
        if an.get("verified_at"):
            parts.append(f"verifica di {an['dst']}: {an.get('verify_ok_count', 0)} ok, {an.get('verify_errors', 0)} errori")
        if an.get("replaced_at"):
            parts.append(f"sostituiti {an.get('replaced_count', 0)} file, errori {an.get('replace_errors', 0)}")
        if not self.app.op.busy:
            self.sub["text"] = " | ".join(parts)
        rows = []
        for i, x in enumerate(files, 1):
            chk = x.get("out_check", "")
            if chk.startswith("errore") or x["category"] == "errore lettura":
                tag = "errore"
            elif chk in ("ok", "sostituito"):
                tag = "ok"
            elif x["category"] == "da ricodificare":
                tag = "ricodificare"
            elif x["category"] in ("già a posto", "già ottimizzato"):
                tag = "grigio"
            else:
                tag = "neutro"
            video = f"{x['codec']} {x['res']} · {x['kbps']} kbps" if x.get("codec") else (x.get("error") or "")[:60]
            est_s = size(x["est_saving"]) if x.get("est_saving") else ""
            rows.append((str(i), (i, x["rel"], video, size(x["size"]), x["category"], est_s, chk,
                                  size(x.get("out_size")), pct(x.get("out_size"), x["size"])), tag))
        self.table.update_rows(rows)


# ----------------------------------------------------------- scheda archivio
CONFIG = ROOT / "config.json"
CONTENT_LABEL = {"animation": "Animazione", "live": "Live action"}


class PathDialog(tk.Toplevel):
    """Finestra per aggiungere o modificare un percorso dell'archivio."""

    def __init__(self, master, names, lib=None):
        super().__init__(master, background=C["bg"])
        self.title("Percorso dell'archivio")
        dark_titlebar(self, C["bg"] == THEMES["dark"]["bg"])
        self.transient(master)
        self.resizable(False, False)
        self.result = None
        lib = lib or {}
        f = ttk.Frame(self, padding=12)
        f.pack(fill="both")
        self.name = tk.StringVar(value=lib.get("name", ""))
        self.path = tk.StringVar(value=lib.get("path", ""))
        self.content = tk.StringVar(value=CONTENT_LABEL.get(lib.get("content", "live")))
        ttk.Label(f, text="Nome della libreria:").grid(row=0, column=0, sticky="w", pady=3)
        ttk.Combobox(f, textvariable=self.name, values=names, width=40).grid(row=0, column=1, columnspan=2, sticky="we", padx=6)
        ttk.Label(f, text="Cartella:").grid(row=1, column=0, sticky="w", pady=3)
        ttk.Entry(f, textvariable=self.path, width=60).grid(row=1, column=1, sticky="we", padx=6)
        ttk.Button(f, text="Sfoglia…", command=self.browse).grid(row=1, column=2)
        ttk.Label(f, text="Contenuto:").grid(row=2, column=0, sticky="w", pady=3)
        ttk.Combobox(f, textvariable=self.content, state="readonly", values=list(CONTENT_LABEL.values()),
                     width=18).grid(row=2, column=1, sticky="w", padx=6)
        ttk.Label(f, text="Il contenuto decide le stime: l'animazione si comprime molto di più.",
                  style="Muted.TLabel").grid(row=3, column=0, columnspan=3, sticky="w", pady=(2, 8))
        b = ttk.Frame(f)
        b.grid(row=4, column=0, columnspan=3, sticky="e")
        ttk.Button(b, text="OK", command=self.ok).pack(side="left", padx=4)
        ttk.Button(b, text="Annulla", command=self.destroy).pack(side="left")
        self.grab_set()

    def browse(self):
        d = filedialog.askdirectory(parent=self, initialdir=self.path.get() or None)
        if d:
            self.path.set(os.path.normpath(d))

    def ok(self):
        if not self.name.get().strip() or not self.path.get().strip():
            messagebox.showerror("Percorso", "Servono nome e cartella.", parent=self)
            return
        content = {v: k for k, v in CONTENT_LABEL.items()}[self.content.get()]
        self.result = {"name": self.name.get().strip(), "path": os.path.normpath(self.path.get().strip()), "content": content}
        self.destroy()


class ArchiveTab(ttk.Frame):
    NAME = "archivio"

    def __init__(self, master, app):
        super().__init__(master, padding=(14, 12))
        self.app = app
        self.pending = None      # motivo di un aggiornamento da avviare appena possibile
        self.info = {}           # percorso -> (raggiungibile, n file, byte), calcolato in background
        self._info_busy = False
        self._info_at = 0
        ttk.Label(self, text="Percorsi dell'archivio", style="Section.TLabel").pack(anchor="w")
        ttk.Label(self, text="Percorsi letti dalla scansione. Ogni modifica ai percorsi, o la sostituzione di file convertiti "
                             "dentro l'archivio, aggiorna da sola scansione, report HTML e lista SD.",
                  style="Muted.TLabel").pack(anchor="w", pady=(2, 8))
        box = ttk.Frame(self)
        box.pack(fill="x")
        cols = ("Libreria", "Percorso", "Contenuto", "Stato", "File in inventario", "Dimensione")
        self.paths = ttk.Treeview(box, columns=cols, show="headings", height=6, selectmode="browse")
        for c, w in zip(cols, (150, 420, 100, 130, 120, 100)):
            self.paths.heading(c, text=c)
            self.paths.column(c, width=w, stretch=c == "Percorso", anchor="e" if c in cols[4:] else "w")
        self.paths.pack(side="left", fill="both", expand=True)
        self.paths.bind("<Double-1>", lambda e: self.edit_path())
        pb = ttk.Frame(box)
        pb.pack(side="left", fill="y", padx=(8, 0))
        ttk.Button(pb, text="Aggiungi percorso…", command=self.add_path).pack(fill="x")
        ttk.Button(pb, text="Modifica…", command=self.edit_path).pack(fill="x", pady=4)
        ttk.Button(pb, text="Rimuovi", command=self.remove_path).pack(fill="x")

        bar = ttk.Frame(self)
        bar.pack(fill="x", pady=(8, 0))
        self.b_scan = ttk.Button(bar, text="↻ Aggiorna scansione e report", command=lambda: self.request_update("richiesto"))
        self.b_scan.pack(side="left")
        ttk.Button(bar, text="Apri report archivio", command=lambda: os.startfile(ROOT / "report.html")).pack(side="left", padx=6)
        ttk.Button(bar, text="Apri lista SD (Excel)", command=lambda: os.startfile(ROOT / "data" / "lista_SD.xlsx")).pack(side="left")
        ttk.Button(bar, text="Apri cartella del progetto", command=lambda: os.startfile(ROOT)).pack(side="right")
        self.report_lbl = ttk.Label(self, text="", style="Muted.TLabel")
        self.report_lbl.pack(anchor="w", pady=(6, 0))
        self.log = tk.Text(self, height=14, font=("Consolas", 9), state="disabled", background=C["card"],
                           foreground=C["text"], insertbackground=C["text"], relief="flat", borderwidth=0,
                           highlightthickness=1, highlightbackground=C["border"], highlightcolor=C["border"],
                           padx=8, pady=6)
        self.log.pack(fill="both", expand=True, pady=(6, 0))

    # --- configurazione
    @staticmethod
    def load_cfg():
        return settings.load_config()

    def save_libs(self, libs, reason):
        cfg = self.load_cfg()
        cfg["libraries"] = libs
        settings.save_config(cfg)
        self._info_at = 0
        self.request_update(reason)

    def check_path(self, new, libs, skip=None):
        p = Path(new["path"])
        for k, lib in enumerate(libs):
            if k == skip:
                continue
            q = Path(lib["path"])
            if same_path(p, q):
                return "Questo percorso è già nell'archivio."
            try:
                if q.resolve() in p.resolve().parents or p.resolve() in q.resolve().parents:
                    return f"Si sovrappone a «{lib['path']}»: i file verrebbero contati due volte."
            except OSError:
                pass
        if not p.is_dir() and not messagebox.askyesno("Percorso", f"{p} ora non è raggiungibile. Lo aggiungo comunque?"):
            return ""
        return None

    def add_path(self):
        libs = self.load_cfg()["libraries"]
        d = PathDialog(self, sorted({l["name"] for l in libs}))
        self.wait_window(d)
        if d.result:
            err = self.check_path(d.result, libs)
            if err:
                messagebox.showerror("Percorso", err)
            elif err is None:
                self.save_libs(libs + [d.result], f"aggiunto {d.result['path']}")

    def selected(self):
        sel = self.paths.selection()
        return int(sel[0]) if sel else None

    def edit_path(self):
        k = self.selected()
        if k is None:
            return
        libs = self.load_cfg()["libraries"]
        d = PathDialog(self, sorted({l["name"] for l in libs}), libs[k])
        self.wait_window(d)
        if d.result and d.result != libs[k]:
            err = self.check_path(d.result, libs, skip=k)
            if err:
                messagebox.showerror("Percorso", err)
            elif err is None:
                libs[k] = d.result
                self.save_libs(libs, f"modificato {d.result['path']}")

    def remove_path(self):
        k = self.selected()
        if k is None:
            return
        libs = self.load_cfg()["libraries"]
        if messagebox.askyesno("Rimuovi percorso", f"Tolgo dall'archivio\n{libs[k]['path']}?\n\nI file non vengono toccati: "
                                                   "escono solo dall'inventario, dal report e dalla lista SD."):
            removed = libs.pop(k)
            self.save_libs(libs, f"rimosso {removed['path']}")

    # --- aggiornamento
    def request_update(self, reason):
        """Avvia scansione + report + lista SD; se e' gia' in corso lo riavvia appena finisce."""
        if job_pid(self.NAME):
            self.pending = reason
            return
        self.pending = None
        p = start_job(self.NAME, ["aggiorna_archivio.py"])
        (STATE / "archivio_status.json").write_text(json.dumps({"pid": p, "reason": reason, "started": time.time()}),
                                                    encoding="utf-8")

    def covers(self, path):
        """Vero se path sta dentro uno dei percorsi dell'archivio."""
        for lib in self.load_cfg()["libraries"]:
            q = Path(lib["path"])
            try:
                if same_path(q, path) or q.resolve() in Path(path).resolve().parents:
                    return True
            except OSError:
                pass
        return False

    def _collect_info(self, libs):
        import sqlite3
        info = {}
        try:
            con = sqlite3.connect(ROOT / "data" / "inventory.db")
            counts = {r[0]: (r[1], r[2] or 0) for r in con.execute("SELECT root, COUNT(*), SUM(size) FROM files GROUP BY root")}
            con.close()
        except Exception:
            counts = {}
        for lib in libs:
            n, b = counts.get(lib["path"], (0, 0))
            info[lib["path"]] = (os.path.isdir(lib["path"]), n, b)
        self.info = info
        self._info_busy = False

    def refresh(self):
        running = job_pid(self.NAME) is not None
        if self.pending and not running:
            self.request_update(self.pending)
            running = True
        self.b_scan["state"] = "disabled" if running else "normal"
        libs = self.load_cfg()["libraries"]
        if not self._info_busy and time.time() - self._info_at > (5 if running else 60):
            self._info_busy, self._info_at = True, time.time()
            threading.Thread(target=self._collect_info, args=(libs,), daemon=True).start()
        sel = self.paths.selection()
        want = []
        for k, lib in enumerate(libs):
            ok, n, b = self.info.get(lib["path"], (None, None, None))
            stato = "verifica…" if ok is None else ("raggiungibile" if ok else "non raggiungibile")
            want.append((str(k), (lib["name"], lib["path"], CONTENT_LABEL.get(lib.get("content"), lib.get("content")),
                                  stato, "" if n is None else f"{n:,}".replace(",", "."), size(b) if b else "")))
        have = self.paths.get_children()
        if list(have) != [w[0] for w in want]:
            self.paths.delete(*have)
            for iid, vals in want:
                self.paths.insert("", "end", iid=iid, values=vals)
            if sel and sel[0] in self.paths.get_children():
                self.paths.selection_set(sel)
        else:
            for iid, vals in want:
                if tuple(self.paths.item(iid, "values")) != tuple(str(v) for v in vals):
                    self.paths.item(iid, values=vals)

        rep = ROOT / "report.html"
        st = read_json(STATE / "archivio_status.json")
        txt = f"Report HTML aggiornato il {time.strftime('%d/%m/%Y %H:%M', time.localtime(rep.stat().st_mtime))}" \
            if rep.exists() else "Report HTML non ancora creato"
        if running:
            txt += f" · aggiornamento in corso ({st.get('reason', '')})"
        elif CONFIG.stat().st_mtime > (rep.stat().st_mtime if rep.exists() else 0):
            txt += " · i percorsi sono cambiati dopo l'ultimo report"
        if self.pending:
            txt += f" · in coda un nuovo aggiornamento ({self.pending})"
        self.report_lbl["text"] = txt
        text = tail(STATE / "archivio.out", 25)
        self.log.configure(state="normal")
        self.log.delete("1.0", "end")
        self.log.insert("end", text or "Nessun aggiornamento eseguito da questa finestra.")
        self.log.configure(state="disabled")


# ----------------------------------------------------------- scheda registro
class LogTab(ttk.Frame):
    def __init__(self, master):
        super().__init__(master, padding=(14, 12))
        import registro
        self.reg = registro
        top = ttk.Frame(self)
        top.pack(fill="x")
        self.sub = ttk.Label(top, text="", style="Muted.TLabel")
        self.sub.pack(side="left", anchor="w")
        ttk.Button(top, text="Apri in Excel", command=self.open_file).pack(side="right")
        self.tile_row = Tiles(self, (("conv", "File convertiti"), ("saved", "Spazio risparmiato"),
                                     ("freed", "Liberato nell'archivio"), ("time", "Tempo di conversione"), ("err", "Errori")))
        self.tile_row.pack(fill="x", pady=(8, 10))
        self.tiles = self.tile_row.vals
        cols = ("Data e ora", "File", "Operazione", "Esito", "Encoder", "Originale", "Nuovo", "Risparmio", "Tempo")
        self.table = FileTable(self, cols, (140, 380, 180, 95, 110, 90, 90, 90, 90),
                               {c: "e" for c in ("Originale", "Nuovo", "Risparmio", "Tempo")}, height=20)
        self.table.pack(fill="both", expand=True)
        self._mtime = -1  # forza il primo disegno anche quando il registro non esiste ancora

    def open_file(self):
        if self.reg.FILE.exists():
            os.startfile(self.reg.FILE)
        else:
            messagebox.showinfo("Registro", "Il registro si crea con la prima conversione.")

    def refresh(self):
        f = self.reg.FILE
        mt = f.stat().st_mtime if f.exists() else None
        if mt == self._mtime:
            return
        self._mtime = mt
        rows = self.reg.leggi()
        num = self.reg.num
        conv = [r for r in rows if r["Operazione"] != "sostituzione nell'archivio" and r["Esito"] == "completato"]
        repl = [r for r in rows if r["Operazione"] == "sostituzione nell'archivio" and r["Esito"] == "sostituito"]
        saved = sum(num(r["Risparmiato (MB)"]) for r in conv) * 2**20
        freed = sum(num(r["Risparmiato (MB)"]) for r in repl) * 2**20
        secs = sum(num(r["Tempo impiegato (s)"]) for r in rows if r["Operazione"] != "sostituzione nell'archivio")
        orig = sum(num(r["Originale (MB)"]) for r in conv) * 2**20
        self.tiles["conv"]["text"] = f"{len(conv):,}".replace(",", ".")
        self.tiles["saved"]["text"] = f"{size(saved)}" + (f" ({saved / orig:.0%})" if orig else "")
        self.tiles["freed"]["text"] = size(freed) or "0 MB"
        self.tiles["time"]["text"] = dur(secs) if secs else "–"
        self.tiles["err"]["text"] = str(sum(1 for r in rows if r["Esito"] == "errore"))
        first = rows[0]["Data e ora"][:10] if rows else ""
        self.sub["text"] = (f"{f.name} · {len(rows)} righe dal {first}. Il tempo è quello di lavoro di ogni file: "
                            "con più code in parallelo la durata reale è minore.") if rows else \
            "Nessuna conversione registrata: il registro si crea con la prima conversione."
        out = []
        for i, r in enumerate(reversed(rows)):
            o, n = num(r["Originale (MB)"]) * 2**20, num(r["Nuovo (MB)"]) * 2**20
            tag = "errore" if r["Esito"] == "errore" else ("ok" if r["Operazione"] == "sostituzione nell'archivio" else "neutro")
            out.append((str(i), (r["Data e ora"], Path(r["File di origine"]).name, r["Operazione"], r["Esito"], r["Encoder"],
                                 size(o) if o else "", size(n) if n else "", pct(n, o), dur(num(r["Tempo impiegato (s)"]))), tag))
        self.table.update_rows(out)


# --------------------------------------------------------- monitor risorse
class _FILETIME(ctypes.Structure):
    _fields_ = [("lo", ctypes.c_ulong), ("hi", ctypes.c_ulong)]


class _MEMSTATUS(ctypes.Structure):
    _fields_ = [("dwLength", ctypes.c_ulong), ("dwMemoryLoad", ctypes.c_ulong)] + \
               [(n, ctypes.c_ulonglong) for n in ("tp", "ap", "tpf", "apf", "tv", "av", "aev")]


class SysMonitor:
    """CPU e RAM dalle API di Windows; GPU NVIDIA da un nvidia-smi sempre aperto (una riga ogni 2 s)."""

    FIELDS = "utilization.gpu,utilization.encoder,utilization.decoder,memory.used,memory.total,temperature.gpu,power.draw,name"

    def __init__(self, interval_ms=2000):
        self.interval_ms = interval_ms
        self._prev = self._times()
        self.gpu = None
        self._proc = None
        threading.Thread(target=self._gpu_loop, daemon=True).start()

    @staticmethod
    def _times():
        idle, kern, user = _FILETIME(), _FILETIME(), _FILETIME()
        ctypes.windll.kernel32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kern), ctypes.byref(user))
        f = lambda t: (t.hi << 32) | t.lo
        return f(idle), f(kern), f(user)

    def cpu_percent(self):
        cur = self._times()
        di, dk, du = (c - p for c, p in zip(cur, self._prev))
        self._prev = cur
        total = dk + du  # il tempo kernel include quello idle
        return max(0.0, min(100.0, 100.0 * (total - di) / total)) if total else 0.0

    @staticmethod
    def ram_percent():
        m = _MEMSTATUS()
        m.dwLength = ctypes.sizeof(m)
        ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(m))
        return m.dwMemoryLoad

    def _gpu_loop(self):
        while True:
            try:
                self._proc = subprocess.Popen(
                    ["nvidia-smi", f"--query-gpu={self.FIELDS}", "--format=csv,noheader,nounits", f"-lms={self.interval_ms}"],
                    stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, creationflags=NOWIN)
                for line in self._proc.stdout:
                    p = [x.strip() for x in line.split(",")]
                    if len(p) >= 8:
                        num = lambda s: float(s) if s.replace(".", "", 1).isdigit() else None
                        self.gpu = {"util": num(p[0]), "enc": num(p[1]), "dec": num(p[2]), "mem": num(p[3]),
                                    "mem_tot": num(p[4]), "temp": num(p[5]), "power": num(p[6]), "name": p[7]}
            except OSError:
                self.gpu = {"error": "nvidia-smi non disponibile"}
                return
            time.sleep(5)  # nvidia-smi terminato: si riavvia

    def close(self):
        if self._proc:
            self._proc.kill()


class ResourceBar(ttk.Frame):
    """Barra in fondo alla finestra con l'uso di CPU, RAM e GPU."""

    def __init__(self, master, monitor):
        super().__init__(master, padding=(14, 6))
        self.mon = monitor
        self.meters = {}
        for key, label in (("cpu", "CPU"), ("ram", "RAM"), ("gpu", "GPU"), ("enc", "NVENC"), ("dec", "NVDEC")):
            f = ttk.Frame(self)
            f.pack(side="left", padx=(0, 18))
            ttk.Label(f, text=label, style="Muted.TLabel").pack(side="left")
            bar = ttk.Progressbar(f, length=90, maximum=100)
            bar.pack(side="left", padx=6)
            val = ttk.Label(f, text="–", width=5)
            val.pack(side="left")
            self.meters[key] = (bar, val)
        self.extra = ttk.Label(self, text="", style="Muted.TLabel")
        self.extra.pack(side="left")

    def update_values(self):
        vals = {"cpu": self.mon.cpu_percent(), "ram": self.mon.ram_percent()}
        g = self.mon.gpu or {}
        vals.update(gpu=g.get("util"), enc=g.get("enc"), dec=g.get("dec"))
        for k, (bar, lbl) in self.meters.items():
            v = vals.get(k)
            bar["value"] = v or 0
            lbl["text"] = f"{v:.0f}%" if v is not None else "–"
        if g.get("error"):
            self.extra["text"] = g["error"]
        elif g:
            mem = f"VRAM {g['mem'] / 1024:.1f}/{g['mem_tot'] / 1024:.0f} GB" if g.get("mem") and g.get("mem_tot") else ""
            parts = [mem, f"{g['temp']:.0f} °C" if g.get("temp") else "", f"{g['power']:.0f} W" if g.get("power") else ""]
            self.extra["text"] = " · ".join(p for p in parts if p).replace(".", ",")


# ------------------------------------------------------------------- main
class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title(f"VideoOptimizer {VERSION}")
        self.geometry("1280x820")
        self.minsize(1000, 620)
        setup_style(self)
        settings = read_json(SETTINGS)
        self.op = Operation()
        self.monitor = SysMonitor(2000)
        self.resbar = ResourceBar(self, self.monitor)
        self.resbar.pack(side="bottom", fill="x")
        ttk.Separator(self).pack(side="bottom", fill="x")
        self.nb = ttk.Notebook(self)
        self.nb.pack(fill="both", expand=True, padx=6, pady=(6, 0))
        # tema: segue Windows finche' l'utente non sceglie; la scelta resta salvata
        self.theme = settings.get("theme") or system_theme()
        self.b_theme = ttk.Button(self, style="Theme.TButton", command=self.toggle_theme, takefocus=True)
        self.b_theme.place(relx=1.0, x=-14, y=12, anchor="ne")  # angolo libero a destra delle schede
        self.bind_all("<Control-Shift-L>", lambda e: self.toggle_theme())
        self.convert = ConvertTab(self.nb, self, settings)
        self.analysis = AnalysisTab(self.nb, self)
        self.archive = ArchiveTab(self.nb, self)
        self.log = LogTab(self.nb)
        self.tabs = [self.convert, self.analysis, self.log, self.archive]
        for t, name in zip(self.tabs, ("Converti", "Analisi", "Registro", "Archivio")):
            self.nb.add(t, text=name)
        self.b_theme.lift()
        self.set_theme(self.theme, save=False)
        if "--tab" in sys.argv:  # es. --tab 1 apre direttamente "Analisi"
            self.nb.select(int(sys.argv[sys.argv.index("--tab") + 1]))
        self.after(100, self.tick)
        self.after(500, self.tick_resources)
        self.protocol("WM_DELETE_WINDOW", self.on_close)

    # --- tema chiaro / scuro
    def set_theme(self, name, save=True):
        self.theme = name
        apply_theme(self, name)
        # l'icona mostra il tema a cui si passa, il testo lo dice: mai solo un simbolo
        self.b_theme.configure(text="☀  Tema chiaro" if name == "dark" else "☾  Tema scuro")
        if save:
            self.convert.settings["theme"] = name
            self.convert.save_settings()

    def toggle_theme(self):
        self.set_theme("light" if self.theme == "dark" else "dark")

    # --- esiti delle operazioni in thread
    def after_analysis(self, an, err):
        if err:
            messagebox.showerror("Analisi", f"Analisi non riuscita:\n{err}")
            return
        self.nb.select(self.analysis)

    def after_verify(self, an, err):
        if err:
            messagebox.showerror("Verifica", f"Verifica non riuscita:\n{err}")
            return
        self.nb.select(self.analysis)
        if an.get("verify_errors"):
            messagebox.showwarning("Verifica", f"{an['verify_errors']} file con errori: la sostituzione degli originali resta "
                                               "disattivata finché non vengono risolti (vedi scheda Analisi).")

    def after_replace(self, an, err):
        if err:
            messagebox.showerror("Sostituzione", f"Sostituzione interrotta:\n{err}")
            return
        msg = f"Sostituiti {an.get('replaced_count', 0)} file."
        if an.get("replace_errors"):
            msg += f"\n{an['replace_errors']} file non sostituiti: vedi la scheda Analisi."
        if an.get("replaced_count") and self.archive.covers(an["src"]):
            self.archive.request_update(f"file sostituiti in {an['src']}")
            msg += "\nLa cartella fa parte dell'archivio: scansione e report HTML si aggiornano da soli."
        messagebox.showinfo("Sostituzione", msg + "\n\nOra rileggo la cartella di origine per controllare il risultato.")
        self.convert.analyze_src()

    def tick_resources(self):
        try:
            self.resbar.update_values()
        except Exception as e:
            print("risorse:", e)
        self.after(2000, self.tick_resources)

    def on_close(self):
        if self.op.busy and not messagebox.askyesno("Operazione in corso", f"È in corso: {self.op.name}. Chiudendo si interrompe. Chiudo?"):
            return
        self.monitor.close()  # la conversione continua: si chiude solo la finestra
        self.destroy()

    def tick(self):
        self.op.poll()
        for t in self.tabs:
            try:
                t.refresh()
            except Exception as e:  # una lettura a meta' non deve bloccare la finestra
                print("refresh:", e)
        self.after(POLL_MS, self.tick)


if __name__ == "__main__":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(1)  # testo nitido sugli schermi ad alta risoluzione
    except Exception:
        pass
    App().mainloop()
