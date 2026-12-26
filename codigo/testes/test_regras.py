"""Confere as regras do Noctis, com relógio e jogo simulados (nada é clicado de verdade).

1) o código das regras é igual ao da ferramenta original (motor_original.txt), fora o que está em ALTERADAS;
2) sem a imagem da base, os dois motores fazem as mesmas ações, na mesma ordem;
3) com a imagem da base, vale a regra da zona segura;
4) com o suporte ativo, nenhum fluxo de erro começa;
5) no boss, nenhum outro fluxo roda até o tempo acabar; a Incursão (ícone branco) leva ao boss;
6) a árvore verde (zona segura) e a dourada (hostil) não se confundem;
7) ao chegar no mapa, espera o radar atualizar antes de poder fugir.

Uso: py testes\\test_regras.py
"""
import ast
import dataclasses
import json
import os
import sys
import types

AQUI = os.path.dirname(os.path.abspath(__file__))
CODIGO = os.path.dirname(AQUI)
sys.path.insert(0, CODIGO)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import cv2
import numpy as np

import noctis
from noctis import config, motor, nativo as N, passos, visao

# partes trocadas de propósito: só local dos arquivos e importação das versões antigas
FORA = {"_ler_ini", "_importar_ini", "preparar_dados", "carregar_config"}
# mudadas de propósito pelas regras da zona segura (a árvore da base) e do suporte já ativo
ALTERADAS = {"Configuracao", "Motor.ativo", "Motor.__init__", "Motor._tick", "Motor._quem_interrompe", "Motor.executar", "Motor._passo",
             "Motor._rodar", "Motor.ver_gatilho", "Motor.area_busca", "Buscador.__init__", "Buscador.procurar", "Buscador._modelo", "Buscador.esquecer", "fluxos_padrao", "rotulo", "descrever_passo", "TIPOS_IMAGEM", "NOMES_MAPAS", "AUSENTE_MS"}
CONSTANTES = {"AUSENTE_MS", "PARADO_MS", "PARADO_MAX_MS", "TIPOS_IMAGEM", "ESCALAS", "NOMES_MAPAS"}


def original():
    with open(os.path.join(AQUI, "motor_original.txt"), encoding="utf-8") as f:
        return f.read()


def definicoes(fonte):
    """{nome: código normalizado} de funções, métodos e constantes, sem docstrings."""
    out = {}

    def guardar(prefixo, corpo):
        for no in corpo:
            if isinstance(no, ast.ClassDef):
                guardar(no.name + ".", no.body)
                campos = [ast.dump(c) for c in no.body if isinstance(c, (ast.AnnAssign, ast.Assign))]
                out[no.name] = "\n".join(campos)
            elif isinstance(no, ast.FunctionDef):
                if no.body and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant):
                    no.body = no.body[1:] or [ast.Pass()]
                out[prefixo + no.name] = ast.dump(no)
            elif not prefixo and isinstance(no, ast.Assign) and getattr(no.targets[0], "id", "") in CONSTANTES:
                out[no.targets[0].id] = ast.dump(no)

    guardar("", ast.parse(fonte).body)
    return out


def comparar_codigo():
    antes = {k: v for k, v in definicoes(original()).items() if k not in FORA | ALTERADAS}
    depois = {}
    for m in (config, passos, visao, motor):
        with open(m.__file__, encoding="utf-8") as f:
            depois.update(definicoes(f.read()))
    # única diferença permitida: o exemplo no texto de ajuda do passo "base"
    antes = {k: v.replace("use base|15000 (ms", "use base|0 (ms") for k, v in antes.items()}
    diferentes = sorted(k for k in antes if antes[k] != depois.get(k))
    assert not diferentes, f"regras diferentes do original: {diferentes}"
    return len(antes)


# ------------------------------------------------------------------ cenários

MENUS = {"menu.png"}
MAPAS = {"mapa_vale.png", "mapa_habitacoes.png", "mapa_pedreira.png"}
JANELAS = {"suporte.png", "cinco.png", "executar.png"} | MAPAS


class Relogio:
    """Tempo simulado: sleep só avança o relógio, então os dois motores veem exatamente os mesmos instantes."""

    def __init__(self):
        self.t = 1000.0

    def monotonic(self):
        self.t += 0.001
        return self.t

    def sleep(self, s):
        self.t += s


