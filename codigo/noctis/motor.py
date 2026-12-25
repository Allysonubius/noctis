"""Motor: a thread que vigia o jogo e executa os fluxos. As regras fixas estão em 'passos_com_regras'."""
import json
import os
import threading
import time

import numpy as np

from . import nativo as N
from .config import ARQ_ESTADO, PASTA, PASTA_IMG, Fluxo
from .passos import (TIPOS_IMAGEM, alvo_rodizio, descrever_passo, ler_passo, ler_rodizio, montar_passo, rotulo,
                     validar_passo)
from .visao import Buscador, Resultado, salvar_png, tom

AUSENTE_MS = 5_000      # a faixa do suporte precisa faltar por 5 s, com o botão de menu na tela, para contar como "saiu"
SEM_MENU_MS = 30_000    # sem o botão de menu (carregando, janela aberta), só conta como "saiu" depois de 30 s
MENU_MIN = 0.9          # semelhança mínima do botão de menu para valer como "o jogo está na tela normal"
FOCO_MS = 1_000         # ao voltar o foco do jogo, espera a tela firmar antes de decidir qualquer coisa
PARADO_MS = 120         # a imagem precisa ficar parada por isso antes do clique (menus deslizam ao abrir)
PARADO_MAX_MS = 1500    # se nunca parar (ícone animado), clica na posição mais recente

OUTRO_MAPA_MS = 1_500    # o mapa da vez faltou: procura cada um dos outros por esse tempo (a lista já está aberta)
CHEGAR_BASE_MS = 20_000  # depois de apertar a tecla da base, espera até isso a árvore da base aparecer
REAPERTAR_MS = 4_000     # ainda no mapa hostil 4 s depois de apertar: o teleporte foi cortado (CC/ataque), aperta de novo (chegar leva 2-3,7 s)
FUGA_MAX_MS = 120_000    # com a árvore dourada na tela, insiste no teleporte até isso; não segue o fluxo dentro do mapa hostil

BOSS_OLHAR_MS = 1_000    # confere o ícone do boss 1x por segundo
BOSS_SUMIU_MS = 60_000   # só conta como um novo boss se o ícone ficou fora da tela por 1 min

BOSS_VIAGEM_MS = 30_000  # depois de clicar na Incursão, tempo de viagem em que a árvore do mapa ainda pode aparecer
BOSS_CLIQUE_MS = 6_000   # o botão da Incursão continua na tela enquanto o teleporte carrega: só clica de novo depois disso
BOSS_VERMELHO = 0.36     # parte de vermelho nos pontos claros do ícone: branco (Incursão) 0,345; vermelho (Incursionando) 0,376 ou mais
BUILD_OLHAR_MS = 500        # confere a letra da build 2x por segundo
BUILD_MS = 1_500            # depois de apertar a tecla da build, tempo para a letra mudar antes de tentar de novo
BUILD_PAUSA_MS = 30_000     # apertou 3 vezes e a letra não mudou: só tenta de novo depois disso
BUILD_SAIU_MS = 10_000      # o ícone vermelho sumiu por isso: saiu do boss (uma piscada no meio da luta não troca a build)
BUILD_SEM_LETRA_MS = 5_000  # letra não reconhecida (outra página) com o menu do jogo na tela: aperta mesmo assim
TOM_MAX = 0.12           # diferença máxima de cor para reconhecer a árvore da zona

