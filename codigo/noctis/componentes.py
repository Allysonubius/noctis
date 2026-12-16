"""Componentes visuais usados pelas telas."""
import base64
import tkinter as tk

import cv2

from . import nativo as N
from .tema import COR, FONTE


def imagem_tk(img_bgr, max_w, max_h, max_zoom=8):
    """numpy BGR -> tk.PhotoImage ajustada à caixa (pixels nítidos ao ampliar)."""
    h, w = img_bgr.shape[:2]
    esc = min(max_w / w, max_h / h, max_zoom)
    nw, nh = max(1, round(w * esc)), max(1, round(h * esc))
    img = cv2.resize(img_bgr, (nw, nh), interpolation=cv2.INTER_NEAREST if esc > 1 else cv2.INTER_AREA)
    ok, png = cv2.imencode(".png", img)
    return tk.PhotoImage(data=base64.b64encode(png.tobytes()))


class CartaoFluxo(tk.Frame):
    """Um fluxo ao vivo: prioridade, nome, estado e o quanto o gatilho se parece com a tela."""

    def __init__(self, dono):
        super().__init__(dono, bg=COR["painel"], padx=12, pady=7)
        self.columnconfigure(1, weight=1)
        self.ordem = tk.Label(self, bg=COR["painel"], fg=COR["suave"], font=(FONTE, 9))
        self.nome = tk.Label(self, bg=COR["painel"], fg=COR["texto"], font=(FONTE, 10, "bold"))
        self.estado = tk.Label(self, bg=COR["painel"], fg=COR["suave"], font=(FONTE, 9))
        self.gatilho = tk.Label(self, bg=COR["painel"], fg=COR["suave"], font=(FONTE, 8), width=14, anchor="e")
        self.barra = tk.Canvas(self, width=10, height=3, bg=COR["campo"], highlightthickness=0)
        self.faixa = self.barra.create_rectangle(0, 0, 0, 3, width=0, fill=COR["apagado"])
        self.ordem.grid(row=0, column=0, padx=(0, 8))
        self.nome.grid(row=0, column=1, sticky="w")
        self.estado.grid(row=0, column=2, sticky="e")
        self.barra.grid(row=1, column=0, columnspan=2, sticky="ew", pady=(5, 0))
        self.gatilho.grid(row=1, column=2, sticky="e", padx=(8, 0), pady=(5, 0))
        self.barra.bind("<Configure>", lambda e: self._desenhar())
        self._dados, self._valor, self._cor = None, 0, COR["apagado"]

    def mostrar(self, ordem, nome, gatilho, estado):
        """gatilho: '● 97%' (visível), '○ 40%' (não visível), 'periódico' ou '—'."""
        if self._dados == (ordem, nome, gatilho, estado):
            return
        self._dados = (ordem, nome, gatilho, estado)
        visivel = gatilho.startswith("●")
        numero = gatilho[1:].strip().rstrip("%")
        self._valor = min(100, int(numero)) if numero.isdigit() else 0
        self._cor = COR["luar"] if visivel else COR["apagado"]
        cor = (COR["luar"] if estado in ("executando", "pronto") or estado.startswith(("confirmando", "boss", "atualizando"))
               else COR["ok"] if estado in ("ok", "aguardando", "na base, seguro")
               else COR["aviso"] if estado in ("sem imagem boa", "jogo fora de foco", "tela sem menu") else COR["suave"])
        self.ordem.configure(text=str(ordem))
        self.nome.configure(text=nome, fg=COR["suave"] if estado == "desligado" else COR["texto"])
        self.estado.configure(text=estado, fg=cor)
        self.gatilho.configure(text=f"semelhança {self._valor}%" if numero.isdigit() else gatilho)
        self._desenhar()

    def _desenhar(self):
        self.barra.coords(self.faixa, 0, 0, self.barra.winfo_width() * self._valor / 100, 3)
        self.barra.itemconfigure(self.faixa, fill=self._cor)


class SeletorArea(tk.Toplevel):
    """Tela congelada para marcar a área de busca: arraste e solte; Esc cancela."""

    def __init__(self, dono):
        super().__init__(dono)
        self.resultado = None
        vx, vy, vw, vh = N.tela_virtual()
        self.vx, self.vy = vx, vy
        self.foto = imagem_tk(N.capturar(vx, vy, vw, vh), vw, vh, 1)
        self.overrideredirect(True)
        self.attributes("-topmost", True)
        self.geometry(f"{vw}x{vh}+{vx}+{vy}")
        self.cv = tk.Canvas(self, width=vw, height=vh, highlightthickness=0, cursor="cross")
        self.cv.pack()
        self.cv.create_image(0, 0, image=self.foto, anchor="nw")
        self.cv.create_rectangle(10, 10, 360, 40, fill=COR["fundo"], outline=COR["luar"])
        self.cv.create_text(22, 25, anchor="w", fill=COR["texto"], font=(FONTE, 10),
                            text="Arraste para marcar a área de busca. Esc cancela.")
        self.ret = None
        self.ini = (0, 0)
        self.cv.bind("<ButtonPress-1>", self._ini)
        self.cv.bind("<B1-Motion>", self._mov)
        self.cv.bind("<ButtonRelease-1>", self._fim)
        self.bind("<Escape>", lambda e: self.destroy())
        self.focus_force()
        self.grab_set()

    def _ini(self, e):
        self.ini = (e.x, e.y)
        if self.ret:
            self.cv.delete(self.ret)
        self.ret = self.cv.create_rectangle(e.x, e.y, e.x, e.y, outline=COR["luar"], width=2)

    def _mov(self, e):
        if self.ret:
            self.cv.coords(self.ret, *self.ini, e.x, e.y)

    def _fim(self, e):
        x1, y1 = min(self.ini[0], e.x), min(self.ini[1], e.y)
        x2, y2 = max(self.ini[0], e.x), max(self.ini[1], e.y)
        if x2 - x1 >= 3 and y2 - y1 >= 3:
            self.resultado = (x1 + self.vx, y1 + self.vy, x2 - x1, y2 - y1)
            self.destroy()