def simular(mod, cenario, segundos=60):
    """Roda o laço do motor com a tela simulada e devolve [(instante, ação)]."""
    rel, acoes, tela = Relogio(), [], set(cenario.get("tela", ()))
    agenda = sorted(cenario.get("agenda", {}).items())
    falha = set(cenario.get("nunca", ()))
    viagem = []              # instante em que chega na base

    def agora():
        while agenda and rel.t - 1000 >= agenda[0][0]:
            poe, tira = agenda.pop(0)[1]
            tela.update(poe)
            tela.difference_update(tira)
        if viagem and rel.t >= viagem[0]:
            viagem.clear()
            tela.add("base.png")
            tela.discard("hostil.png")
            tela.update(MENUS - falha)
            tela.difference_update(JANELAS)

    def registrar(a):
        acoes.append((round(rel.t - 1000, 2), a))

    nativo = types.SimpleNamespace(**{k: getattr(N, k) for k in dir(N) if not k.startswith("__")})
    nativo.GetForegroundWindow = lambda: 1
    nativo.capturar = lambda *a: np.zeros((10, 10, 3), np.uint8)
    nativo.pos_mouse = lambda: (0, 0)
    nativo.mover_mouse = lambda *a: None

    build = {"letra": cenario.get("build", ""), "muda": []}

    def tecla(nome, ms=30):
        registrar("tecla " + nome)
        if nome in ("7", "9") and "build" in cenario:
            if not cenario.get("build_travada"):
                build["muda"] = [(rel.t + 0.4, "boss" if nome == "7" else "farm")]
            return True
        if cenario.get("teclas_perdidas", 0) > 0:   # o teleporte foi cortado: continua no mapa
            cenario["teclas_perdidas"] -= 1
            return True
        tela.discard("suporte_ativo.png")        # ir para a base desliga o suporte
        tela.discard("bandeira.png")             # saiu do mapa: o radar não mostra mais quem estava lá
        if "viagem" not in cenario:
            tela.update(MENUS - falha)
        if "viagem" in cenario and not viagem:     # apertar de novo durante a viagem não a recomeça
            viagem[:] = [rel.t + cenario["viagem"]]
        return True

    nativo.tecla = tecla
    guardados = mod.N, mod.time
    mod.N, mod.time = nativo, rel

    with open(os.path.join(CODIGO, "config.json"), encoding="utf-8") as f:
        dados = json.load(f)
    dados["ImagemBase"] = cenario.get("base", "")
    dados["ImagemBoss"] = cenario.get("boss", "")
    dados["RadarMs"] = cenario.get("radar", 0)
    if "espera_base" in cenario:
        dados["EsperaBase"] = cenario["espera_base"]
    if "build" not in cenario:
        dados["TeclaBoss"] = dados["TeclaFarm"] = ""     # os outros cenários não tratam da troca de build
    if cenario.get("incursao"):
        dados["Fluxos"].insert(0, dataclasses.asdict(config.fluxo_boss()))
    de_dict = getattr(mod, "_de_dict", config._de_dict)

    class Teste(mod.Motor):
        def _laco(self): pass                        # sem thread: o teste chama _tick
        def _salvar_estado(self): pass
        def _fotografar_erro(self, nome, passo): pass
        @staticmethod
        def _ler_estado(): return {"tp": 0}
        def jogo_em_foco(self): return 1
        def area_busca(self, h): return 0, 0, 10, 10
        def imagens_lapide(self): return ["caixao.png"]

        def zona(self, quadro, x, y):
            agora()
            return "" if not cenario.get("base") else "segura" if "base.png" in tela else "hostil" if "hostil.png" in tela else ""

        def _boas(self, nomes): return nomes
        def _icone_vermelho(self, quadro, x, y, nome, r): return nome == "boss.png"

        def _clique(self, x, y):
            nome = self.ultima
            registrar("clique " + nome)
            perdidos = cenario.get("perde", {})
            if perdidos.get(nome, 0) > 0:            # o jogo não registrou o clique
                perdidos[nome] -= 1
                return
            if nome == "menu.png":                   # abre ou FECHA o menu
                tela.symmetric_difference_update({"suporte.png"} - falha)
            if nome == "incursao.png":               # vai para o boss
                agenda.append((rel.t - 1000 + cenario.get("carrega", 0), ((), {nome, "suporte_ativo.png"})))
                agenda.sort(key=lambda a: a[0])
            if nome == "suporte.png": tela.discard(nome); tela.update({"cinco.png"} - falha)
            if nome == "cinco.png": tela.update(MAPAS - falha)
            if nome in MAPAS: tela.update({"executar.png"} - falha)
            if nome == "bandeira.png" and "viagem" not in cenario: tela.discard(nome); tela.update(MENUS - falha)
            if nome == "menu.png" and cenario.get("menu_cobre"): tela.discard("base.png")
            if nome == "executar.png":
                tela.difference_update(JANELAS)
                tela.add("suporte_ativo.png")
                if "viagem" in cenario: tela.difference_update({"base.png", "bandeira.png"})
                for em, muda in cenario.get("chegada", {}).items():      # segundos depois de Executar
                    agenda.append((rel.t - 1000 + em, muda))
                agenda.sort(key=lambda a: a[0])
            if nome == "caixao.png": tela.update({"recuperar.png", "confirmar.png"})
            if nome == "confirmar.png": tela.difference_update({"caixao.png", "reviver.png", "recuperar.png", "confirmar.png"})

    try:
        m = Teste(de_dict(dados), ao_log=lambda s: registrar("log " + s))

        def procurar(quadro, nome, *a):
            agora()
            r = mod.Resultado(nome in tela, 5, 5, 1.0 if nome in tela else 0.1)
            if r.achou:
                m.ultima = nome
            return r

        def letras(quadro, nomes):
            agora()
            if build["muda"] and rel.t >= build["muda"][0][0]:
                build["letra"] = build["muda"].pop()[1]
            some = tela & {"carregando"}
            return [] if some or not build["letra"] else [(1, nomes[0] if build["letra"] == "boss" else nomes[1], 1.0)]

        if "build" in cenario:
            m.busca.letras, m.busca.existe = letras, lambda nome: True
        m.busca.procurar = procurar
        m.ativo = True
        while rel.t - 1000 < segundos:
            agora()
            m._tick()
            rel.sleep(m.cfg.Intervalo / 1000)
    finally:
        mod.N, mod.time = guardados
    return acoes


CENARIOS = {
    "bandeira no radar": {"tela": {"bandeira.png", "suporte_ativo.png"}},
    "três fugas (rodízio)": {"tela": {"bandeira.png", "suporte_ativo.png"},
                             "agenda": {15: ({"bandeira.png"}, ()), 30: ({"bandeira.png"}, ())}},
    "saiu do suporte": {"tela": MENUS | {"suporte_ativo.png"}, "agenda": {10: ((), {"suporte_ativo.png"})}},
    "morreu": {"tela": MENUS | {"suporte_ativo.png"}, "agenda": {10: ({"reviver.png", "caixao.png"}, ())}},
    "morreu durante a fuga": {"tela": {"bandeira.png"}, "nunca": {"menu.png"}, "ate": 5,   # depois disso o suporte volta em tempos diferentes, de propósito
                              "agenda": {5: ({"reviver.png", "caixao.png"}, ())}},
    "nada acontece": {"tela": {"suporte_ativo.png"}},
}


def comparar_cenarios():
    antigo = types.ModuleType("noctis._original")
    antigo.__package__ = "noctis"
    antigo.__file__ = motor.__file__
    sys.modules[antigo.__name__] = antigo
    exec(compile(original(), "motor_original", "exec"), antigo.__dict__)
    for nome, c in CENARIOS.items():
        a, b = simular(antigo, c), simular(motor, c)
        a, b = so_acoes(a)[:c.get("ate")], so_acoes(b)[:c.get("ate")]
        assert a == b, f"{nome}:\n  antes  {a}\n  depois {b}"
        feitas = a
        assert feitas or nome == "nada acontece", f"{nome}: o cenário não exercitou nada"
        print(f"  igual  {nome}: {len(feitas)} ações  {', '.join(dict.fromkeys(feitas))[:150]}")


# ------------------------------------------------------------------ zona segura

def so_acoes(acoes):
    return [a for _, a in acoes if not a.startswith("log ")]


