"""Reconhecimento de imagem com OpenCV."""
import os
import threading

import cv2
import numpy as np


class Resultado:
    __slots__ = ("achou", "x", "y", "score", "escala", "nome")

    def __init__(self, achou=False, x=0, y=0, score=0.0, escala=1.0):
        self.achou, self.x, self.y, self.score, self.escala = achou, x, y, score, escala
        self.nome = ""

    @property
    def pct(self):
        return f"{round(self.score * 100)}%"


ESCALAS = (1.0, 0.9, 1.1, 0.8, 1.2, 0.75, 1.25)


def ler_imagem(caminho):
    """Lê imagem (aceita caminhos com acentos)."""
    return cv2.imdecode(np.fromfile(caminho, np.uint8), cv2.IMREAD_COLOR)


def salvar_png(img, caminho):
    ok, dados = cv2.imencode(".png", img)
    if ok:
        dados.tofile(caminho)
    return ok


def avaliar_imagem(img):
    """Imagens minúsculas ou lisas (ex.: uma barrinha 36x4) casam com qualquer coisa: avisa."""
    h, w = img.shape[:2]
    if h < 8 or w < 8 or w * h < 300:
        return f"pequena demais ({w}x{h}); recorte o item inteiro"
    if float(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY).std()) < 12:
        return "quase sem detalhe; inclua o desenho/texto inteiro"
    return None



def tom(img):
    """Cor predominante das partes claras, sem depender do brilho: proporção de azul, verde e vermelho."""
    claras = img[img.max(axis=2) > 90]
    if len(claras) < 10:
        claras = img.reshape(-1, 3)
    media = claras.astype(np.float64).mean(axis=0)
    return media / max(1.0, media.sum())


