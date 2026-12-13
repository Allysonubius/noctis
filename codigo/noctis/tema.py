"""Tema do Noctis: noite azul-escura com destaque de luar."""
import ctypes as C
import ctypes.wintypes as W
import tkinter as tk
import tkinter.font as tkfont
from tkinter import ttk

COR = {
    "fundo": "#0f1420",
    "painel": "#171e2e",
    "campo": "#1f283b",
    "campo_claro": "#2a3550",
    "borda": "#2c3751",
    "texto": "#e6eaf4",
    "suave": "#97a2bb",
    "apagado": "#5d6881",
    "luar": "#ecd08a",          # destaque: ligado, executando, ação principal
    "luar_claro": "#f7e2ab",
    "sobre_luar": "#201a08",
    "ok": "#7fd6a4",
    "aviso": "#f2b15c",
    "erro": "#f27983",
    "acao": "#9dc1f5",
    "console": "#0a0e17",
}
FONTE = "Segoe UI"


def _colorref(hexa):
    r, g, b = int(hexa[1:3], 16), int(hexa[3:5], 16), int(hexa[5:7], 16)
    return W.DWORD(r | (g << 8) | (b << 16))


def barra_titulo_escura(hwnd):
    """Windows 10/11: barra de título escura; no 11 também cor da barra, do texto e da borda."""
    try:
        dwm = C.WinDLL("dwmapi")
        um = C.c_int(1)
        dwm.DwmSetWindowAttribute(C.c_void_p(hwnd), 20, C.byref(um), C.sizeof(um))         # modo escuro
        for attr, cor in ((35, COR["fundo"]), (36, COR["texto"]), (34, COR["borda"])):    # legenda, texto, borda
            v = _colorref(cor)
            dwm.DwmSetWindowAttribute(C.c_void_p(hwnd), attr, C.byref(v), C.sizeof(v))
    except Exception:
        pass


def _caixa(raiz, marcada, t=13):
    """Quadrado do checkbutton; a imagem tem 5 px de folga à direita para o texto."""
    img = tk.PhotoImage(master=raiz, width=t + 5, height=t)
    img.put(COR["fundo"], to=(0, 0, t + 5, t))
    img.put(COR["luar"] if marcada else COR["apagado"], to=(0, 0, t, t))
    if marcada:
        for x, y in ((2, 6), (3, 7), (4, 8), (5, 9), (6, 8), (7, 7), (8, 6), (9, 5), (10, 4)):
            img.put(COR["sobre_luar"], to=(x, y - 1, x + 1, y + 1))
    else:
        img.put(COR["campo"], to=(1, 1, t - 1, t - 1))
    return img