def zona_segura():
    base = {"base": "base.png", "viagem": 6}       # teleporte demora 6 s; a bandeira continua na tela na base
    caminho = ["clique menu.png", "clique suporte.png", "clique cinco.png"]

    # foge uma vez, espera chegar e segue o fluxo, mesmo com gente aparecendo no mapa o tempo todo
    r = simular(motor, {**base, "tela": {"bandeira.png", "suporte_ativo.png"}})
    a = so_acoes(r)
    assert a == ["tecla 1", *caminho, "clique mapa_vale.png", "clique executar.png"], a
    t = {x: i for i, x in r if not x.startswith("log ")}
    assert t["clique menu.png"] - t["tecla 1"] >= 6, "abriu o menu antes de chegar na base"
    print("  ok  foge com gente na base: aperta 1 uma vez, espera chegar e segue")

    # parado na base, suporte ativo, gente no mapa: não faz nada
    a = so_acoes(simular(motor, {**base, "tela": {"base.png", "bandeira.png", "suporte_ativo.png"} | MENUS}))
    assert a == [], a
    print("  ok  na base com suporte ativo: ignora gente no mapa")

    # na base, com gente, o suporte sai: reativa sem apertar 1
    a = so_acoes(simular(motor, {**base, "tela": {"base.png", "bandeira.png", "suporte_ativo.png"} | MENUS,
                                 "agenda": {10: ((), {"suporte_ativo.png"})}}))
    assert a == [*caminho, "clique mapa_vale.png", "clique executar.png"], a
    print("  ok  na base sem suporte: reativa o suporte sem apertar 1")

    # o menu aberto cobre a árvore: a fuga não pode recomeçar no meio do fluxo
    a = so_acoes(simular(motor, {**base, "menu_cobre": True, "tela": {"base.png", "bandeira.png"} | MENUS}, 30))
    assert a == [*caminho, "clique mapa_vale.png", "clique executar.png"], a
    print("  ok  menu cobrindo a árvore: não volta a apertar 1")

    # erro já na base: tenta o próximo mapa sem apertar 1 de novo
    a = so_acoes(simular(motor, {**base, "tela": {"bandeira.png", "suporte_ativo.png"}, "nunca": {"mapa_vale.png"}}))
    assert a.count("tecla 1") == 1 and a[-2:] == ["clique mapa_habitacoes.png", "clique executar.png"], a
    print("  ok  erro na base: vai para o próximo mapa sem apertar 1 de novo")

    # morrer a caminho da base continua tendo prioridade
    a = so_acoes(simular(motor, {**base, "tela": {"bandeira.png", "suporte_ativo.png"},
                                 "agenda": {3: ({"reviver.png", "caixao.png"}, ())}}))
    assert a[:4] == ["tecla 1", "clique caixao.png", "clique recuperar.png", "clique confirmar.png"], a
    assert a[-1] == "clique executar.png" and a.count("tecla 1") <= 2, a
    print("  ok  morreu a caminho da base: a Morte assume")

    # a árvore nunca aparece: avisa e segue, sem ficar apertando 1
    r = simular(motor, {"base": "base.png", "tela": {"bandeira.png", "suporte_ativo.png"}})
    a = so_acoes(r)
    assert a.count("tecla 1") == 1 and a[-1] == "clique executar.png", a
    assert any("não viu a árvore" in x for _, x in r)
    print("  ok  árvore não reconhecida: avisa e segue o fluxo")

    # teleportou: chega na base em 6 s, espera mais 5 s e só então abre o menu
    r = simular(motor, {**base, "espera_base": 5000, "tela": {"bandeira.png", "suporte_ativo.png"}})
    t = {x: i for i, x in r if not x.startswith("log ")}
    assert 11 <= t["clique menu.png"] - t["tecla 1"] <= 12.5 and any("esperou 5 s" in x for _, x in r), t
    print(f"  ok  teleportou: esperou 5 s na base (menu {t['clique menu.png'] - t['tecla 1']:.1f} s depois do 1)")

    # padrão novo: espera 10 s na base
    assert config.Configuracao().EsperaBase == 10000
    r = simular(motor, {**base, "espera_base": 10000, "tela": {"bandeira.png", "suporte_ativo.png"}})
    t = {x: i for i, x in r if not x.startswith("log ")}
    assert 16 <= t["clique menu.png"] - t["tecla 1"] <= 17.5 and any("esperou 10 s" in x for _, x in r), t
    print(f"  ok  teleportou: esperou 10 s na base (menu {t['clique menu.png'] - t['tecla 1']:.1f} s depois do 1)")

    # já estava na base: não teleporta e não espera
    r = simular(motor, {**base, "espera_base": 5000, "tela": {"base.png", "bandeira.png", "suporte_ativo.png"} | MENUS,
                        "agenda": {10: ((), {"suporte_ativo.png"})}})
    assert "tecla 1" not in so_acoes(r) and not any("esperou" in x for _, x in r), r
    print("  ok  já estava na base: segue sem esperar")

    # o mapa da vez não aparece (já selecionado, com outra cor): escolhe o próximo sem voltar à base (falha das 10:39)
    r = simular(motor, {**base, "tela": {"hostil.png", "suporte_ativo.png"} | MENUS, "nunca": {"mapa_vale.png"},
                        "agenda": {10: ((), {"suporte_ativo.png"})}}, 40)
    a = so_acoes(r)
    assert a == [*caminho, "clique mapa_habitacoes.png", "clique executar.png"] and not any("recuperação" in x for _, x in r), a
    print("  ok  mapa da vez não está na tela: escolhe outro e segue")

    # o teleporte é cortado 2 vezes (atacado no mapa hostil): aperta de novo até sair (falha das 09:51 e 09:56)
    r = simular(motor, {**base, "viagem": 3, "teclas_perdidas": 2, "tela": {"bandeira.png", "suporte_ativo.png", "hostil.png"}}, 60)
    t = [i for i, x in r if x == "tecla 1"]
    assert len(t) == 3 and 3.9 <= t[1] - t[0] <= 4.5 and 3.9 <= t[2] - t[1] <= 4.5, t
    assert so_acoes(r)[-1] == "clique executar.png", so_acoes(r)
    print(f"  ok  teleporte cortado: apertou 1 de novo aos {t[1] - t[0]:.0f} s e aos {t[2] - t[0]:.0f} s e chegou")

    # CC por 30 s na zona hostil: não desiste em 20 s nem abre o menu no mapa; insiste até teleportar
    r = simular(motor, {**base, "viagem": 3, "teclas_perdidas": 7, "tela": {"bandeira.png", "suporte_ativo.png", "hostil.png"}}, 90)
    t = [i for i, x in r if x == "tecla 1"]
    a = so_acoes(r)
    assert len(t) == 8 and not any("mesmo assim" in x for _, x in r), (t, r)
    assert a.index("clique menu.png") > a.index("tecla 1") and r[[x for _, x in r].index("clique menu.png")][0] > t[-1], a
    print(f"  ok  CC na zona hostil: apertou 1 {len(t)} vezes em {t[-1] - t[0]:.0f} s e só abriu o menu na base")

    # preso de vez no mapa hostil: não abre o menu lá dentro
    r = simular(motor, {**base, "teclas_perdidas": 999, "tela": {"bandeira.png", "suporte_ativo.png", "hostil.png"}}, 150)
    a = so_acoes(r)
    i = next((k for k, (_, x) in enumerate(r) if "continua no mapa hostil" in x), None)
    assert i is not None, r[-20:]
    assert "clique menu.png" not in [x for _, x in r[:i]], a
    print("   ", r[i][1].removeprefix("log ").strip())
    print("  ok  preso no mapa hostil: não abre o menu lá, tenta de novo pela recuperação")

    # fuga: a bandeira só confirma que há alguém no radar: não clica nela, aperta 1 na hora
    r = simular(motor, {**base, "tela": {"suporte_ativo.png", "hostil.png"} | MENUS, "agenda": {5: ({"bandeira.png"}, ())}}, 20)
    t = {x: i for i, x in reversed(r) if not x.startswith("log ")}
    assert t["tecla 1"] - 5 < 0.3 and "clique bandeira.png" not in t, t
    print(f"  ok  fuga: não clicou na bandeira e apertou 1 {t['tecla 1'] - 5:.2f} s depois dela aparecer")
    c = config.Configuracao(Versao=6, Fluxos=[config.Fluxo("Mapa", Gatilho="bandeira.png",
                                                           Passos=["clicaropc|bandeira.png", "tecla|1", "fluxo|Suporte"])])
    config.atualizar_config(c)
    assert c.Fluxos[0].Passos == ["tecla|1", "fluxo|Suporte"], c.Fluxos[0].Passos

    # morre enquanto o teleporte não sai: a Morte assume na hora, sem esperar os 20 s
    r = simular(motor, {**base, "teclas_perdidas": 99, "tela": {"bandeira.png", "suporte_ativo.png", "hostil.png"},
                        "agenda": {8: ({"caixao.png"}, ())}}, 30)
    t = next(i for i, x in r if x == "clique caixao.png")
    assert t < 10, (t, so_acoes(r))
    print(f"  ok  morreu a caminho da base: percebeu em {t - 8:.1f} s pelo caixão")