RADAR_MAX_MS = 15_000    # sem ver a árvore dourada, é o máximo além de RadarMs que a fuga fica suspensa
BOSS_MIN = 0.85          # há uma caveira fixa ao lado do radar que chega a 72% com o ícone do boss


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
        self._a_salvo = False       # na base ou a caminho dela: gente no mapa não interrompe
        self._zona_inicio = ""      # zona no quadro que disparou o fluxo
        self._hostil = False        # o fluxo começou em mapa hostil: pode teleportar mesmo no horário de boss
        self._boss_viagem_ate = 0   # a caminho do boss: a árvore do mapa ainda pode estar na tela
        self._reativando = False
        self._ult_painel = 0
        self._ult_checagem = 0
        self._prio_atual = None
        self._auto_atual = False
        self._interrompido_por = None
        self._fora_de_foco = False
        self._foco_em = 0           # quando o jogo voltou ao primeiro plano
        self._sem_menu_desde = 0    # a faixa do suporte e o botão de menu sumiram juntos desde
        self._radar_inicio = 0      # ativou o suporte e espera o radar do mapa atualizar (0 = não espera)
        self._radar_desde = 0       # desde quando está no mapa (árvore dourada na tela sem interrupção)
        self._boss_ate = 0          # está no boss: até este instante, só a Morte e a ida ao boss rodam
        self._boss_icone = 0        # última vez que viu o ícone VERMELHO (o temporizador): está dentro do boss
        self._boss_visto = 0        # última vez que o ícone do boss estava na tela
        self._boss_olhada = 0
        self._zerar_build()
        self._so_inativo = False    # reativação: para assim que vir que o suporte já está ativo
        self._teleportou = False    # o último passo "base" apertou a tecla da base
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
        self._radar_inicio = 0
        self._zerar_build()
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
        self.busca.definir_altura(ch)          # REGRA: a escala das imagens acompanha a resolução do jogo
        self.busca.ignorar = self._parecidas()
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
            self._foco_em = agora_ms()
            with self.trava:
                for f in self.cfg.Fluxos:
                    f.desde = 0
        if self._foco_em and agora_ms() - self._foco_em < FOCO_MS:
            return
        x, y, w, hh = self.area_busca(h)
        if w <= 0 or hh <= 0:
            return
        with self.trava:
            fluxos = list(self.cfg.Fluxos)
        quadro = N.capturar(x, y, w, hh)
        agora = agora_ms()
        self._olhar_boss(quadro, x, y, agora)
        radar = self._radar_atualizando(self.zona(quadro, x, y), agora) if self._radar_inicio else False
        self._ajustar_build(quadro, x, y, agora)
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
                    if r.achou:
                        self._sem_menu_desde = 0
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
            if self._eh_ida_ao_boss(f):
                if agora < self._boss_viagem_ate:
                    f.desde = 0
                    f.estado = "indo para o boss"
                    continue
            elif f.Nome.lower() != "morte" and self._olhar_boss(quadro, x, y, agora, forcar=self._eh_fuga(f)) \
                    and not self._longe_do_boss(self.zona(quadro, x, y), agora):
                # REGRA: no boss, nenhum outro fluxo roda até o tempo acabar: não foge nem volta ao mapa pelo suporte.
                # A exceção é a árvore dourada: está num mapa hostil, e não onde o boss nasce, então pode teleportar
                f.desde = 0
                f.estado = f"boss, espera {self._falta_boss(agora)}"
                continue
            zona = self.zona(quadro, x, y) if self._eh_fuga(f) else ""
            if zona == "segura":
                # REGRA: a base é zona segura: gente no mapa não dispara a fuga (senão apertaria 1 sem parar).
                # Os outros fluxos seguem valendo: o Suporte continua conferindo se o modo está ativo.
                f.desde = 0
                f.estado = "na base, seguro"
                continue
            if radar and self._eh_fuga(f):
                # REGRA: acabou de chegar no mapa: o radar ainda mostra quem estava no lugar anterior
                f.desde = 0
                f.estado = "atualizando radar"
                continue
            if not f.desde:
                f.desde = agora
                self._sem_menu_desde = self._sem_menu_desde if f.Negar else 0
            if f.Negar and not self._ausencia_vale(quadro, x, y, agora):
                # carregando ou com uma janela por cima: a faixa some, mas o suporte continua ativo
                f.desde = 0
                f.estado = "tela sem menu"
                continue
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
            self._zona_inicio = self.zona(quadro, x, y)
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
            atual = self.cfg.Fluxos[prioridade] if prioridade < len(self.cfg.Fluxos) else None
        if self._chegou_no_boss(atual, hwnd, agora):
            return self._fluxo_boss() or Fluxo("Boss")
        cand = [g for g in maiores
                if g.Habilitado and g.Gatilho and not g.Negar and self.imagens_gatilho(g)
                and not (g.ultima and agora - g.ultima < g.Cooldown)
                and not (g.Olhar and agora - g.olhada < g.Olhar)
                and not ((self._a_salvo or self._radar_inicio) and self._eh_fuga(g))
                and not (agora < self._boss_viagem_ate and self._eh_ida_ao_boss(g))]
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
                zona = self.zona(quadro, x, y) if self._eh_fuga(g) else ""
                if zona == "segura":
                    self._a_salvo = True       # na base: segue o fluxo mesmo com gente no mapa
                    continue
                if (g.Nome.lower() != "morte" and not self._eh_ida_ao_boss(g) and self._olhar_boss(quadro, x, y, agora, forcar=True)
                        and not self._longe_do_boss(zona or self.zona(quadro, x, y), agora)):
                    continue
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
        self._a_salvo, self._hostil = self._zona_inicio == "segura", self._zona_inicio == "hostil"
        self._zona_inicio = ""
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
            self._reativando = self._so_inativo = reativar
            self._falhou = False
            ok = self._rodar(f.Nome, passos, 0)
            if self._interrompido_por:
                self.log(f"⏸ {f.Nome} interrompido: {self._interrompido_por.Nome} apareceu (tem prioridade)")
            elif ok:
                self.log(f"✔ {f.Nome} concluído")
                self.ao_status(f"{f.Nome}: concluído")
            elif self._falhou and self._eh_ida_ao_boss(f):
                # REGRA: não conseguir ir ao boss não é motivo para voltar à base
                self.log("   não foi para o boss: continua vigiando")
                self.ao_status("Não foi para o boss")
            elif self._falhou and automatico and self._preso_no_boss():
                # REGRA: no boss, um erro (na Morte, por exemplo) não leva de volta ao mapa
                self.log(f"   está no boss: não volta ao mapa, espera {self._falta_boss(agora_ms())}")
                self.ao_status("No boss")
            elif self._falhou and self.suporte_ativo():
                # REGRA: com o suporte ativo na tela não há o que recuperar
                self.log("✔ o suporte está ativo na tela: não precisa recuperar")
                self.ao_status("Suporte ativo")
                ok = True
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
            self._reativando = self._so_inativo = False
            f.desde = 0
            f.estado = ""
            self._prio_atual = None
            self._na_base = self._a_salvo = self._hostil = False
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

    # ------------------------------------------------ o suporte está mesmo desligado?
    def suporte_ativo(self):
        """True se a faixa do suporte está na tela agora."""
        troca, h = self.fluxo_de_troca(), self.jogo_em_foco()
        if not h or troca is None or not troca.Negar or not self.imagens_gatilho(troca):
            return False
        x, y, w, hh = self.area_busca(h)
        return w > 0 and hh > 0 and self.ver_gatilho(N.capturar(x, y, w, hh), troca, x, y).achou

    def _imagem_menu(self):
        """Imagem do 1º clique do fluxo do suporte: o botão de menu, que só aparece na tela normal do jogo."""
        troca = self.fluxo_de_troca()
        with self.trava:
            passos = list(troca.Passos) if troca else []
        return next((ler_passo(s)[1] for s in passos if ler_passo(s)[0] == "clicar"), "")

    def _ausencia_vale(self, quadro, x, y, agora):
        """A falta da faixa só prova que o suporte saiu se o jogo está na tela normal (botão de menu visível).
        Se o botão também sumiu por muito tempo, vale assim mesmo, para nunca ficar parado."""
        menu = self._imagem_menu()
        if not self.busca.existe(menu):
            return True
        if self.busca.procurar(quadro, menu, x, y, self.limiar, self.cfg.Escalas).score >= MENU_MIN:
            self._sem_menu_desde = 0
            return True
        self._sem_menu_desde = self._sem_menu_desde or agora
        return agora - self._sem_menu_desde >= SEM_MENU_MS

    def _ja_aberto(self, passos, i, hwnd):
        """O 1º clique abre o menu; se ele já está aberto, clicar de novo FECHARIA. Confere pela imagem seguinte."""
        if any(ler_passo(s)[0] == "clicar" for s in passos[:i]) or i + 1 >= len(passos):
            return False
        tipo, valor, _ = ler_passo(passos[i + 1])
        return tipo == "clicar" and self.busca.existe(valor) and self.procurar(hwnd, valor).achou

    def _repetir_clique(self, passos, i, profundidade):
        """O passo i não achou a imagem. Se o botão do passo anterior continua na tela, o clique pode não ter pego:
        clica nele mais uma vez e tenta de novo. -> True se deu certo."""
        if i == 0 or self._interrompido_por or self._abortar or self._falhou:
            return False
        tipo, valor, _ = ler_passo(passos[i - 1])
        alvo = alvo_rodizio(valor, self.contadores)[0] if tipo == "rodizio" else valor
        h = self.jogo_em_foco()
        if tipo not in ("clicar", "rodizio") or not h or not self.procurar(h, alvo).achou:
            return False
        self.log(f"   {rotulo(alvo)} continua na tela: clicando mais uma vez")
        return self._passo(passos[i - 1], h, profundidade) and self._passo(passos[i], h, profundidade)

    def _fotografar_erro(self, nome, passo):
        """Guarda a tela do jogo no momento do erro em erros\\ (só neste PC; ficam as 20 mais recentes)."""
        try:
            h = self.jogo_em_foco()
            if not h:
                return
            x, y, w, hh = self.area_busca(h)
            pasta = os.path.join(PASTA, "erros")
            os.makedirs(pasta, exist_ok=True)
            alvo = "".join(c if c.isalnum() else "-" for c in f"{nome} {descrever_passo(passo)}")
            arq = f"{time.strftime('%Y%m%d-%H%M%S')} {alvo}.png"
            if salvar_png(N.capturar(x, y, w, hh), os.path.join(pasta, arq)):
                self.log(f"   tela do erro guardada em erros: {arq}")
            for velha in sorted(os.listdir(pasta))[:-20]:
                os.remove(os.path.join(pasta, velha))
        except Exception as e:
            self.log(f"   não foi possível guardar a tela do erro: {e}")

    # ------------------------------------------------ radar
    def _radar_atualizando(self, zona, agora):
        """Depois de ativar o suporte: True até completar RadarMs seguidos no mapa (árvore dourada na tela).
        O tempo de viagem não conta. Sem reconhecer a árvore, libera a fuga em RADAR_MAX_MS."""
        self._radar_desde = (self._radar_desde or agora) if zona == "hostil" else 0
        if ((self._radar_desde and agora - self._radar_desde >= self.cfg.RadarMs)
                or agora - self._radar_inicio >= self.cfg.RadarMs + RADAR_MAX_MS):
            self._radar_inicio = self._radar_desde = 0
            self.log("radar atualizado: voltou a vigiar o mapa")
            return False
        return True

    # ------------------------------------------------ horário de boss
    # O ícone do boss tem duas cores: branco ("Incursão") = fora do boss, clica para ir;
    # vermelho ("Incursionando") = já está no boss, fica até o tempo acabar.
    def em_boss(self):
        return agora_ms() < self._boss_ate

    def _falta_boss(self, agora):
        falta = max(0, self._boss_ate - agora + 999) // 1000
        return f"{falta // 60}:{falta % 60:02d}"

    def _eh_ida_ao_boss(self, f):
        with self.trava:
            return any(ler_passo(s)[0] == "boss" for s in f.Passos)

    def _fluxo_boss(self):
        with self.trava:
            fluxos = list(self.cfg.Fluxos)
        return next((f for f in fluxos if self._eh_ida_ao_boss(f)), None)

    def _parecidas(self):
        """REGRA: a caveira com calendário é só o menu de horários do boss: não vale como ícone do boss."""
        c = self.cfg
        if not c.ImagemMenuBoss:
            return {}
        with self.trava:
            nomes = [c.ImagemBoss] + [n for f in c.Fluxos for t, v, _ in map(ler_passo, f.Passos) if t == "boss"
                                      for n in [v, *f.Gatilho.split(",")]]
        return {n.strip().lower(): c.ImagemMenuBoss for n in nomes if n.strip()}

    def _icone_vermelho(self, quadro, x, y, nome, r):
        """Os dois ícones do boss se confundem na busca (até 88%): quem decide é a cor dos pontos claros."""
        alt, larg = (max(1, round(v * r.escala)) for v in self.busca._modelo(nome).shape[:2])
        cx, cy = max(0, r.x - x - larg // 2), max(0, r.y - y - alt // 2)
        trecho = quadro[cy:cy + alt, cx:cx + larg].reshape(-1, 3)
        claros = trecho[trecho.max(axis=1) > 170]
        media = (claros if len(claros) >= 10 else trecho).astype(np.float64).mean(axis=0)
        return float(media[2] / max(1.0, media.sum())) >= BOSS_VERMELHO

    def _comecar_boss(self, agora):
        """Começa a contar o tempo. Se já está contando, não recomeça (ex.: morreu e voltou para o boss)."""
        if agora >= self._boss_ate:
            self._boss_ate = agora + self.cfg.BossSegundos * 1000
            self.log(f"   boss: fica até acabar, {self.cfg.BossSegundos / 60:g} min sem teleportar nem trocar de fluxo")
        self._boss_visto = agora

    def _preso_no_boss(self):
        """True se está no boss com o tempo contando (e não num mapa hostil)."""
        h = self.jogo_em_foco()
        return self.em_boss() and not (h and self._longe_do_boss(self.zona_agora(h), agora_ms()))

    def _chegou_no_boss(self, atual, hwnd, agora):
        """Durante um fluxo que sairia do lugar: True se o ícone vermelho apareceu e é preciso parar e ficar."""
        if atual is None or self._hostil or atual.Nome.lower() == "morte" or self._eh_ida_ao_boss(atual):
            return False
        x, y, w, h = self.area_busca(hwnd)
        if w <= 0 or h <= 0:
            return False
        quadro = N.capturar(x, y, w, h)
        return self._olhar_boss(quadro, x, y, agora) and not self._longe_do_boss(self.zona(quadro, x, y), agora)

    def _ir_ao_boss(self, imagem, tmo, hwnd):
        """Clica na Incursão até ela sair da tela (no máximo 3 vezes). O tempo do boss conta desde o 1º clique."""
        f = self._fluxo_boss()

        def na_tela(h):
            x, y, w, hh = self.area_busca(h)
            r = self.ver_gatilho(N.capturar(x, y, w, hh), f, x, y) if f and w > 0 and hh > 0 else Resultado()
            return r.nome if r.achou else ""

        for tentativa in range(3):
            alvo = na_tela(hwnd) or ("" if tentativa else imagem)
            if not alvo:
                return True                # saiu da tela: está viajando
            if not self._clicar_imagem("clicar", alvo, tmo, hwnd):
                # depois do 1º clique, não achar o botão quer dizer que a viagem começou (tela de carregamento)
                return tentativa > 0 and not self._interrompido_por and not self._abortar
            agora = agora_ms()
            self._boss_viagem_ate = agora + BOSS_VIAGEM_MS
            self._comecar_boss(agora)
            fim = agora + BOSS_CLIQUE_MS
            while agora_ms() < fim:
                h = self.jogo_em_foco() or hwnd
                if not self._pode_seguir(h):
                    return False
                if not na_tela(h):
                    return True
                time.sleep(0.1)
        self.log(f"   ⚠ {rotulo(imagem)} continua na tela depois de 3 cliques: pode faltar confirmar algo no jogo")
        return True

    def _olhar_boss(self, quadro, x, y, agora, forcar=False):
        """Quando o ícone vermelho aparece, começa a espera do boss (BossSegundos). O tempo conta da 1ª aparição e
        não recomeça enquanto o ícone continuar na tela. -> True se está na espera."""
        img = self.cfg.ImagemBoss
        if self._boss_ate and agora >= self._boss_ate:
            self._boss_ate = 0
            self.log("boss: o tempo acabou, voltou aos outros fluxos")
        if (forcar or agora - self._boss_olhada >= BOSS_OLHAR_MS) and self.cfg.BossSegundos > 0 and img and self._boas([img]):
            self._boss_olhada = agora
            r = self.busca.procurar(quadro, img, x, y, max(self.limiar, BOSS_MIN), self.cfg.Escalas)
            if r.achou and self._icone_vermelho(quadro, x, y, img, r):
                if not self._boss_visto or agora - self._boss_visto >= BOSS_SUMIU_MS:
                    self._comecar_boss(agora)
                self._boss_visto = self._boss_icone = agora
        return agora < self._boss_ate

    # ------------------------------------------------ página da build (7 = boss, 9 = farmar)
    def _zerar_build(self):
        self._build_quer = ""       # build que deveria estar ativa: "boss" ou "farm"
        self._build_olhada = self._build_apertou = self._build_sem_letra = self._build_tentativas = 0
        self._build_ok = False      # a letra na tela já confirmou a troca

    def build_na_tela(self, quadro):
        """"boss", "farm", "outra" (outra página) ou "" (nenhuma letra na tela).
        Com a lista de páginas aberta aparecem todas as letras, na ordem D C B A, e a atual fica embaixo do A da lista."""
        c = self.cfg
        achadas = [n for _, n, _ in self.busca.letras(quadro, [c.ImagemBuildBoss, c.ImagemBuildFarm])]
        if not achadas:
            return ""
        if c.ImagemBuildFarm in achadas and c.ImagemBuildBoss in achadas[achadas.index(c.ImagemBuildFarm):]:
            achadas = achadas[achadas.index(c.ImagemBuildBoss, achadas.index(c.ImagemBuildFarm)) + 1:]
            if not achadas:
                return "outra"
        return "boss" if achadas[-1] == c.ImagemBuildBoss else "farm"

    def build_agora(self, hwnd):
        x, y, w, h = self.area_busca(hwnd)
        return self.build_na_tela(N.capturar(x, y, w, h)) if w > 0 and h > 0 else ""

    def _ajustar_build(self, quadro, x, y, agora):
        """REGRA: dentro do boss (ícone vermelho com o temporizador na tela) usa a build de dano (7); saiu, volta para a
        de farmar (9), que é a do suporte.
        Só aperta se a letra na tela não for a certa, e confere a letra depois de apertar."""
        c = self.cfg
        if not (c.TeclaBoss and c.TeclaFarm and self.busca.existe(c.ImagemBuildBoss) and self.busca.existe(c.ImagemBuildFarm)):
            return
        dentro = (self.em_boss() and self._boss_icone and agora - self._boss_icone < BUILD_SAIU_MS
                  and not self._longe_do_boss(self.zona(quadro, x, y), agora))
        quer = "boss" if dentro else "farm"
        if quer != self._build_quer:
            self._zerar_build()
            self._build_quer = quer
        elif agora - self._build_olhada < BUILD_OLHAR_MS:
            return
        self._build_olhada = agora
        tecla, para = (c.TeclaBoss, "boss") if quer == "boss" else (c.TeclaFarm, "farmar")
        atual = self.build_na_tela(quadro)
        if atual == quer:
            if not self._build_ok:
                self.log(f"build de {para} ativa")
            self._build_ok, self._build_tentativas, self._build_sem_letra = True, 0, 0
            return
        if atual:
            self._build_sem_letra = 0
        else:
            # sem letra: carregando, janela aberta ou outra página. Só aperta se o jogo estiver na tela normal, e uma vez
            menu = self._build_ok or self._build_tentativas or not self._menu_na_tela(quadro, x, y)
            self._build_sem_letra = 0 if menu else self._build_sem_letra or agora
            if not self._build_sem_letra or agora - self._build_sem_letra < BUILD_SEM_LETRA_MS:
                return
        if self._build_apertou and agora - self._build_apertou < (BUILD_MS if self._build_tentativas % 3 else BUILD_PAUSA_MS):
            return
        if not N.tecla(tecla, c.DuracaoTecla):
            if not self._build_tentativas:
                self.log(f"✖ tecla da build desconhecida: {tecla}")
            self._build_tentativas, self._build_apertou = 3, agora
            return
        self._build_ok, self._build_apertou = False, agora
        self._build_tentativas += 1
        if self._build_tentativas == 1:
            self.log(f"apertou {tecla}: build de {para}" + ("" if atual else " (não reconheceu a letra atual)"))
        elif self._build_tentativas == 3:
            self.log(f"⚠ apertou {tecla} 3 vezes e a letra da build de {para} não apareceu: tenta de novo em {BUILD_PAUSA_MS // 1000} s")

    def _menu_na_tela(self, quadro, x, y):
        """O botão de menu aparece: o jogo está na tela normal (não carregando nem com uma janela por cima)."""
        return self.busca.existe("menu.png") and self.busca.procurar(quadro, "menu.png", x, y, self.limiar, self.cfg.Escalas).achou

    # ------------------------------------------------ base (zona segura)
    def confere_base(self):
        """True se há uma imagem boa da base para conferir; sem ela, tudo funciona como antes."""
        return bool(self.cfg.ImagemBase) and bool(self._boas([self.cfg.ImagemBase]))

    def zona(self, quadro, x, y):
        """"segura" (árvore verde), "hostil" (árvore dourada) ou "" (nenhuma na tela).
        As duas têm o mesmo desenho e se confundem na busca: quem decide é a cor do que foi encontrado."""
        imagens = [(nome, z) for nome, z in ((self.cfg.ImagemBase, "segura"), (self.cfg.ImagemHostil, "hostil"))
                   if nome and self._boas([nome])]
        for nome, _ in imagens:
            r = self.busca.procurar(quadro, nome, x, y, self.limiar, self.cfg.Escalas)
            if not r.achou:
                continue
            alt, larg = (max(1, round(v * r.escala)) for v in self.busca._modelo(nome).shape[:2])
            cx, cy = max(0, r.x - x - larg // 2), max(0, r.y - y - alt // 2)
            visto = tom(quadro[cy:cy + alt, cx:cx + larg])
            dif, z = min((float(np.linalg.norm(visto - tom(self.busca._modelo(n)))), z) for n, z in imagens)
            if dif <= TOM_MAX:
                return z
        return ""

    def zona_agora(self, hwnd):
        x, y, w, h = self.area_busca(hwnd)
        return self.zona(N.capturar(x, y, w, h), x, y) if w > 0 and h > 0 else ""

    def esta_na_base(self, hwnd):
        return self.zona_agora(hwnd) == "segura"

    def _longe_do_boss(self, zona, agora):
        """A árvore dourada mostra que está em mapa hostil, não onde o boss nasce (exceto durante a viagem até ele)."""
        return zona == "hostil" and agora >= self._boss_viagem_ate

    def _eh_fuga(self, f):
        """Fluxo que foge para a base quando algo aparece (o Mapa): chama o fluxo de troca."""
        troca = self.fluxo_de_troca()
        if f.Negar or troca is None or f is troca:
            return False
        with self.trava:
            passos = list(f.Passos)
        return any(ler_passo(s)[0] == "fluxo" and ler_passo(s)[1].lower() == troca.Nome.lower() for s in passos)

    def _ir_para_base(self, hwnd):
        """Aperta a tecla da base e espera chegar. Se já estiver na base, não aperta. Se continuar no mapa hostil,
        o teleporte foi cortado (ataque, CC): aperta de novo até sair. False se foi interrompido, a tecla é inválida
        ou continuou preso no mapa hostil (a recuperação tenta de novo)."""
        c = self.cfg
        conferir = self.confere_base()
        zona = self.zona_agora(hwnd)
        ja_estava = zona == "segura"
        longe = self._hostil or self._longe_do_boss(zona, agora_ms())
        if not ja_estava and self._auto_atual and self.em_boss() and not longe:
            # REGRA: nenhum fluxo automático teleporta no horário de boss: segue no mesmo mapa
            self.log(f"   horário de boss: não apertou {c.TeclaBase}, segue no mesmo mapa")
            return True
        if longe and self._boss_ate:
            # REGRA: a árvore dourada provou que não estava no boss: ao sair deste mapa, a espera não vale mais
            self._boss_ate = 0
            self.log("   não estava no boss: cancelou a espera")
        if not ja_estava and not N.tecla(c.TeclaBase, c.DuracaoTecla):
            self.log(f"   ✖ tecla da base desconhecida: {c.TeclaBase}")
            return False
        self.contadores["tp"] = int(self.contadores.get("tp", 0)) + 1
        self._salvar_estado()
        if ja_estava:
            self._na_base = self._a_salvo = True
            self.log(f"   já está na base: não apertou {c.TeclaBase}, segue o fluxo")
            return True
        self._teleportou = True
        self.log(f"   apertou {c.TeclaBase}: indo para a base (teleporte nº {self.contadores['tp']})")
        time.sleep(c.AtrasoTecla / 1000)
        if not conferir:
            self._na_base = True
            return True
        # REGRA: a caminho da base, o caixão ainda vale como morte (só depois de chegar ele vira lápide a recolher)
        self._a_salvo = True                   # já está fugindo: não recomeça a fuga no caminho
        inicio = apertou = ultimo_hostil = agora_ms()
        apertos = 1
        # REGRA: sem ver a árvore (carregando) desiste em 20 s; vendo a árvore dourada (CC, ataque) insiste até sair
        while agora_ms() - inicio < CHEGAR_BASE_MS or (agora_ms() - ultimo_hostil < 1_000 and agora_ms() - inicio < FUGA_MAX_MS):
            h = self.jogo_em_foco() or hwnd
            if not self._pode_seguir(h):
                return False
            zona = self.zona_agora(h)
            if zona == "hostil":
                ultimo_hostil = agora_ms()
            if zona == "segura":
                self._na_base = True
                self.log(f"   chegou na base ({(agora_ms() - inicio) / 1000:.1f} s)")
                return True
            if zona == "hostil" and agora_ms() - apertou >= REAPERTAR_MS:
                # REGRA: continua no mapa (árvore dourada): o teleporte não saiu, aperta a tecla de novo
                if not N.tecla(c.TeclaBase, c.DuracaoTecla):
                    return False
                apertou, apertos = agora_ms(), apertos + 1
                self.log(f"   ainda no mapa: apertou {c.TeclaBase} de novo ({apertos}ª vez)")
            time.sleep(0.1)
        if agora_ms() - ultimo_hostil < 1_000:
            # continua preso no mapa hostil: não abre o menu aqui; a recuperação aperta o 1 de novo
            self.log(f"   ✖ continua no mapa hostil depois de {apertos} teleportes em {(agora_ms() - inicio) // 1000} s")
            return False
        self._na_base = True
        self.log(f"   ⚠ não viu a árvore da base em {CHEGAR_BASE_MS // 1000} s: seguindo o fluxo mesmo assim")
        return True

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
            if r.achou and self._eh_ida_ao_boss(f) and self._icone_vermelho(quadro, x, y, n, r):
                continue                   # o ícone vermelho tem o mesmo desenho, mas diz que já está no boss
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
        troca = self.fluxo_de_troca()
        do_suporte = troca is not None and nome == troca.Nome
        for i, s in enumerate(passos, 1):
            h = self.jogo_em_foco()
            if not self._pode_seguir(h):
                return False
            if do_suporte and ler_passo(s)[0] in ("clicar", "rodizio"):
                if self._so_inativo and self.suporte_ativo():
                    self.log("   o suporte já está ativo na tela: nada a fazer")
                    return True
                if self._ja_aberto(passos, i - 1, h):
                    self.log(f"   {rotulo(ler_passo(s)[1])} já estava aberto")
                    continue
            if not (self._passo(s, h, profundidade) or (do_suporte and self._repetir_clique(passos, i - 1, profundidade))):
                if not self._interrompido_por and not self._abortar and not self._falhou:
                    self._falhou = True
                    self.log(f"✖ {nome} falhou no passo {i}: {descrever_passo(s)}")
                    self.ao_status(f"{nome}: falhou no passo {i}")
                    self._fotografar_erro(nome, s)
                return False
        if do_suporte and self.cfg.RadarMs > 0:
            self._radar_inicio, self._radar_desde = agora_ms(), 0
            self.log(f"   ao chegar no mapa, espera {self.cfg.RadarMs / 1000:g} s para o radar atualizar")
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
            # SEMPRE passa pela base antes de trocar de mapa: confirma que chegou + conta teleporte + espera atenta
            ms = valor if valor.isdigit() else "0"
            self._teleportou = False
            if not self._ir_para_base(hwnd):
                return False
            if not self._teleportou:
                # REGRA: a espera na base é depois de um teleporte; se já estava lá (ou o boss segurou), segue direto
                return True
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
            imagens = ler_rodizio(valor)[0]
            total = len(imagens)
            r = self._clicar_imagem("clicar", alvo, tmo, hwnd, silencioso=True)
            if r is True:
                if self._reativando:
                    self.log(f"   escolheu o mesmo mapa {rotulo(alvo)} ({i + 1}/{total})")
                else:
                    self.log(f"   trocou para o mapa {rotulo(alvo)} ({i + 1}/{total})")
                return True
            # REGRA: o mapa da vez não está na tela (ex.: já selecionado, com a borda laranja): escolhe outro da lista
            for k in range(1, total):
                if self._interrompido_por or self._abortar:
                    return False
                j = (i + k) % total
                if self._clicar_imagem("clicar", imagens[j], OUTRO_MAPA_MS, hwnd, silencioso=True) is True:
                    self.log(f"   não achou {rotulo(alvo)}: escolheu o mapa {rotulo(imagens[j])} ({j + 1}/{total})")
                    return True
            return False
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
        if tipo == "boss":
            return self._ir_ao_boss(valor, tmo, hwnd)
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
