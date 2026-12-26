"""Configuração: onde ficam os dados, os fluxos e os valores padrão."""
import json
import os
import shutil
import sys
from dataclasses import asdict, dataclass, field

from . import nativo as N

# .exe (arquivo único): dados em %APPDATA%\Noctis (config.json, estado.json, img\), criados na 1ª execução.
#   Se houver um config.json ao lado do .exe, usa essa pasta (modo portátil).
# Código-fonte (Noctis.pyw): tudo na própria pasta codigo\.
CONGELADO = getattr(sys, "frozen", False)
_APPDATA = os.environ.get("APPDATA") or os.path.expanduser("~")
if CONGELADO:
    _ao_lado = os.path.dirname(sys.executable)
    PASTA = _ao_lado if os.path.isfile(os.path.join(_ao_lado, "config.json")) else os.path.join(_APPDATA, "Noctis")
else:
    PASTA = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
PASTA_IMG = os.path.join(PASTA, "img")
PASTA_ANTERIOR = os.path.join(_APPDATA, "Bandeira")                    # dados de antes da troca de nome
PADRAO = os.path.join(getattr(sys, "_MEIPASS", ""), "padrao")          # dados padrão embutidos no .exe
ARQ_CONFIG = os.path.join(PASTA, "config.json")
ARQ_ESTADO = os.path.join(PASTA, "estado.json")                       # contadores (ex.: teleportes do rodízio)


@dataclass
class Fluxo:
    Nome: str = "Fluxo"
    Habilitado: bool = True
    Gatilho: str = ""
    Negar: bool = False          # dispara quando o gatilho NÃO está na tela
    Cooldown: int = 1200         # intervalo mínimo entre execuções (ms)
    Confirmar: int = 0           # a condição precisa durar isso antes de disparar (ms)
    Passos: list = field(default_factory=list)
    Olhar: int = 0               # confere o gatilho a cada X ms (0 = a cada leitura). Sem gatilho = roda a cada Cooldown

    def __post_init__(self):
        self.ultima = 0          # fim da última execução
        self.desde = 0           # desde quando a condição vale
        self.olhada = 0          # última conferência do gatilho
        self.cond = False        # resultado da última conferência
        self.score = 0.0         # semelhança da última conferência
        self.visto = False       # gatilho visível na última conferência
        self.estado = ""         # texto para o painel


@dataclass
class Configuracao:
    Janela: str = ""
    Area: str = ""               # x,y,w,h relativo ao jogo; vale para tudo
    Admin: bool = False
    Escalas: bool = True
    OcultarNaCaptura: bool = True
    LigarAoAbrir: bool = False   # já começa ativo (loop eterno sem precisar apertar F8)
    # qualquer erro num fluxo (imagem não achada etc.) roda estes passos e o fluxo tenta de novo
    AoFalhar: list = field(default_factory=lambda: ["fluxo|Suporte"])   # erro = base (1) + próximo mapa
    Intervalo: int = 60
    Precisao: int = 80           # semelhança mínima (%)
    Timeout: int = 1500
    DuracaoTecla: int = 30
    AtrasoTecla: int = 20
    AtrasoClique: int = 40
    HkToggle: str = "F8"
    HkRodar: str = "F9"
    HkConfig: str = "F10"
    TeclaBase: str = "1"         # tecla que leva à base (usada pelo passo "base")
    EsperaBase: int = 10000      # depois de teleportar e chegar na base, espera isso antes de seguir o fluxo (ms)
    ImagemBase: str = "base.png"  # árvore verde: base, zona segura; vazio = não confere
    ImagemHostil: str = "hostil.png"  # mesma árvore, dourada: mapa hostil
    ImagemBoss: str = "boss.png"  # ícone do horário de boss; vazio = não confere
    ImagemMenuBoss: str = "menu_boss.png"   # menu de horários do boss (caveira com calendário): sempre na tela, é ignorado
    TeclaBoss: str = "7"         # página da build de dano, para o horário de boss (vazio = não troca)
    TeclaFarm: str = "9"         # página da build de farmar, no resto do tempo (vazio = não troca)
    ImagemBuildBoss: str = "build_boss.png"   # letra que aparece com a build do boss ativa (A)
    ImagemBuildFarm: str = "build_farm.png"   # letra que aparece com a build de farmar ativa (C)
    RadarMs: int = 5000          # ao chegar no mapa, espera o radar atualizar antes de poder fugir (0 = desligado)
    BossSegundos: int = 600      # no boss, nenhum outro fluxo roda por esse tempo, fora a Morte (0 = desligado)
    Versao: int = 0              # versão dos dados (ver atualizar_config)
    Fluxos: list = field(default_factory=list)

    def salvar(self):
        d = asdict(self)
        with open(ARQ_CONFIG, "w", encoding="utf-8") as f:
            json.dump(d, f, ensure_ascii=False, indent=2)



def fluxo_boss():
    return Fluxo("Boss", True, "incursao.png,ir_boss.png", False, 5000, 0, ["boss|incursao.png|3000"])


def fluxos_padrao():
    # a ordem é a prioridade: Morte interrompe os demais; Mapa interrompe o Suporte
    return [
        Fluxo("Morte", True, "reviver.png", False, 0, 0,
              ["clicar|reviver.png", "clicar|caixao.png|6000", "clicar|recuperar.png|3000", "clicar|confirmar.png|3000"]),
        Fluxo("Mapa", True, "bandeira.png", False, 0, 0,
              ["fluxo|Suporte"]),
        Fluxo("Suporte", True, "suporte_ativo.png", True, 0, 0,
              ["base|0", "clicar|menu.png|20000", "clicar|suporte.png|3000", "clicar|cinco.png|3000",
               "rodizio|mapa_vale.png,mapa_habitacoes.png,mapa_pedreira.png@tp/1|3000",
               "clicar|executar.png|3000", "esperarimg|suporte_ativo.png|5000"]),
    ]