# ------------------------------------------------------------------ suporte já ativo

def suporte_ativo():
    menu = ["clique menu.png", "clique suporte.png", "clique cinco.png"]
    ativo = MENUS | {"suporte_ativo.png"}

    # tela de carregamento: a faixa e o menu somem juntos por 20 s e voltam
    a = so_acoes(simular(motor, {"tela": ativo, "agenda": {10: ((), ativo), 30: (ativo, ())}}))
    assert a == [], a
    print("  ok  carregamento de 20 s: não acha que o suporte saiu")

    # a faixa some sozinha por 3 s (notificação por cima)
    a = so_acoes(simular(motor, {"tela": ativo, "agenda": {10: ((), {"suporte_ativo.png"}), 13: ({"suporte_ativo.png"}, ())}}))
    assert a == [], a
    print("  ok  faixa coberta por 3 s: não faz nada")

    # a faixa volta no meio da reativação: para na hora, sem erro e sem apertar 1
    r = simular(motor, {"tela": ativo, "nunca": {"cinco.png"},
                        "agenda": {10: ((), {"suporte_ativo.png"}), 16: ({"suporte_ativo.png"}, ())}})
    a = so_acoes(r)
    assert "tecla 1" not in a and not any("recuperação" in x for _, x in r), r
    print("  ok  faixa volta durante a reativação: não entra no fluxo de erro")

    # erro de verdade, mas com o suporte ativo na tela no fim
    r = simular(motor, {"tela": ativo, "nunca": {"executar.png"},
                        "agenda": {10: ((), {"suporte_ativo.png"}), 18: ({"suporte_ativo.png"}, ())}})
    assert "tecla 1" not in so_acoes(r), r
    print("  ok  falhou com o suporte ativo: não recupera nem aperta 1")

    # menu já aberto: clicar nele fecharia
    a = so_acoes(simular(motor, {"tela": MENUS | {"suporte.png"}}))
    assert a == ["clique suporte.png", "clique cinco.png", "clique mapa_vale.png", "clique executar.png"], a
    print("  ok  menu já aberto: não clica nele de novo")

    # clique que o jogo não registrou
    a = so_acoes(simular(motor, {"tela": set(MENUS), "perde": {"cinco.png": 1}}))
    assert a == [*menu, "clique cinco.png", "clique mapa_vale.png", "clique executar.png"], a
    print("  ok  clique perdido: clica mais uma vez e segue")

    # saiu de verdade, mesmo sem o botão de menu: não pode ficar parado para sempre
    a = so_acoes(simular(motor, {"tela": ativo, "agenda": {10: ((), ativo), 60: (MENUS, ())}}, 90))
    assert a and a[-1] == "clique executar.png", a
    print("  ok  saiu de verdade: reativa")

    # voltar para o jogo não dispara nada no primeiro segundo; a config antiga perde as esperas fixas
    c = config.Configuracao(EsperaBase=15000, Fluxos=[config.Fluxo("Suporte", Cooldown=20000, Passos=["clicar|menu.png"])])
    assert config.atualizar_config(c) and c.EsperaBase == 10000 and c.Fluxos[-1].Cooldown == 0 and not config.atualizar_config(c)
    c = config.Configuracao(EsperaBase=3000)
    config.atualizar_config(c)
    assert c.EsperaBase == 3000
    c = config.Configuracao(Versao=5, EsperaBase=5000)
    config.atualizar_config(c)
    assert c.EsperaBase == 10000
    c = config.Configuracao(Versao=2, Fluxos=[config.Fluxo("Mapa", Cooldown=700), config.Fluxo("Morte")])
    config.atualizar_config(c)
    assert [f.Nome for f in c.Fluxos] == ["Boss", "Mapa", "Morte"] and c.Fluxos[1].Cooldown == 700
    c = config.Configuracao(Versao=3, BossSegundos=240, Fluxos=[config.Fluxo("Boss", Gatilho="incursao.png")])
    config.atualizar_config(c)
    assert c.BossSegundos == 600 and c.Fluxos[0].Gatilho == "incursao.png,ir_boss.png"
    c = config.Configuracao(Versao=3, BossSegundos=300)
    config.atualizar_config(c)
    assert c.BossSegundos == 300
    for antes, depois in ((540, 600), (480, 480), (0, 0)):
        c = config.Configuracao(Versao=7, BossSegundos=antes)
        assert config.atualizar_config(c) and c.BossSegundos == depois, (antes, c.BossSegundos)
    print("  ok  config antiga: tira os 15 s, boss passa a 10 min e mantém valores escolhidos por você")


# ------------------------------------------------------------------ horário de boss

