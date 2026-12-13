"""Motor: a thread que vigia o jogo e executa os fluxos. As regras fixas estão em 'passos_com_regras'."""
import json
import os
import threading
import time

from . import nativo as N
from .config import ARQ_ESTADO, PASTA_IMG
from .passos import (TIPOS_IMAGEM, alvo_rodizio, descrever_passo, ler_passo, ler_rodizio, montar_passo, rotulo,
                     validar_passo)
from .visao import Buscador, Resultado

AUSENTE_MS = 500        # filtro contra piscada: a faixa do suporte precisa sumir por 0,5 s para contar como "saiu"
PARADO_MS = 120         # a imagem precisa ficar parada por isso antes do clique (menus deslizam ao abrir)
PARADO_MAX_MS = 1500    # se nunca parar (ícone animado), clica na posição mais recente


def agora_ms():
    return int(time.monotonic() * 1000)


class Motor:
    """Thread que vigia o jogo. Disparo contínuo: enquanto a condição valer, repete a cada Cooldown."""

    def __init__(self, cfg, ao_log=None, ao_status=None, ao_executar=None, ao_painel=None, ao_clique=None):
        self.cfg = cfg
        self.busca = Buscador(PASTA_IMG)
        self.trava = threading.RLock()        # trave ao alterar cfg.Fluxos / passos
        self.ao_log = ao_log or (lambda m: None)
        self.ao_status = ao_status or (lambda m: None)
        self.ao_executar = ao_executar or (lambda ligado: None)
        self.ao_painel = ao_painel or (lambda linhas: None)
        self.ao_clique = ao_clique or (lambda ligado: None)   # janela atravessável só durante o clique
        self.clicando = False
        self._avisadas = set()
        self._na_base = False
        self._reativando = False
        self._ult_painel = 0
        self._ult_checagem = 0
        self._prio_atual = None
        self._auto_atual = False
        self._interrompido_por = None
        self._fora_de_foco = False
        self._falhou = False
        self.contadores = self._ler_estado()
        self._ativo = False
        self._abortar = False
        self._sair = False
        self._rodando = threading.Lock()
        self._ultimo_alvo = None
        self._nomes = {}
        self._thread = threading.Thread(target=self._laco, daemon=True, name="Motor")
        self._thread.start()

    # ------------------------------------------------ estado
    @staticmethod
    def _ler_estado():
        try:
            with open(ARQ_ESTADO, encoding="utf-8") as f:
                return {k: int(v) for k, v in json.load(f).get("contadores", {}).items()}
        except Exception:
            return {}

    def _salvar_estado(self):
        try:
            with open(ARQ_ESTADO, "w", encoding="utf-8") as f:
                json.dump({"contadores": self.contadores}, f, ensure_ascii=False, indent=2)
        except OSError:
            pass

    def zerar_contadores(self):
        self.contadores.clear()
        self._salvar_estado()

    @property
    def ativo(self):
        return self._ativo

    @ativo.setter
    def ativo(self, v):
        self._ativo = v
        self._abortar = not v
        with self.trava:
            for f in self.cfg.Fluxos:
                f.ultima = f.desde = f.olhada = 0
                f.estado = "" if v else "pausado"
        self._publicar(forcar=True)

    @property
    def rodando(self):
        return self._rodando.locked()

    def abortar(self):
        self._abortar = True

    def parar(self):
        self._sair = self._abortar = True
        self._thread.join(1.5)

    @property
    def limiar(self):
        return min(100, max(30, self.cfg.Precisao)) / 100

    def log(self, m):
        self.ao_log(m)

    # ------------------------------------------------ janela do jogo
    def _nome_proc(self, hwnd):
        pid = N.pid_da_janela(hwnd)
        n = self._nomes.get(pid)
        if n is None:
            if len(self._nomes) > 256:
                self._nomes.clear()
            n = self._nomes[pid] = N.nome_processo_pid(pid)
        return n

    def _eh_jogo(self, hwnd):
        if not hwnd or N.pid_da_janela(hwnd) == N.MEU_PID:
            return False
        alvo = N.normalizar_processo(self.cfg.Janela)
        return not alvo or self._nome_proc(hwnd).lower() == alvo.lower()

    def jogo_em_foco(self):
        h = N.GetForegroundWindow()
        return h if self._eh_jogo(h) else None

    def janela_jogo(self):
        """Janela do jogo mesmo fora de foco (pelo processo ou a última usada)."""
        if self.cfg.Janela:
            h = N.janela_do_processo(self.cfg.Janela)
            if h:
                return h
        return self._ultimo_alvo if self._ultimo_alvo and N.IsWindow(self._ultimo_alvo) else None

    def focar_jogo(self):
        h = self.janela_jogo()
        if not h:
            return False
        N.focar(h)
        time.sleep(0.2)
        return bool(self.jogo_em_foco())

    def jogo_elevado(self):
        return N.janela_elevada(self.janela_jogo())

    def area_busca(self, hwnd):
        """(x, y, w, h) de tela: área geral de Ajustes, limitada ao jogo."""
        cx, cy, cw, ch = N.area_cliente(hwnd)
        p = [x.strip() for x in (self.cfg.Area or "").split(",")]
        if len(p) == 4 and all(x.lstrip("-").isdigit() for x in p):
            x, y, w, h = (int(v) for v in p)
            x1, y1 = max(cx, cx + x), max(cy, cy + y)
            x2, y2 = min(cx + cw, cx + x + w), min(cy + ch, cy + y + h)
            if x2 > x1 and y2 > y1:
                return x1, y1, x2 - x1, y2 - y1
        return cx, cy, cw, ch

    def procurar(self, hwnd, nome):
        x, y, w, h = self.area_busca(hwnd)
        if w <= 0 or h <= 0:
            return Resultado()
        return self.busca.procurar(N.capturar(x, y, w, h), nome, x, y, self.limiar, self.cfg.Escalas)

    # ------------------------------------------------ laço
    def _laco(self):
        while not self._sair:
            try:
                fg = N.GetForegroundWindow()
                if self._eh_jogo(fg):
                    self._ultimo_alvo = fg
                if self._ativo and not self.rodando:
                    self._tick()
            except Exception as e:
                self.log(f"Erro: {e}")
                time.sleep(0.5)
            time.sleep(min(5000, max(10, self.cfg.Intervalo)) / 1000)

    def _tick(self):
        """Olha TODOS os fluxos no mesmo quadro e executa o de maior prioridade (ordem da lista) que estiver pronto."""
        h = self.jogo_em_foco()
        if not h:
            # sem o jogo em primeiro plano não dá para clicar: avisa (uma vez) e mostra no painel
            if not self._fora_de_foco:
                self._fora_de_foco = True
                self.log("⏸ jogo sem foco: pausado até a janela do jogo voltar")
                self.ao_status("Jogo fora de foco")
            with self.trava:
                for f in self.cfg.Fluxos:
                    f.estado = "jogo fora de foco" if f.Habilitado else "desligado"
            self._publicar()
            return
        if self._fora_de_foco:
            self._fora_de_foco = False
            self.log("▶ jogo em foco: vigiando")
            self.ao_status("Ativo")
        x, y, w, hh = self.area_busca(h)
        if w <= 0 or hh <= 0:
            return
        with self.trava:
            fluxos = list(self.cfg.Fluxos)
        quadro = N.capturar(x, y, w, hh)
        agora = agora_ms()
        escolhido = None
        for idx, f in enumerate(fluxos):
            if not f.Habilitado:
                f.estado = "desligado"
                continue
            periodico = not f.Gatilho
            if not periodico and not self.imagens_gatilho(f):
                f.estado = "sem imagem boa"
                continue
            if periodico:
                f.cond, f.visto = True, False
            elif not f.Olhar or agora - f.olhada >= f.Olhar:
                r = self.ver_gatilho(quadro, f, x, y)
                if f.Negar:
                    # REGRA: a faixa oscila (89% perto do mínimo): para "continua ativo" basta 12 pontos a menos
                    presente = r.achou or r.score >= max(0.5, self.limiar - 0.12)
                    f.score, f.visto, f.olhada = r.score, presente, agora
                    f.cond = not presente
                else:
                    f.score, f.visto, f.olhada = r.score, r.achou, agora
                    f.cond = r.achou
            if not f.cond:
                f.desde = 0
                f.estado = "ok" if f.Negar else "aguardando"
                continue
            if not f.desde:
                f.desde = agora
            confirmar = max(f.Confirmar, AUSENTE_MS) if f.Negar else f.Confirmar
            if agora - f.desde < confirmar:
                f.estado = f"confirmando {(confirmar - (agora - f.desde)) / 1000:.1f}s"
                continue
            if f.ultima and agora - f.ultima < f.Cooldown:
                f.estado = f"espera {(f.Cooldown - (agora - f.ultima)) / 1000:.1f}s"
                continue
            f.estado = "pronto"
            if escolhido is None:
                escolhido = (idx, f)
        if escolhido:
            escolhido[1].estado = "executando"
        self._publicar(fluxos, forcar=bool(escolhido))
        if escolhido:
            self.executar(escolhido[1], automatico=True, prioridade=escolhido[0], pelo_gatilho=True)

    def _publicar(self, fluxos=None, forcar=False):
        """Envia o estado de cada fluxo para o painel da janela (no máximo ~3x por segundo)."""
        agora = agora_ms()
        if not forcar and agora - self._ult_painel < 300:
            return
        self._ult_painel = agora
        if fluxos is None:
            with self.trava:
                fluxos = list(self.cfg.Fluxos)
        linhas = []
        for f in fluxos:
            if not f.Gatilho:
                gat = "periódico"
            elif not f.olhada:
                gat = "—"
            else:
                gat = ("● " if getattr(f, "visto", False) else "○ ") + f"{round(f.score * 100)}%"
            linhas.append((f.Nome, gat, f.estado or "—"))
        self.ao_painel(linhas)

    def _quem_interrompe(self, prioridade, hwnd):
        """Durante um fluxo, confere (a cada ~250 ms) se apareceu o gatilho de um fluxo mais prioritário."""
        if prioridade is None or prioridade <= 0:
            return None
        agora = agora_ms()
        if agora - self._ult_checagem < 250:
            return None
        self._ult_checagem = agora
        with self.trava:
            maiores = list(self.cfg.Fluxos[:prioridade])
        cand = [g for g in maiores
                if g.Habilitado and g.Gatilho and not g.Negar and self.imagens_gatilho(g)
                and not (g.ultima and agora - g.ultima < g.Cooldown)
                and not (g.Olhar and agora - g.olhada < g.Olhar)]
        if not cand:
            return None
        x, y, w, h = self.area_busca(hwnd)
        if w <= 0 or h <= 0:
            return None
        quadro = N.capturar(x, y, w, h)
        for g in cand:
            # na base (depois do 1) as lápides são recolhidas pelo passo "lapides": só a morte de verdade interrompe
            r = self.ver_gatilho(quadro, g, x, y, sem_lapide=self._na_base)
            g.score, g.visto, g.olhada = r.score, r.achou, agora
            if r.achou:
                return g
        return None

    # ------------------------------------------------ execução
    def executar(self, f, automatico, prioridade=None, pelo_gatilho=False):
        """prioridade = posição na lista; um fluxo mais acima que aparecer interrompe este."""
        if not self._rodando.acquire(blocking=False):
            return False
        self._abortar = False
        self._prio_atual = prioridade
        self._auto_atual = automatico
        self._interrompido_por = None
        mouse = N.pos_mouse()
        ok = recuperou = False
        self.ao_executar(True)
        try:
            troca = self.fluxo_de_troca()
            reativar = pelo_gatilho and f.Negar and troca is not None and f is troca
            if reativar:
                # REGRA: o suporte saiu sozinho -> só reativa no mesmo mapa. Troca de mapa só quando
                # a bandeira aparece no radar (fluxo Mapa) ou em erro.
                self.log(f"▶ {f.Nome}: saiu do modo suporte, reativando no mesmo mapa")
                passos = [s for s in self.passos_com_regras(f) if ler_passo(s)[0] not in ("base", "lapides")]
            else:
                self.log(f"▶ {f.Nome}")
                passos = self.passos_com_regras(f)
            self.ao_status(f.Nome)
            self._reativando = reativar
            self._falhou = False
            ok = self._rodar(f.Nome, passos, 0)
            if self._interrompido_por:
                self.log(f"⏸ {f.Nome} interrompido: {self._interrompido_por.Nome} apareceu (tem prioridade)")
            elif ok:
                self.log(f"✔ {f.Nome} concluído")
                self.ao_status(f"{f.Nome}: concluído")
            elif self._falhou:
                # REGRA: qualquer erro = 1 + troca de mapa (roda o fluxo de troca, que sempre começa na base)
                rec = self.recuperacao_com_regras()
                self.log(f"↺ recuperação depois do erro em {f.Nome}")
                self.ao_status(f"{f.Nome}: recuperando")
                self._falhou = False
                recuperou = self._rodar("Recuperação", rec, 1)
                if recuperou:
                    self.log(f"✔ recuperação concluída")
                elif self._interrompido_por:
                    self.log(f"⏸ recuperação interrompida: {self._interrompido_por.Nome} apareceu (tem prioridade)")
            if not self._interrompido_por:
                N.mover_mouse(*mouse)
        finally:
            if not self._interrompido_por:      # interrompido: pode voltar logo depois do prioritário
                f.ultima = agora_ms()           # (inclusive depois de recuperar: evita trocar de novo na hora)
            self._reativando = False
            f.desde = 0
            f.estado = ""
            self._prio_atual = None
            self._na_base = False
            self.ao_executar(False)
            self._rodando.release()
        return ok

    # ------------------------------------------------ regras fixas da ferramenta
    # Valem sempre, qualquer que seja a config:
    #   1) troca de mapa = tecla da base + espera + próximo mapa (nunca pula);
    #   2) erro = 1 + troca de mapa;
    #   3) quem chama o fluxo de troca não repete o 1 (ele mesmo já aperta).
    def fluxo_de_troca(self):
        """Fluxo que troca de mapa (tem passo rodizio); prefere o chamado 'Suporte'."""
        with self.trava:
            fl = [f for f in self.cfg.Fluxos if any(ler_passo(s)[0] == "rodizio" for s in f.Passos)]
        return next((f for f in fl if f.Nome.lower() == "suporte"), fl[0] if fl else None)

    def _eh_passo_de_base(self, s):
        tipo, valor, _ = ler_passo(s)
        return (tipo in ("base", "esperar")
                or (tipo == "tecla" and valor.strip().lower() == self.cfg.TeclaBase.strip().lower())
                or (tipo == "contar" and (valor or "tp") == "tp"))

    def passos_com_regras(self, f):
        with self.trava:
            passos = list(f.Passos)
        troca = self.fluxo_de_troca()
        if f.Nome.lower() == "morte":
            # REGRA: pode haver várias lápides: repete até o caixão sumir e valida que saiu
            return [s for s in passos if ler_passo(s)[0] != "lapides"] + ["lapides|morte"]
        if any(ler_passo(s)[0] == "rodizio" for s in passos):
            # fluxo de troca: SEMPRE começa com base (1 + conta + espera); tira repetições antigas do início
            limpo, inicio = [], True
            for s in passos:
                tipo = ler_passo(s)[0]
                if tipo in ("base", "lapides") or (self._eh_passo_de_base(s) and tipo != "esperar"):
                    continue
                if tipo == "esperar" and inicio:
                    continue
                inicio = False
                if tipo == "rodizio":
                    # REGRA: troca de mapa a cada teleporte (ignora "@tp/2" etc. da config)
                    _, valor, tmo = ler_passo(s)
                    imagens = ler_rodizio(valor)[0]
                    s = montar_passo("rodizio", ",".join(imagens) + "@tp/1", tmo)
                limpo.append(s)
            # REGRA: depois do 1 + espera, recolhe todas as lápides antes de voltar ao mapa
            return [f"base|{self.cfg.EsperaBase}", "lapides"] + limpo
        if troca:
            i = next((k for k, s in enumerate(passos)
                      if ler_passo(s)[0] == "fluxo" and ler_passo(s)[1].lower() == troca.Nome.lower()), None)
            if i is not None:
                # chama a troca: o 1 + espera fica por conta dela (evita apertar 1 duas vezes)
                return [s for k, s in enumerate(passos) if k > i or not self._eh_passo_de_base(s)]
        return passos

    # ------------------------------------------------ gatilhos com várias imagens
    def fluxo_morte(self):
        with self.trava:
            return next((f for f in self.cfg.Fluxos if f.Nome.lower() == "morte"), None)

    def imagens_lapide(self):
        """Imagem do caixão/lápide = a do 1º passo de imagem da Morte (+ arquivos lapide*.png)."""
        m = self.fluxo_morte()
        if not m:
            return []
        with self.trava:
            passos = list(m.Passos)
        out = []
        for s in passos:
            tipo, valor, _ = ler_passo(s)
            if tipo in TIPOS_IMAGEM and valor and not valor.startswith("#"):
                out.append(valor)
                break
        try:
            out += sorted(n for n in os.listdir(self.busca.pasta) if n.lower().startswith("lapide") and n.lower().endswith(".png"))
        except OSError:
            pass
        return list(dict.fromkeys(out))

    def _boas(self, nomes):
        """Só imagens que existem e não são pequenas/lisas demais (essas casam com qualquer coisa)."""
        boas = []
        for n in nomes:
            if not self.busca.existe(n):
                continue
            q = self.busca.qualidade(n)
            if q:
                if n not in self._avisadas:
                    self._avisadas.add(n)
                    self.log(f"⚠ {n} ignorada como gatilho: {q} (troque na aba Imagens)")
                continue
            self._avisadas.discard(n)
            boas.append(n)
        return boas

    def imagens_gatilho(self, f, sem_lapide=False):
        """Gatilho pode ter várias imagens separadas por vírgula; basta UMA aparecer.
        REGRA: a Morte também dispara pelo caixão/lápide (não só pelo "Reviver na Base")."""
        nomes = [x.strip() for x in (f.Gatilho or "").split(",") if x.strip()]
        if f.Nome.lower() == "morte" and not sem_lapide:
            nomes += self.imagens_lapide()
        return self._boas(list(dict.fromkeys(nomes)))

    def ver_gatilho(self, quadro, f, x, y, sem_lapide=False):
        melhor = Resultado()
        for n in self.imagens_gatilho(f, sem_lapide):
            r = self.busca.procurar(quadro, n, x, y, self.limiar, self.cfg.Escalas)
            if r.achou or r.score > melhor.score:
                r.nome = n
                melhor = r
                if r.achou:
                    break
        return melhor

    def _recolher_lapides(self, hwnd, profundidade, na_morte=False):
        """Enquanto houver caixão/lápide na tela, roda a Morte (caixão → Recuperar → Confirmar) de novo.
        Pode haver várias lápides: repete até o caixão sumir e então valida que saiu.
        na_morte=True: chamado no fim da própria Morte (o 1º recolhimento já foi feito).
        na_morte=False: na base, depois do 1."""
        imgs = self._boas(self.imagens_lapide())
        morte = self.fluxo_morte()
        if not imgs or not morte:
            if "@lapides" not in self._avisadas:        # avisa uma vez só
                self._avisadas.add("@lapides")
                self.log("   ⚠ não dá para conferir o caixão: falta uma imagem boa dele (aba Imagens)")
            return True
        self._avisadas.discard("@lapides")
        recolhidas = 1 if na_morte else 0
        for tentativa in range(12):
            h = self.jogo_em_foco() or hwnd
            if not self._pode_seguir(h):
                return False
            if recolhidas and not self._passo("esperar|800", h, profundidade):   # dá tempo da lápide sumir
                return False
            x, y, w, hh = self.area_busca(h)
            quadro = N.capturar(x, y, w, hh)
            achou, melhor = None, 0.0
            for n in imgs:
                r = self.busca.procurar(quadro, n, x, y, self.limiar, self.cfg.Escalas)
                melhor = max(melhor, r.score)
                if r.achou:
                    achou = (n, r)
                    break
            if not achou:
                if recolhidas:
                    self.log(f"   validou: {rotulo(imgs[0])} saiu da tela "
                             f"({recolhidas} lápide{'s' if recolhidas > 1 else ''} recolhida{'s' if recolhidas > 1 else ''}; "
                             f"agora {round(melhor * 100)}%)")
                else:
                    self.log("   conferiu lápides: nenhuma na tela")
                return True
            self.log(f"   {'ainda há' if recolhidas else 'viu'} lápide: {rotulo(achou[0])} ({achou[1].pct}), recolhendo a nº {recolhidas + 1}")
            with self.trava:
                passos = list(morte.Passos)
            if self._rodar("Morte", passos, profundidade + 1):
                recolhidas += 1
                morte.ultima = agora_ms()
                continue
            if self._interrompido_por or self._abortar:
                return False
            if na_morte:
                return False                   # erro na Morte = 1 + troca (na base ele recolhe de novo)
            self._falhou = False               # na base não trava o ciclo: segue para o mapa
            self.log("   ⚠ não conseguiu recolher a lápide; seguindo para o mapa")
            return True
        self.log(f"   ⚠ {rotulo(imgs[0])} continua na tela depois de {recolhidas} recolhimentos")
        if na_morte:
            self._falhou = True
            return False
        return True

    def recuperacao_com_regras(self):
        troca = self.fluxo_de_troca()
        return [f"fluxo|{troca.Nome}"] if troca else [f"base|{self.cfg.EsperaBase}"]

    def _pode_seguir(self, hwnd):
        """False se foi desligado/abortado, o jogo saiu de foco ou um fluxo prioritário apareceu."""
        if self._abortar or (self._auto_atual and not self._ativo):
            self.log("⏸ interrompido: desligado")
            return False
        if not hwnd:
            self.log("⏸ interrompido: jogo sem foco")
            return False
        g = self._quem_interrompe(self._prio_atual, hwnd)
        if g:
            self._interrompido_por = g
            return False
        return True

    def _rodar(self, nome, passos, profundidade):
        for i, s in enumerate(passos, 1):
            h = self.jogo_em_foco()
            if not self._pode_seguir(h):
                return False
            if not self._passo(s, h, profundidade):
                if not self._interrompido_por and not self._abortar and not self._falhou:
                    self._falhou = True
                    self.log(f"✖ {nome} falhou no passo {i}: {descrever_passo(s)}")
                    self.ao_status(f"{nome}: falhou no passo {i}")
                return False
        return True

    def _passo(self, s, hwnd, profundidade=0):
        tipo, valor, tmo = ler_passo(s)
        tmo = self.cfg.Timeout if tmo is None else tmo
        c = self.cfg
        # Cada linha do log descreve uma ação JÁ FEITA, registrada no instante em que terminou.
        if tipo == "tecla":
            if not N.tecla(valor, c.DuracaoTecla):
                self.log(f"   ✖ tecla desconhecida: {valor}")
                return False
            self.log(f"   apertou {valor}")
            time.sleep(c.AtrasoTecla / 1000)
            return True
        if tipo == "base":
            # SEMPRE vai para a base antes de trocar de mapa: tecla da base + conta teleporte + espera atenta
            ms = valor if valor.isdigit() else "0"
            if not N.tecla(c.TeclaBase, c.DuracaoTecla):
                self.log(f"   ✖ tecla da base desconhecida: {c.TeclaBase}")
                return False
            self.contadores["tp"] = int(self.contadores.get("tp", 0)) + 1
            self._salvar_estado()
            self._na_base = True
            self.log(f"   apertou {c.TeclaBase}: indo para a base (teleporte nº {self.contadores['tp']})")
            time.sleep(c.AtrasoTecla / 1000)
            return self._passo(f"esperar|{ms}", hwnd, profundidade)
        if tipo == "esperar":
            # espera atenta: continua vigiando (ex.: morreu durante a espera -> Morte assume na hora)
            ms = int(valor) if valor.isdigit() else 0
            inicio = agora_ms()
            fim = inicio + ms
            while (falta := fim - agora_ms()) > 0:
                if not self._pode_seguir(self.jogo_em_foco() or hwnd):
                    self.log(f"   espera interrompida após {(agora_ms() - inicio) / 1000:.0f} s")
                    return False
                time.sleep(min(0.1, falta / 1000))
            if ms >= 1000:
                self.log(f"   esperou {ms / 1000:g} s")
            return True
        if tipo == "lapides":
            try:
                return self._recolher_lapides(hwnd, profundidade, na_morte=valor == "morte")
            finally:
                self._na_base = False
        if tipo == "contar":
            nome = valor or "tp"
            self.contadores[nome] = int(self.contadores.get(nome, 0)) + 1
            self._salvar_estado()
            self.log(f"   contou {'teleporte' if nome == 'tp' else nome} nº {self.contadores[nome]}")
            return True
        if tipo == "rodizio":
            # mapa da vez pelo contador de teleportes (com @tp/1 troca a cada teleporte)
            alvo, i, n, cada, cont = alvo_rodizio(valor, self.contadores)
            total = len(ler_rodizio(valor)[0])
            r = self._clicar_imagem("clicar", alvo, tmo, hwnd, silencioso=True)
            if r is True:
                if self._reativando:
                    self.log(f"   escolheu o mesmo mapa {rotulo(alvo)} ({i + 1}/{total})")
                else:
                    self.log(f"   trocou para o mapa {rotulo(alvo)} ({i + 1}/{total})")
            return bool(r)
        if tipo == "fluxo":
            if profundidade >= 3:
                self.log("   ✖ encadeamento de fluxos profundo demais")
                return False
            with self.trava:
                alvo = next((f for f in self.cfg.Fluxos if f.Nome.lower() == valor.lower()), None)
            passos = self.passos_com_regras(alvo) if alvo else []
            if not alvo:
                self.log(f"   ✖ fluxo '{valor}' não existe")
                return False
            self.log(f"   ▶ {alvo.Nome}")
            ok = self._rodar(alvo.Nome, passos, profundidade + 1)
            if ok:
                alvo.ultima = agora_ms()
                self.log(f"   ✔ {alvo.Nome} concluído")
            return ok
        if tipo == "clicarxy":
            try:
                x, y = (int(v) for v in valor.split(","))
            except ValueError:
                return False
            cx, cy, _, _ = N.area_cliente(hwnd)
            self._clique(cx + x, cy + y)
            self.log(f"   clicou em {x},{y}")
            return True
        if tipo in TIPOS_IMAGEM:
            return self._clicar_imagem(tipo, valor, tmo, hwnd)
        self.log(f"   ✖ passo inválido: {s}")
        return False

    def _clique(self, x, y):
        """Clica no jogo; só neste instante a janela do Noctis deixa o clique atravessá-la."""
        self.clicando = True
        try:
            self.ao_clique(True)
            N.clicar(x, y, self.cfg.AtrasoClique)
        finally:
            try:
                self.ao_clique(False)
            finally:
                self.clicando = False

    def _clicar_imagem(self, tipo, valor, tmo, hwnd, silencioso=False):
        """Espera a imagem e clica (clicar/clicaropc) ou só confirma (esperarimg). Loga a ação feita."""
        c = self.cfg
        nome = rotulo(valor)
        inicio, melhor = agora_ms(), Resultado()
        ancora = visto_em = None          # (x, y, desde) da posição atual; 1ª vez que apareceu
        while True:
            if self._abortar:
                return False
            g = self._quem_interrompe(self._prio_atual, hwnd)
            if g:
                self._interrompido_por = g
                return False
            r = self.procurar(hwnd, valor)
            if r.score > melhor.score:
                melhor = r
            if r.achou:
                if tipo == "esperarimg":
                    self.log(f"   confirmou {nome} na tela ({r.pct})")
                else:
                    # só clica com a imagem parada: durante a animação do menu o clique cairia onde ela estava
                    t = agora_ms()
                    visto_em = t if visto_em is None else visto_em
                    if ancora is None or abs(r.x - ancora[0]) > 1 or abs(r.y - ancora[1]) > 1:
                        ancora = (r.x, r.y, t)
                    if t - ancora[2] < PARADO_MS and t - visto_em < PARADO_MAX_MS:
                        time.sleep(0.02)
                        continue
                    self._clique(r.x, r.y)
                    if not silencioso:
                        self.log(f"   clicou em {nome} ({r.pct})")
                return True
            ancora = None
            if agora_ms() - inicio > tmo:
                if tipo == "clicaropc":
                    self.log(f"   pulou {nome}: não estava na tela")
                    return True
                self.log(f"   ✖ não achou {nome} em {tmo / 1000:g} s ({melhor.pct}; mínimo {c.Precisao}%)")
                return False
            time.sleep(0.03)

    # ------------------------------------------------ verificação (não clica)
    def verificar(self, f):
        """(gatilho, [status por passo]) — ● visível, ○ não visível, ✖ erro."""
        with self.trava:
            passos = list(f.Passos)
        h = self.janela_jogo()
        if not h:
            return "janela do jogo não encontrada", [
                ("✖ " + e) if (e := validar_passo(s, self.busca.existe, [g.Nome for g in self.cfg.Fluxos])) else "? sem jogo" for s in passos]
        x, y, w, hh = self.area_busca(h)
        quadro = N.capturar(x, y, w, hh)

        def ver(nome):
            r = self.busca.procurar(quadro, nome, x, y, self.limiar, self.cfg.Escalas)
            return ("● " if r.achou else "○ ") + r.pct

        if not f.Gatilho:
            gat = "(sem gatilho)"
        elif not self.imagens_gatilho(f):
            gat = "✖ sem imagem boa"
        else:
            r = self.ver_gatilho(quadro, f, x, y)
            gat = ("● " if r.achou else "○ ") + r.pct + (f" {r.nome}" if r.nome else "")
        st = []
        for s in passos:
            e = validar_passo(s, self.busca.existe, [g.Nome for g in self.cfg.Fluxos])
            if e:
                st.append("✖ " + e)
                continue
            tipo, valor, _ = ler_passo(s)
            if tipo == "rodizio":
                alvo = alvo_rodizio(valor, self.contadores)[0]
                st.append(f"{ver(alvo)} {alvo.removeprefix('mapa_').removesuffix('.png')}")
            else:
                st.append(ver(valor) if tipo in TIPOS_IMAGEM else "✔")
        return gat, st