def _de_dict(d):
    campos = Configuracao.__dataclass_fields__
    c = Configuracao(**{k: v for k, v in d.items() if k in campos and k != "Fluxos"})
    cf = Fluxo.__dataclass_fields__
    c.Fluxos = [Fluxo(**{k: v for k, v in f.items() if k in cf}) for f in d.get("Fluxos", [])]
    return c


def _copiar_faltantes(origem):
    """Copia config, contadores e imagens que ainda não existem na pasta de dados (nunca sobrescreve)."""
    for nome in ("config.json", "estado.json"):
        orig, dest = os.path.join(origem, nome), os.path.join(PASTA, nome)
        if os.path.isfile(orig) and not os.path.exists(dest):
            shutil.copy2(orig, dest)
    imagens = os.path.join(origem, "img")
    if os.path.isdir(imagens):
        for nome in os.listdir(imagens):
            orig, dest = os.path.join(imagens, nome), os.path.join(PASTA_IMG, nome)
            if os.path.isfile(orig) and not os.path.exists(dest):
                shutil.copy2(orig, dest)


def preparar_dados():
    """.exe: na 1ª execução traz os dados do nome anterior; depois completa com o padrão embutido."""
    os.makedirs(PASTA_IMG, exist_ok=True)
    if not CONGELADO:
        return
    if not os.path.exists(ARQ_CONFIG):
        _copiar_faltantes(PASTA_ANTERIOR)
    _copiar_faltantes(PADRAO)


VERSAO_DADOS = 8


def atualizar_config(c):
    """Uma vez por versão: tira as esperas fixas antigas da config já salva. -> True se mudou algo.
    Elas deixaram de ser necessárias: a árvore confirma a chegada na base e o menu é clicado assim que aparece."""
    if c.Versao >= VERSAO_DADOS:
        return False
    if c.Versao < 2:
        if c.EsperaBase == 15000:        # o padrão antigo; um valor escolhido por você é mantido
            c.EsperaBase = 0
        for f in c.Fluxos:
            f.Cooldown = 0
            f.Passos = ["clicar|menu.png|10000" if s == "clicar|menu.png" else s for s in f.Passos]
    if c.Versao < 3 and not any(f.Nome.lower() == "boss" for f in c.Fluxos):
        # a Incursão vem antes da fuga, mas depois da Morte se ela for a primeira
        primeiro_e_morte = bool(c.Fluxos) and c.Fluxos[0].Nome.lower() == "morte"
        c.Fluxos.insert(1 if primeiro_e_morte else 0, fluxo_boss())
    if c.Versao < 4:
        if c.BossSegundos == 240:        # o padrão antigo; um valor escolhido por você é mantido
            c.BossSegundos = 540
        for f in c.Fluxos:
            if f.Gatilho.strip() == "incursao.png":
                f.Gatilho = "incursao.png,ir_boss.png"
    if c.Versao < 5 and c.EsperaBase == 0:
        c.EsperaBase = 5000              # espera 5 s na base depois de teleportar; um valor escolhido por você é mantido
    if c.Versao < 6 and c.EsperaBase == 5000:
        c.EsperaBase = 10000             # passou para 10 s; um valor escolhido por você é mantido
    if c.Versao < 7:
        # o gatilho da fuga (bandeira no radar) só confirma que há alguém: não é para clicar nele, é para teleportar
        for f in c.Fluxos:
            gatilho = {g.strip().lower() for g in f.Gatilho.split(",") if g.strip()}
            if f.Negar or not gatilho or not any(s.split("|")[0].strip().lower() == "fluxo" for s in f.Passos):
                continue
            f.Passos = [s for s in f.Passos if not (s.split("|")[0].strip().lower() in ("clicar", "clicaropc")
                                                     and len(s.split("|")) > 1 and s.split("|")[1].strip().lower() in gatilho)]
    if c.Versao < 8 and c.BossSegundos == 540:
        c.BossSegundos = 600             # passou para 10 min; um valor escolhido por você é mantido
    c.Versao = VERSAO_DADOS
    return True


def carregar_config():
    """-> (Configuracao, origem). Sem config.json legível, usa os fluxos padrão."""
    preparar_dados()
    c, origem = None, "padrão"
    try:
        with open(ARQ_CONFIG, encoding="utf-8-sig") as f:
            c = _de_dict(json.load(f))
        origem = "config.json"
    except FileNotFoundError:
        pass
    except Exception:
        # config ilegível: guarda uma cópia antes de recriar, para não perder os ajustes
        shutil.copy2(ARQ_CONFIG, ARQ_CONFIG + ".invalido")
    c = c or Configuracao()
    if not c.Fluxos:
        c.Fluxos = fluxos_padrao()
    if os.path.isfile(ARQ_CONFIG) and c.Versao < VERSAO_DADOS:
        shutil.copy2(ARQ_CONFIG, ARQ_CONFIG + f".v{c.Versao}.bak")
    atualizar_config(c)
    c.Janela = N.normalizar_processo(c.Janela)
    c.salvar()
    return c, origem