def horario_de_boss():
    c = {"base": "base.png", "boss": "boss.png", "viagem": 6}
    ativo = MENUS | {"suporte_ativo.png"}

    def instante(r, acao):
        return next((t for t, x in r if x == acao), None)

    # ícone vermelho aos 10 s, some aos 20 s; gente no mapa dos 15 s em diante: só foge depois de 10 min
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"boss.png"}, ()), 15: ({"bandeira.png"}, ()), 20: ((), {"boss.png"})}}, 660)
    t = instante(r, "tecla 1")
    assert t and 610 <= t <= 613, (t, so_acoes(r))
    print(f"  ok  gente no mapa durante o boss: só fugiu {t - 10:.0f} s depois do ícone")

    # ícone e gente no mesmo instante
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"boss.png", "bandeira.png"}, ())}}, 500)
    assert so_acoes(r) == [], so_acoes(r)
    print("  ok  ícone e gente ao mesmo tempo: não foge")

    # o ícone fica na tela o tempo todo: o tempo não recomeça
    r = simular(motor, {**c, "tela": ativo | {"boss.png"}, "agenda": {5: ({"bandeira.png"}, ())}}, 620)
    t = instante(r, "tecla 1")
    assert t and 599 <= t <= 603, t
    assert sum("fica até acabar" in x for _, x in r) == 1
    print("  ok  ícone sempre na tela: conta 10 min uma vez só")

    # no boss a árvore é verde e o suporte está desligado: não volta ao mapa até acabar (era a falha das 21:59)
    r = simular(motor, {**c, "tela": ativo | {"boss.png", "base.png", "bandeira.png"}, "agenda": {10: ((), {"suporte_ativo.png"})}}, 660)
    t = instante(r, "clique menu.png")
    assert t and 600 <= t <= 610 and so_acoes(r)[0] == "clique menu.png", (t, so_acoes(r))
    print("  ok  no boss sem suporte: só volta ao mapa quando o tempo acaba")

    # o ícone vermelho aparece no meio da reativação do suporte: para e fica
    r = simular(motor, {**c, "tela": MENUS | {"base.png"}, "nunca": {"suporte.png"}, "agenda": {7: ({"boss.png"}, ())}}, 300)
    assert so_acoes(r) == ["clique menu.png"], so_acoes(r)
    assert any("interrompido: " in x for _, x in r)
    print("  ok  chegou no boss no meio da troca de mapa: para e fica")

    # morrer continua valendo
    a = so_acoes(simular(motor, {**c, "tela": ativo | {"boss.png"}, "agenda": {10: ({"reviver.png", "caixao.png"}, ())}}))
    assert a[:3] == ["clique caixao.png", "clique recuperar.png", "clique confirmar.png"] and "tecla 1" not in a, a
    print("  ok  morreu no boss: a Morte recupera")

    # a Morte dá erro no boss: tenta de novo, sem ir para o mapa
    a = so_acoes(simular(motor, {**c, "tela": {"boss.png", "base.png"} | MENUS, "agenda": {10: ({"reviver.png"}, ())}}, 120))
    assert not any("menu" in x or "tecla" in x for x in a), a
    print("  ok  erro na Morte durante o boss: não volta ao mapa")

    # outro boss mais tarde conta de novo
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"boss.png"}, ()), 20: ((), {"boss.png"}), 700: ({"boss.png"}, ())}}, 720)
    assert sum("fica até acabar" in x for _, x in r) == 2
    print("  ok  outro boss depois: conta mais 10 min")


def incursao():
    c = {"base": "base.png", "boss": "boss.png", "viagem": 6, "incursao": True}
    ativo = MENUS | {"suporte_ativo.png"}
    volta = ["clique menu.png", "clique suporte.png", "clique cinco.png", "clique mapa_vale.png", "clique executar.png"]

    # clica, fica no boss por 10 min (mesmo com gente no mapa e sem suporte) e só então volta ao mapa pelo suporte
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"incursao.png"}, ()), 30: ({"bandeira.png"}, ()), 60: ((), {"bandeira.png"})}}, 660)
    assert so_acoes(r) == ["clique incursao.png", *volta], so_acoes(r)
    t = next(i for i, x in r if x == "clique menu.png")
    assert 610 <= t <= 618, t
    print("  ok  clica uma vez, fica no boss 10 min e depois volta com o suporte")

    # o botão só some depois de 4 s de carregamento: não é erro (era a falha das 21:55)
    r = simular(motor, {**c, "tela": ativo, "carrega": 4, "agenda": {10: ({"incursao.png"}, ()), 30: ({"boss.png", "base.png"}, ())}}, 500)
    assert so_acoes(r) == ["clique incursao.png"] and not any("falhou" in x for _, x in r), r
    assert sum("fica até acabar" in x for _, x in r) == 1
    print("  ok  carregamento demorado: conta como ida ao boss, um clique só")

    # gente no mapa no mesmo instante: ir ao boss vem primeiro
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"incursao.png", "bandeira.png"}, ())}}, 100)
    assert so_acoes(r) == ["clique incursao.png"], so_acoes(r)
    print("  ok  Incursão e gente ao mesmo tempo: vai para o boss")

    # clique que não pegou
    r = simular(motor, {**c, "tela": ativo, "perde": {"incursao.png": 1}, "agenda": {10: ({"incursao.png"}, ())}}, 100)
    assert so_acoes(r) == ["clique incursao.png"] * 2, so_acoes(r)
    print("  ok  clique não pegou: clica de novo")

    # nunca sai da tela: 3 cliques, avisa e só tenta de novo 30 s depois
    r = simular(motor, {**c, "tela": ativo, "perde": {"incursao.png": 99}, "agenda": {10: ({"incursao.png"}, ())}}, 45)
    assert so_acoes(r) == ["clique incursao.png"] * 3, so_acoes(r)
    print("  ok  Incursão não sai da tela: 3 cliques, avisa e espera 30 s")

    # morre no boss, revive na base e o ícone branco volta: vai de novo, sem recomeçar o tempo
    r = simular(motor, {**c, "tela": ativo, "agenda": {10: ({"incursao.png"}, ()), 100: ({"reviver.png", "caixao.png"}, ()),
                                                       120: ({"incursao.png", "base.png"}, ())}}, 620)
    a = so_acoes(r)
    assert a[:5] == ["clique incursao.png", "clique caixao.png", "clique recuperar.png", "clique confirmar.png", "clique incursao.png"], a
    t = next(i for i, x in r if x == "clique menu.png")
    assert 610 <= t <= 618 and sum("fica até acabar" in x for _, x in r) == 1, t
    print("  ok  morreu no boss: recupera, volta para o boss e o tempo não recomeça")