def aplicar(raiz):
    c = COR
    s = ttk.Style(raiz)
    s.theme_use("clam")                       # o tema "clam" aceita todas as cores
    raiz.configure(bg=c["fundo"])
    for nome in ("TkDefaultFont", "TkTextFont", "TkMenuFont", "TkHeadingFont", "TkCaptionFont"):
        tkfont.nametofont(nome).configure(family=FONTE, size=9, weight="normal")
    linha = tkfont.nametofont("TkDefaultFont").metrics("linespace")

    s.configure(".", background=c["fundo"], foreground=c["texto"], fieldbackground=c["campo"],
                bordercolor=c["borda"], lightcolor=c["fundo"], darkcolor=c["fundo"], troughcolor=c["fundo"],
                focuscolor=c["luar"], selectbackground=c["campo_claro"], selectforeground=c["texto"],
                insertcolor=c["texto"], arrowcolor=c["suave"])
    s.configure("Suave.TLabel", foreground=c["suave"])
    s.configure("Titulo.TLabel", font=(FONTE, 9, "bold"))

    # botões lisos: comum e principal (luar)
    for estilo, fundo, texto, sobre in (("TButton", c["campo"], c["texto"], c["campo_claro"]),
                                        ("Principal.TButton", c["luar"], c["sobre_luar"], c["luar_claro"])):
        s.configure(estilo, background=fundo, foreground=texto, bordercolor=fundo, lightcolor=fundo,
                    darkcolor=fundo, focuscolor=c["apagado"], padding=(8, 3), relief="flat", width=-1)
        s.map(estilo, background=[("pressed", sobre), ("active", sobre)],
              bordercolor=[("focus", c["apagado"]), ("active", sobre)],
              lightcolor=[("active", sobre)], darkcolor=[("active", sobre)],
              foreground=[("disabled", c["apagado"])])
    s.configure("Principal.TButton", font=(FONTE, 9, "bold"))

    # caixa de marcar com ✓ (a do "clam" usa um X, que parece "desligado")
    raiz.img_caixas = vazia, marcada = _caixa(raiz, False), _caixa(raiz, True)      # a raiz guarda a referência
    s.element_create("Noctis.caixa", "image", vazia, ("selected", marcada), border=0, sticky="")
    s.layout("TCheckbutton", [("Checkbutton.padding", {"sticky": "nswe", "children": [
        ("Noctis.caixa", {"side": "left", "sticky": ""}),
        ("Checkbutton.focus", {"side": "left", "sticky": "w", "children": [
            ("Checkbutton.label", {"sticky": "nswe"})]})]})])
    s.configure("TCheckbutton", focuscolor=c["fundo"], padding=(0, 2))
    s.map("TCheckbutton", background=[("active", c["fundo"])], focuscolor=[("focus", c["apagado"])])

    for estilo in ("TEntry", "TSpinbox", "TCombobox"):
        s.configure(estilo, fieldbackground=c["campo"], foreground=c["texto"], bordercolor=c["borda"],
                    lightcolor=c["campo"], darkcolor=c["campo"], background=c["campo"],
                    arrowcolor=c["suave"], insertcolor=c["texto"], padding=(5, 2))
        s.map(estilo, bordercolor=[("focus", c["luar"])], lightcolor=[("focus", c["campo"])])
    s.map("TCombobox",
          fieldbackground=[("readonly", c["campo"])], foreground=[("readonly", c["texto"])],
          selectbackground=[("readonly", c["campo"])], selectforeground=[("readonly", c["texto"])],
          background=[("active", c["campo_claro"])])

    s.configure("TNotebook", background=c["fundo"], bordercolor=c["fundo"], lightcolor=c["fundo"],
                darkcolor=c["fundo"], tabmargins=(8, 0, 8, 0), padding=0)
    s.configure("TNotebook.Tab", background=c["fundo"], foreground=c["suave"], bordercolor=c["fundo"],
                lightcolor=c["fundo"], darkcolor=c["fundo"], padding=(12, 5), font=(FONTE, 9))
    s.map("TNotebook.Tab",
          background=[("selected", c["campo"]), ("active", c["painel"])],
          foreground=[("selected", c["luar"]), ("active", c["texto"])],
          bordercolor=[("selected", c["campo"])], lightcolor=[("selected", c["campo"])],
          darkcolor=[("selected", c["campo"])], padding=[("selected", (12, 5))],
          expand=[("selected", (0, 0, 0, 0))])

    s.configure("Treeview", background=c["painel"], fieldbackground=c["painel"], foreground=c["texto"],
                bordercolor=c["borda"], lightcolor=c["painel"], darkcolor=c["painel"], rowheight=linha + 5)
    s.map("Treeview", background=[("selected", c["campo_claro"])], foreground=[("selected", c["texto"])])

    for orient in ("Vertical", "Horizontal"):
        s.configure(f"{orient}.TScrollbar", background=c["campo_claro"], troughcolor=c["console"],
                    bordercolor=c["console"], lightcolor=c["campo_claro"], darkcolor=c["campo_claro"],
                    arrowcolor=c["suave"], arrowsize=11)
        s.map(f"{orient}.TScrollbar", background=[("disabled", c["console"]), ("active", c["apagado"])],
              lightcolor=[("disabled", c["console"])], darkcolor=[("disabled", c["console"])],
              arrowcolor=[("disabled", c["console"])])

    # widgets clássicos do Tk (diálogos de texto, menus, lista do combobox)
    for chave, valor in (("*Background", c["fundo"]), ("*Foreground", c["texto"]),
                         ("*Entry.Background", c["campo"]), ("*Entry.insertBackground", c["texto"]),
                         ("*selectBackground", c["campo_claro"]), ("*selectForeground", c["texto"]),
                         ("*activeBackground", c["campo_claro"]), ("*activeForeground", c["texto"]),
                         ("*Button.Background", c["campo"]), ("*highlightBackground", c["fundo"]),
                         ("*Menu.Background", c["painel"]),
                         ("*TCombobox*Listbox.background", c["campo"]),
                         ("*TCombobox*Listbox.foreground", c["texto"]),
                         ("*TCombobox*Listbox.selectBackground", c["campo_claro"]),
                         ("*TCombobox*Listbox.selectForeground", c["texto"])):
        raiz.option_add(chave, valor)