class Buscador:
    """Correlação normalizada (TM_CCOEFF_NORMED): tolera fundo mudando, brilho e escala."""

    def __init__(self, pasta):
        self.pasta = pasta
        self._cache = {}
        self._escala = {}
        self._global = None       # escala da interface aprendida com qualquer imagem encontrada
        self._ult_cinza = None
        self._trava = threading.Lock()

    def qualidade(self, nome):
        """None se a imagem é boa para reconhecer; senão um aviso (pequena ou lisa demais)."""
        if not nome or nome.startswith("#"):
            return None
        tpl = self._modelo(nome)
        return avaliar_imagem(tpl) if tpl is not None else None

    def existe(self, nome):
        return bool(nome) and (nome.startswith("#") or os.path.isfile(os.path.join(self.pasta, nome)))

    def esquecer(self, nome=None):
        with self._trava:
            if nome is None:
                self._escala.clear()
                self._global = None
            else:
                self._cache.pop(nome.lower(), None)
                self._escala.pop(nome.lower(), None)

    def _modelo(self, nome):
        arq = os.path.join(self.pasta, nome)
        if not os.path.isfile(arq):
            return None
        data = os.path.getmtime(arq)
        k = nome.lower()
        with self._trava:
            c = self._cache.get(k)
            if c and c[0] == data:
                return c[1]
            img = ler_imagem(arq)
            if img is None:
                return None
            self._cache[k] = (data, img)
            self._escala.pop(k, None)
            return img

    def procurar(self, quadro, nome, ox, oy, limiar, varias_escalas):
        """quadro: BGR da área de busca; (ox, oy): posição dele na tela."""
        if not nome or quadro is None or quadro.size == 0:
            return Resultado()
        if nome.startswith("#"):
            return self._cor(quadro, nome, ox, oy, limiar)
        tpl = self._modelo(nome)
        if tpl is None:
            return Resultado()
        k = nome.lower()
        with self._trava:
            g = self._global
            if k in self._escala:
                escalas = (self._escala[k],)
            elif not varias_escalas:
                escalas = (1.0,)
            elif g is not None:
                # a interface do jogo tem uma escala só: a que deu certo numa imagem vale para as outras
                escalas = (g,) if g == 1.0 else (g, 1.0)
            elif min(tpl.shape[:2]) < 16:
                escalas = (1.0,)          # imagens minúsculas (ex.: bandeira 8x10) não se beneficiam de escalas
            else:
                escalas = ESCALAS

        # busca em tons de cinza (~3x mais rápida) e confirma a COR só no ponto encontrado
        cinza = self._cinza(quadro)
        melhor = Resultado()
        meio = [None]
        for s in escalas:
            w, h = max(1, round(tpl.shape[1] * s)), max(1, round(tpl.shape[0] * s))
            if w > quadro.shape[1] or h > quadro.shape[0]:
                continue
            m = tpl if s == 1.0 else cv2.resize(tpl, (w, h), interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
            mg = cv2.cvtColor(m, cv2.COLOR_BGR2GRAY)
            mx, (lx, ly) = self._comparar(cinza, mg, limiar, meio)
            if not np.isfinite(mx):
                continue
            if mx >= limiar - 0.05:
                mc, _ = self._correlacao(quadro[ly:ly + h, lx:lx + w], m)
                mx = mc if np.isfinite(mc) else mx
            if mx > melhor.score:
                melhor = Resultado(False, ox + lx + w // 2, oy + ly + h // 2, float(mx), s)
            if mx >= limiar:
                with self._trava:
                    self._escala[k] = s
                    if min(tpl.shape[:2]) >= 16:
                        self._global = s
                melhor.achou = True
                return melhor
        return melhor

    def _cinza(self, quadro):
        """Converte o quadro para cinza uma vez só por leitura (vários fluxos usam o mesmo quadro)."""
        ult = self._ult_cinza
        if ult is not None and ult[0] is quadro:
            return ult[1]
        g = cv2.cvtColor(quadro, cv2.COLOR_BGR2GRAY)
        self._ult_cinza = (quadro, g)
        return g

    @staticmethod
    def _correlacao(q, m):
        if m.shape[0] > q.shape[0] or m.shape[1] > q.shape[1]:
            return float("nan"), (0, 0)
        r = cv2.matchTemplate(q, m, cv2.TM_CCOEFF_NORMED)
        _, mx, _, loc = cv2.minMaxLoc(r)
        return mx, loc

    def _comparar(self, q, m, limiar, meio):
        """Em quadros grandes, busca em meia resolução e refina em volta do candidato (~4x mais rápido)."""
        # textos finos (ex.: 102x18) perdem detalhe pela metade: só usa as 2 etapas em modelos >= 32x32
        if q.shape[0] * q.shape[1] <= 300_000 or m.shape[1] < 32 or m.shape[0] < 32:
            return self._correlacao(q, m)
        if meio[0] is None:
            meio[0] = cv2.resize(q, (q.shape[1] // 2, q.shape[0] // 2), interpolation=cv2.INTER_AREA)
        m2 = cv2.resize(m, (m.shape[1] // 2, m.shape[0] // 2), interpolation=cv2.INTER_AREA)
        mx2, (x2, y2) = self._correlacao(meio[0], m2)
        ax, ay = x2 * 2, y2 * 2
        if not np.isfinite(mx2) or mx2 < limiar - 0.2:
            return mx2, (ax, ay)
        f = 8
        x0, y0 = max(0, ax - f), max(0, ay - f)
        trecho = q[y0:y0 + m.shape[0] + 2 * f, x0:x0 + m.shape[1] + 2 * f]
        mx, (lx, ly) = self._correlacao(trecho, m)
        if not np.isfinite(mx):
            return mx2, (ax, ay)
        return mx, (x0 + lx, y0 + ly)

    @staticmethod
    def _cor(quadro, cor, ox, oy, limiar):
        try:
            rgb = int(cor[1:], 16)
        except ValueError:
            return Resultado()
        r, g, b = (rgb >> 16) & 255, (rgb >> 8) & 255, rgb & 255
        tol = round((1 - limiar) * 200)
        lo = np.array([max(0, b - tol), max(0, g - tol), max(0, r - tol)], np.uint8)
        hi = np.array([min(255, b + tol), min(255, g + tol), min(255, r + tol)], np.uint8)
        pts = cv2.findNonZero(cv2.inRange(quadro, lo, hi))
        if pts is None:
            return Resultado()
        x, y = pts[0][0]
        return Resultado(True, ox + int(x), oy + int(y), 1.0, 1.0)