def cores_do_boss():
    """Com as imagens de verdade: o ícone branco manda ir; o vermelho (recorte da tela do jogo) manda ficar."""
    class Parado(motor.Motor):
        def _laco(self): pass

    def ver(icone, boss="boss.png"):
        m = Parado(config.Configuracao(Fluxos=[config.fluxo_boss()], ImagemBoss=boss))
        m.busca = visao.Buscador(os.path.join(CODIGO, "img"))
        quadro = np.full((500, 900, 3), (40, 60, 80), np.uint8)
        quadro[100:100 + icone.shape[0], 300:300 + icone.shape[1]] = icone
        return m.ver_gatilho(quadro, m.cfg.Fluxos[0], 0, 0).achou, m._olhar_boss(quadro, 0, 0, 10_000)

    for arq in ("incursao.png", "ir_boss.png"):
        assert ver(visao.ler_imagem(os.path.join(CODIGO, "img", arq))) == (True, False), arq
    assert ver(visao.ler_imagem(os.path.join(AQUI, "incursionando.png"))) == (False, True)
    print("  ok  branco = ir para o boss, vermelho = já está nele, sem confundir")


def menu_de_horarios():
    """A caveira com calendário (menu de horários) não é o ícone do boss, e não esconde o verdadeiro."""
    class Parado(motor.Motor):
        def _laco(self): pass

    menu, branco = visao.ler_imagem(os.path.join(AQUI, "menu_boss_tela.png")), visao.ler_imagem(os.path.join(CODIGO, "img", "ir_boss.png"))

    def ver(com_icone, ignora):
        m = Parado(config.Configuracao(Fluxos=[config.fluxo_boss()], ImagemMenuBoss="menu_boss.png" if ignora else "", Precisao=75))
        m.busca = visao.Buscador(os.path.join(CODIGO, "img"))
        m.busca.definir_altura(1049)
        m.busca.ignorar = m._parecidas()
        q = np.full((1049, 1920, 3), (35, 30, 30), np.uint8)
        q[132:178, 12:62] = menu
        if com_icone:
            q[80:80 + branco.shape[0], 260:260 + branco.shape[1]] = branco
        return m.ver_gatilho(q, m.cfg.Fluxos[0], 0, 0), m.busca

    r, _ = ver(False, ignora=False)
    assert r.achou and abs(r.x - 37) < 12 and abs(r.y - 152) < 12, (r.achou, r.pct, r.x, r.y)       # o erro de 25/12
    r, b = ver(False, ignora=True)
    assert not r.achou and b._global is None and not b._escala, (r.pct, r.x, r.y, b._global, b._escala)
    r, _ = ver(True, ignora=True)
    assert r.achou and abs(r.x - 278) < 6 and abs(r.y - 90) < 6, (r.achou, r.pct, r.x, r.y)
    print("  ok  menu de horários do boss (caveira com calendário): ignora, e ainda acha o ícone verdadeiro")


# ------------------------------------------------------------------ zona hostil

def cores_das_arvores():
    """Com as imagens de verdade: a árvore encontrada é classificada pela cor, no tamanho normal, menor e escurecida."""
    def motor_parado(hostil="hostil.png"):
        class Parado(motor.Motor):
            def _laco(self): pass
        m = Parado(config.Configuracao(ImagemHostil=hostil))
        m.busca = visao.Buscador(os.path.join(CODIGO, "img"))
        return m

    for arq, esperado in (("base.png", "segura"), ("hostil.png", "hostil")):
        arvore = visao.ler_imagem(os.path.join(CODIGO, "img", arq))
        for escala, brilho in ((1, 1), (0.9, 1), (1.1, 1), (1, 0.8)):
            img = cv2.resize(arvore, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA if escala < 1 else cv2.INTER_LINEAR)
            quadro = np.full((500, 900, 3), 25, np.uint8)
            quadro[200:200 + img.shape[0], 600:600 + img.shape[1]] = (img * brilho).astype(np.uint8)
            z = motor_parado().zona(quadro, 100, 50)
            assert z == esperado or (escala != 1 and z == ""), (arq, escala, brilho, z)
        quadro = np.full((500, 900, 3), 25, np.uint8)
        quadro[200:200 + arvore.shape[0], 600:600 + arvore.shape[1]] = arvore
        so_verde = motor_parado(hostil="").zona(quadro, 0, 0)
        assert so_verde == ("segura" if arq == "base.png" else ""), (arq, so_verde)
    assert motor_parado().zona(np.full((500, 900, 3), 25, np.uint8), 0, 0) == ""
    print("  ok  verde = segura, dourada = hostil, sem confundir")


def zona_hostil():
    c = {"base": "base.png", "boss": "boss.png", "viagem": 6}
    ativo = MENUS | {"suporte_ativo.png"}
    troca_de_mapa = ["clique menu.png", "clique suporte.png", "clique cinco.png", "clique mapa_vale.png", "clique executar.png"]

    # boss + árvore dourada + gente: foge, espera a base e troca de mapa
    r = simular(motor, {**c, "viagem": 3, "tela": ativo | {"hostil.png", "boss.png"}, "agenda": {10: ({"bandeira.png"}, ())}})
    a = so_acoes(r)
    assert a == ["tecla 1", *troca_de_mapa], a
    t = {x: i for i, x in r if not x.startswith("log ")}
    assert t["tecla 1"] < 12 and t["clique menu.png"] - t["tecla 1"] >= 3, t
    print("  ok  boss + árvore dourada + gente: foge normalmente")

    # boss sem árvore nenhuma (onde o boss nasce): fica
    a = so_acoes(simular(motor, {**c, "tela": ativo | {"boss.png"}, "agenda": {10: ({"bandeira.png"}, ())}}))
    assert a == [], a
    print("  ok  boss sem árvore dourada: não teleporta")

    # boss + dourada, sem gente: não há motivo para teleportar
    a = so_acoes(simular(motor, {**c, "tela": ativo | {"hostil.png", "boss.png"}}))
    assert a == [], a
    print("  ok  boss + árvore dourada, sem gente: continua no mapa")

    # clicou na Incursão: durante a viagem a dourada ainda aparece, mas ele não cancela a ida
    r = simular(motor, {**c, "incursao": True, "tela": ativo | {"hostil.png"},
                        "agenda": {10: ({"incursao.png"}, ()), 14: ({"bandeira.png"}, ()), 25: ((), {"hostil.png", "bandeira.png"})}}, 120)
    assert so_acoes(r) == ["clique incursao.png"], so_acoes(r)
    print("  ok  a caminho do boss: a árvore dourada não cancela a viagem")

    # não chegou ao boss (a dourada continua): volta ao normal depois da viagem, sem esperar 10 min
    r = simular(motor, {**c, "incursao": True, "tela": ativo | {"hostil.png"}, "agenda": {10: ({"incursao.png"}, ())}}, 120)
    a, t = so_acoes(r), next((i for i, x in r if x == "clique menu.png"), 999)
    assert a == ["clique incursao.png", *troca_de_mapa] and t < 60, (a, t)
    print("  ok  não chegou ao boss: reativa o suporte sem esperar 10 min")


