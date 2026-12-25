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
IGNORAR_MIN = 0.7          # semelhança para reconhecer a imagem a ignorar (na tela real dá 0,95 ou mais)
LETRA_MIN = 0.6            # traço da letra da build: a certa dá 0,99; na lista aberta 0,75 a 0,84; o resto da tela até 0,25
ALTURA_REF = 1080          # as imagens foram recortadas com o jogo nesta altura; a interface do jogo cresce com a altura
PERTO = (0.95, 1.05, 0.9, 1.1, 0.85, 1.15)   # em volta da escala esperada pela resolução


def _unicas(valores):
    out = []
    for v in valores:
        v = round(v, 3)
        if v > 0 and v not in out:
            out.append(v)
    return tuple(out)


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
        self.ignorar = {}         # {imagem: outra parecida que não vale}: o que cair em cima dela é descartado
        self.altura_jogo = 0      # altura da área do jogo; muda a escala esperada (outra resolução)
        self._ult_cinza = None
        self._trava = threading.Lock()

    def qualidade(self, nome):
        """None se a imagem é boa para reconhecer; senão um aviso (pequena ou lisa demais)."""
        if not nome or nome.startswith("#"):
            return None
        tpl = self._modelo(nome)
        return avaliar_imagem(tpl) if tpl is not None else None

    def pasta_resolucao(self, altura=None):
        """img\\720p etc.: recortes feitos com o jogo nessa altura. Valem só nela e têm prioridade."""
        altura = altura or self.altura_jogo
        return os.path.join(self.pasta, f"{altura}p") if altura else None

    def resolucao_propria(self, altura=None):
        """True se a altura do jogo é diferente da de referência (as imagens coladas vão para img\\<altura>p)."""
        altura = altura or self.altura_jogo
        return bool(altura) and abs(altura / ALTURA_REF - 1) > 0.05

    def _arquivo(self, nome):
        """-> (caminho, nativo): o recorte desta resolução, se houver; senão o de referência."""
        sub = self.pasta_resolucao()
        if sub and self.resolucao_propria():
            arq = os.path.join(sub, nome)
            if os.path.isfile(arq):
                return arq, True
        return os.path.join(self.pasta, nome), False

    def existe(self, nome):
        return bool(nome) and (nome.startswith("#") or os.path.isfile(os.path.join(self.pasta, nome)))

    def esquecer(self, nome=None):
        with self._trava:
            if nome is None:
                self._escala.clear()
                self._global = None
            else:
                for k in [k for k in self._cache if os.path.basename(k) == nome.lower()]:
                    self._cache.pop(k, None)
                self._escala.pop(nome.lower(), None)

    def _modelo(self, nome):
        arq = self._arquivo(nome)[0]
        if not os.path.isfile(arq):
            return None
        data = os.path.getmtime(arq)
        k = arq.lower()
        with self._trava:
            c = self._cache.get(k)
            if c and c[0] == data:
                return c[1]
            img = ler_imagem(arq)
            if img is None:
                return None
            self._cache[k] = (data, img)
            self._escala.pop(nome.lower(), None)
            return img

    def definir_altura(self, altura):
        """O jogo mudou de resolução: a escala aprendida não vale mais."""
        if altura and altura != self.altura_jogo:
            with self._trava:
                self.altura_jogo = altura
                self._escala.clear()
                self._global = None

    def escala_esperada(self):
        """Tamanho em que as imagens devem aparecer: a aprendida, ou pela altura do jogo (1080 = 1,0)."""
        g = self._global
        if g is not None:
            return g
        return self.altura_jogo / ALTURA_REF if self.altura_jogo else 1.0

    def procurar(self, quadro, nome, ox, oy, limiar, varias_escalas):
        """quadro: BGR da área de busca; (ox, oy): posição dele na tela. Descarta o que cair em cima da imagem a ignorar."""
        k = (nome or "").lower()
        antes = self._escala.get(k), self._global
        r = self._procurar(quadro, nome, ox, oy, limiar, varias_escalas)
        parecida = self.ignorar.get(k)
        if not r.achou or not parecida or not self.existe(parecida):
            return r
        i = self._procurar(quadro, parecida, ox, oy, min(limiar, IGNORAR_MIN), varias_escalas, aprender=False)
        if not i.achou:
            return r
        alt, larg = (max(1, round(v * i.escala)) for v in self._modelo(parecida).shape[:2])
        if abs(r.x - i.x) > larg or abs(r.y - i.y) > alt:
            return r
        # era a parecida: esquece a escala aprendida com ela e procura no resto da tela
        with self._trava:
            self._global = antes[1]
            if antes[0] is None:
                self._escala.pop(k, None)
            else:
                self._escala[k] = antes[0]
        quadro = quadro.copy()
        cx, cy = i.x - ox, i.y - oy
        quadro[max(0, cy - alt // 2 - 3):cy + alt // 2 + 4, max(0, cx - larg // 2 - 3):cx + larg // 2 + 4] = 0
        return self._procurar(quadro, nome, ox, oy, limiar, varias_escalas)

    def _procurar(self, quadro, nome, ox, oy, limiar, varias_escalas, aprender=True):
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
            # REGRA: em outra resolução a interface encolhe/cresce junto com a altura do jogo;
            # um recorte feito nesta resolução (img\\<altura>p) já está no tamanho certo
            nativo = self._arquivo(nome)[1]
            base = 1.0 if nativo else (self.altura_jogo / ALTURA_REF if self.altura_jogo else 1.0)
            if nativo:
                g = None
            if k in self._escala:
                escalas = (self._escala[k],)
            elif not varias_escalas:
                escalas = _unicas((base, 1.0))
            elif g is not None:
                # a interface do jogo tem uma escala só: a que deu certo numa imagem vale para as outras
                escalas = _unicas((g, base, 1.0))
            elif nativo:
                escalas = (1.0,)
            elif min(tpl.shape[:2]) < 16:
                escalas = _unicas((base, 1.0, base * 0.95, base * 1.05))   # minúsculas (ex.: bandeira 8x10): perto do esperado
            else:
                escalas = _unicas((base, 1.0) + tuple(base * s for s in PERTO) + ESCALAS[1:])

        # busca em tons de cinza (~3x mais rápida) e confirma a COR só no ponto encontrado
        cinza = self._cinza(quadro)
        melhor = Resultado()
        meio = [None]
        for s in escalas:
            w, h = max(1, round(tpl.shape[1] * s)), max(1, round(tpl.shape[0] * s))
            if w > quadro.shape[1] or h > quadro.shape[0]:
                continue
            if w < 3 or h < 3:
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
                if aprender:
                    with self._trava:
                        self._escala[k] = s
                        if min(tpl.shape[:2]) >= 16 and not nativo:
                            self._global = s
                melhor.achou = True
                return melhor
        return melhor

    # ------------------------------------------------ letra da build (canto inferior direito)
    @staticmethod
    def _traco(img):
        """Só o traço claro da letra (0 a 1): o fundo dela é transparente e muda com o chão do mapa."""
        return np.clip((img.min(axis=2).astype(np.float32) - 95) / 60, 0, 1)

    def _modelo_letra(self, nome):
        """O traço da letra recortado, sem a moldura do quadrinho. None se não há letra na imagem."""
        img = self._modelo(nome)
        if img is None:
            return None
        t = self._traco(img)
        _, rot, inf, _ = cv2.connectedComponentsWithStats((t > 0.5).astype(np.uint8))
        alt, larg = t.shape
        letras = [k for k in range(1, len(inf)) if inf[k, 2] > 5 and inf[k, 3] > 8 and inf[k, 2] < larg * 0.9
                  and 3 < inf[k, 0] + inf[k, 2] / 2 < larg - 3]
        if not letras:
            return None
        k = max(letras, key=lambda j: inf[j, 4])
        x, y, w, h = inf[k, :4]
        return cv2.copyMakeBorder(t[y:y + h, x:x + w] * (rot[y:y + h, x:x + w] == k), 3, 3, 3, 3, cv2.BORDER_CONSTANT)

    def letras(self, quadro, nomes):
        """Letras de build na tela, de cima para baixo: [(y, nome, semelhança)]. Só olha o canto inferior direito."""
        if quadro is None or quadro.size == 0:
            return []
        alt, larg = quadro.shape[:2]
        area = self._traco(quadro[int(alt * 0.62):int(alt * 0.95), int(larg * 0.68):int(larg * 0.93)])
        melhor = []
        for s in _unicas((self.escala_esperada(), 1.0, self.escala_esperada() * 0.95, self.escala_esperada() * 1.05)):
            achadas = []
            for nome in nomes:
                m = self._modelo_letra(nome)
                if m is None:
                    continue
                if s != 1.0:
                    m = cv2.resize(m, (max(5, round(m.shape[1] * s)), max(5, round(m.shape[0] * s))),
                                   interpolation=cv2.INTER_AREA if s < 1 else cv2.INTER_LINEAR)
                h, w = m.shape
                if h > area.shape[0] or w > area.shape[1]:
                    continue
                r = 1 - cv2.matchTemplate(area, m, cv2.TM_SQDIFF) / float((m * m).sum())
                for _ in range(3):
                    _, v, _, (x, y) = cv2.minMaxLoc(r)
                    if v < LETRA_MIN:
                        break
                    achadas.append((y + h // 2, nome, float(v)))
                    r[max(0, y - h // 2):y + h // 2, max(0, x - w // 2):x + w // 2] = 0
            if achadas and max(a[2] for a in achadas) > max((a[2] for a in melhor), default=0):
                melhor = achadas
            if melhor and max(a[2] for a in melhor) > 0.9:
                break
        return sorted(melhor)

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