# ------------------------------------------------------------------ radar

def espera_do_radar():
    c = {"base": "base.png", "viagem": 2, "radar": 5000}
    ativo = MENUS | {"suporte_ativo.png", "hostil.png"}
    gente, dourada = {"bandeira.png"}, {"hostil.png"}

    def teclas(r):
        return [t for t, x in r if x == "tecla 1"]

    # o ciclo do log: chega no mapa em 3 s e o radar ainda mostra gente antiga por 3 s
    cenario = {**c, "tela": ativo, "agenda": {5: (gente, ())}, "chegada": {3: (dourada | gente, ()), 6: ((), gente)}}
    sem, com = simular(motor, {**cenario, "radar": 0}, 60), simular(motor, cenario, 60)
    assert len(teclas(sem)) > 2, "o cenário deveria repetir o ciclo do log sem a espera"
    assert len(teclas(com)) == 1, teclas(com)
    print(f"  ok  radar desatualizado: {len(teclas(sem))} teleportes sem a espera, 1 com ela")

    # gente de verdade no mapa novo: foge assim que os 5 s no mapa terminam (a viagem de 3 s não conta)
    r = simular(motor, {**c, "tela": ativo, "agenda": {5: (gente, ())}, "chegada": {3: (dourada | gente, ())}}, 40)
    executar = next(t for t, x in r if x == "clique executar.png")
    assert 8 <= teclas(r)[1] - executar <= 10, (executar, teclas(r))
    print(f"  ok  gente de verdade no mapa: foge {teclas(r)[1] - executar - 3:.0f} s depois de chegar")

    # a árvore não é reconhecida no mapa: não fica sem fugir para sempre
    r = simular(motor, {**c, "tela": ativo, "agenda": {5: (gente, ())}, "chegada": {3: (gente, ())}}, 60)
    executar = next(t for t, x in r if x == "clique executar.png")
    assert 19 <= teclas(r)[1] - executar <= 22, (executar, teclas(r))
    print("  ok  árvore não reconhecida: volta a fugir em até 20 s")

    # morrer durante a espera
    a = so_acoes(simular(motor, {**c, "tela": ativo, "agenda": {5: (gente, ())},
                                 "chegada": {3: (dourada, ()), 4: ({"reviver.png", "caixao.png"}, ())}}, 30))
    assert "clique caixao.png" in a, a
    print("  ok  morreu durante a espera: a Morte recupera na hora")


def resolucoes():
    """O jogo em outra resolução: a interface muda de tamanho junto com a altura da janela."""
    import shutil
    import tempfile
    pasta = tempfile.mkdtemp()
    for n in ("executar.png", "confirmar.png", "suporte.png"):
        shutil.copy(os.path.join(CODIGO, "img", n), pasta)
    rng = np.random.default_rng(1)
    for altura in (720, 768, 900, 1080, 1440):
        f = altura / 1080
        quadro = rng.integers(0, 60, (altura, round(altura * 16 / 9), 3), dtype=np.uint8)
        pos = {}
        for i, n in enumerate(("executar.png", "confirmar.png", "suporte.png")):
            t = visao.ler_imagem(os.path.join(pasta, n))
            t = cv2.resize(t, (round(t.shape[1] * f), round(t.shape[0] * f)), interpolation=cv2.INTER_AREA if f < 1 else cv2.INTER_CUBIC)
            x, y = 40 + i * round(300 * f), round(altura / 2)
            quadro[y:y + t.shape[0], x:x + t.shape[1]] = t
            pos[n] = (x + t.shape[1] // 2, y + t.shape[0] // 2)
        b = visao.Buscador(pasta)
        b.definir_altura(altura)
        for n, (x, y) in pos.items():
            r = b.procurar(quadro, n, 0, 0, 0.8, True)
            assert r.achou and abs(r.x - x) <= 3 and abs(r.y - y) <= 3, (altura, n, r.pct, r.x, r.y, x, y)
    print("  ok  720p, 768p, 900p, 1080p e 1440p: acha as imagens recortadas em 1080p")

    # recorte feito nesta resolução (img\\720p) vale só nela; em 1080p continua a de referência
    b = visao.Buscador(pasta)
    b.definir_altura(720)
    os.makedirs(b.pasta_resolucao(), exist_ok=True)
    pequena = np.full((20, 40, 3), 200, np.uint8)
    visao.salvar_png(pequena, os.path.join(b.pasta_resolucao(), "executar.png"))
    assert b._modelo("executar.png").shape[:2] == (20, 40)
    b.definir_altura(1080)
    assert b._modelo("executar.png").shape[:2] != (20, 40)
    shutil.rmtree(pasta, ignore_errors=True)
    print("  ok  recorte em 720p fica em img\\720p e não muda as imagens do PC")


def pagina_da_build():
    """Horário de boss = build do 7 (letra A); resto do tempo = build do 9 (letra C)."""
    base = {"base": "base.png", "boss": "boss.png", "incursao": True, "tela": {"hostil.png", "suporte_ativo.png"} | MENUS}
    teclas = lambda r: [(i, x[6:]) for i, x in r if x in ("tecla 7", "tecla 9")]

    t = teclas(simular(motor, {**base, "build": "farm"}, 120))
    assert t == [], t
    print("  ok  farmando com a build certa: não aperta nada")

    t = teclas(simular(motor, {**base, "build": "boss"}, 120))
    assert [k for _, k in t] == ["9"] and t[0][0] < 3, t
    print("  ok  farmando com a build do boss: aperta 9 uma vez")

    # entra no boss (ícone vermelho) aos 20 s: 7 uma vez; quando os 10 min acabam, 9 uma vez
    r = simular(motor, {**base, "build": "farm", "agenda": {20: ({"boss.png", "base.png"}, {"hostil.png"})}}, 680)
    t = teclas(r)
    assert [k for _, k in t] == ["7", "9"] and t[0][0] - 20 < 2 and 615 < t[1][0] < 630, t
    print(f"  ok  boss: 7 {t[0][0] - 20:.1f} s depois de chegar e 9 ao acabar o tempo ({t[1][0] - 20:.0f} s)")

    # clicou na Incursão no mapa hostil: espera sair do mapa para não cortar o teleporte
    r = simular(motor, {**base, "build": "farm", "carrega": 8, "agenda": {10: ({"incursao.png"}, ()), 25: ({"boss.png"}, {"hostil.png"})}}, 60)
    t = teclas(r)
    assert [k for _, k in t] == ["7"] and t[0][0] >= 25, (t, so_acoes(r))
    print("  ok  indo para o boss: só troca quando o ícone vermelho aparece")

    # saiu do boss para a base (o ícone sumiu, sem árvore dourada): 9 depois de 10 s, sem esperar os 10 min
    r = simular(motor, {**base, "build": "farm", "agenda": {10: ({"boss.png", "base.png"}, {"hostil.png"}), 100: ((), {"boss.png"})}}, 160)
    t = teclas(r)
    assert [k for _, k in t] == ["7", "9"] and 108 <= t[1][0] <= 112, t
    # o ícone pisca por 6 s no meio da luta: continua na build do boss
    r = simular(motor, {**base, "build": "farm", "agenda": {10: ({"boss.png", "base.png"}, {"hostil.png"}), 50: ((), {"boss.png"}), 56: ({"boss.png"}, ())}}, 120)
    assert [k for _, k in teclas(r)] == ["7"], teclas(r)
    print("  ok  o ícone sumiu: volta para a 9 em 10 s; uma piscada de 6 s não troca")

    # boss contando, mas voltou para o mapa hostil: está farmando
    r = simular(motor, {**base, "build": "farm", "agenda": {10: ({"boss.png"}, {"hostil.png"}), 100: ({"hostil.png"}, {"boss.png"})}}, 160)
    assert [k for _, k in teclas(r)] == ["7", "9"] and teclas(r)[1][0] >= 100, teclas(r)
    print("  ok  saiu do boss antes do tempo: volta para a build de farmar")

    # carregando ou com janela aberta (sem letra e sem menu): não aperta
    r = simular(motor, {**base, "build": "boss", "tela": {"hostil.png", "suporte_ativo.png", "carregando"}}, 60)
    assert teclas(r) == [], teclas(r)
    # letra de outra página (B ou D) com o jogo na tela normal: aperta uma vez depois de 5 s
    t = teclas(simular(motor, {**base, "build": ""}, 60))
    assert [k for _, k in t] == ["9"] and t[0][0] >= 5, t
    print("  ok  sem letra: carregando não aperta; em outra página aperta 9 uma vez")

    # a tecla não funciona: 3 tentativas, avisa e espera 30 s
    r = simular(motor, {**base, "build": "boss", "build_travada": True}, 60)
    t = teclas(r)
    assert 3 < len(t) <= 6 and t[2][0] < 7 and t[3][0] - t[2][0] >= 30 and any("3 vezes" in x for _, x in r), t
    print("  ok  a letra não muda: tenta 3 vezes, avisa e espera 30 s")

    # letras reais do jogo, em cima de um fundo do tamanho da tela
    m = motor.Motor.__new__(motor.Motor)
    m.cfg, m.busca = config.Configuracao(), visao.Buscador(os.path.join(CODIGO, "img"))
    a, lista, na_base = (visao.ler_imagem(os.path.join(AQUI, f"build_{n}.png")) for n in ("a", "lista_a", "lista_base"))
    letra_c = visao.ler_imagem(os.path.join(CODIGO, "img", "build_farm.png"))

    def ler(coluna, altura=1080):
        q = np.full((1080, 1920, 3), 60, np.uint8)
        q[700:910, 1615:1675] = coluna
        if altura != 1080:
            q = cv2.resize(q, None, fx=altura / 1080, fy=altura / 1080, interpolation=cv2.INTER_AREA if altura < 1080 else cv2.INTER_CUBIC)
        m.busca.definir_altura(altura)
        return m.build_na_tela(q)

    def com_atual(coluna, novo):                   # troca só o quadrinho de baixo (a build atual)
        c = coluna.copy()
        c[166:206, 5:55] = 45
        h, w = novo.shape[:2]
        c[186 - h // 2:186 - h // 2 + h, 30 - w // 2:30 - w // 2 + w] = novo
        return c

    casos = {"A": (a, "boss"), "C": (com_atual(a, letra_c), "farm"), "lista com A": (lista, "boss"), "lista com A na base": (na_base, "boss"),
             "lista com C": (com_atual(lista, letra_c), "farm"), "lista com B": (com_atual(lista, lista[72:104, 14:46]), "outra"),
             "sem letra": (np.full_like(a, 60), "")}
    for altura in (720, 900, 1080, 1440):
        for nome, (coluna, esperado) in casos.items():
            assert ler(coluna, altura) == esperado, (altura, nome, ler(coluna, altura), esperado)
    print("  ok  lê a letra certa (A, C, lista aberta e outra página) de 720p a 1440p")


def janela():
    """Abre a janela de verdade (sem mostrar), passa por todas as abas e fecha: pega erro que só aparece ao iniciar."""
    import tempfile
    from noctis import app
    with open(os.path.join(CODIGO, "config.json"), encoding="utf-8") as f:
        cfg = config._de_dict(json.load(f))
    cfg.LigarAoAbrir = False
    app.PASTA = tempfile.mkdtemp()                 # o log da janela vai para uma pasta temporária
    raiz = app.nova_raiz()
    raiz.withdraw()
    erros = []
    raiz.report_callback_exception = lambda *e: erros.append(e)
    try:
        j = app.App(raiz, cfg, "teste")
        raiz.report_callback_exception = lambda *e: erros.append(e)
        for aba in j.abas.tabs():
            j.abas.select(aba)
            raiz.update()
        for i in range(len(cfg.Fluxos)):
            j.atual = i
            j._mostrar_fluxo()
            raiz.update()
        assert not erros, erros
        j.sair()
    except Exception:
        raiz.destroy()
        raise
    print("  ok  a janela abre, mostra todas as abas e fluxos e fecha sem erro")


if __name__ == "__main__":
    print(f"Código: {comparar_codigo()} regras idênticas ao original")
    print("Cenários:")
    comparar_cenarios()
    print("Zona segura:")
    zona_segura()
    print("Suporte já ativo:")
    suporte_ativo()
    print("Horário de boss:")
    horario_de_boss()
    print("Incursão:")
    cores_do_boss()
    menu_de_horarios()
    incursao()
    print("Zona hostil:")
    cores_das_arvores()
    zona_hostil()
    print("Radar:")
    espera_do_radar()
    print("Resoluções:")
    resolucoes()
    print("Página da build:")
    pagina_da_build()
    print("Janela:")
    janela()
    print("OK: regras conferidas")
