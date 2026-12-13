"""Garante que as regras do Noctis são as mesmas da ferramenta original (motor_original.txt).

1) compara o código de cada função/classe de regra, ignorando comentários;
2) roda cenários iguais nos dois motores, com relógio e jogo simulados (nada é clicado de verdade).

Uso: py testes\\test_regras.py
"""
import ast
import json
import os
import sys
import types

AQUI = os.path.dirname(os.path.abspath(__file__))
CODIGO = os.path.dirname(AQUI)
sys.path.insert(0, CODIGO)
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

import numpy as np

import noctis
from noctis import config, motor, nativo as N, passos, visao

# partes trocadas de propósito: só local dos arquivos e importação das versões antigas
FORA = {"_ler_ini", "_importar_ini", "preparar_dados", "carregar_config"}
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
    antes = {k: v for k, v in definicoes(original()).items() if k not in FORA}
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

MENUS = {"menu.png", "suporte.png", "cinco.png", "mapa_vale.png", "mapa_habitacoes.png", "mapa_pedreira.png", "executar.png"}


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

    def agora():
        while agenda and rel.t - 1000 >= agenda[0][0]:
            poe, tira = agenda.pop(0)[1]
            tela.update(poe)
            tela.difference_update(tira)

    def registrar(a):
        acoes.append((round(rel.t - 1000, 2), a))

    nativo = types.SimpleNamespace(**{k: getattr(N, k) for k in dir(N) if not k.startswith("__")})
    nativo.GetForegroundWindow = lambda: 1
    nativo.capturar = lambda *a: np.zeros((10, 10, 3), np.uint8)
    nativo.pos_mouse = lambda: (0, 0)
    nativo.mover_mouse = lambda *a: None
    nativo.tecla = lambda nome, ms=30: (registrar("tecla " + nome), True)[1]
    guardados = mod.N, mod.time
    mod.N, mod.time = nativo, rel

    with open(os.path.join(CODIGO, "config.json"), encoding="utf-8") as f:
        dados = json.load(f)
    de_dict = getattr(mod, "_de_dict", config._de_dict)

    class Teste(mod.Motor):
        def _laco(self): pass                        # sem thread: o teste chama _tick
        def _salvar_estado(self): pass
        @staticmethod
        def _ler_estado(): return {"tp": 0}
        def jogo_em_foco(self): return 1
        def area_busca(self, h): return 0, 0, 10, 10
        def imagens_lapide(self): return ["caixao.png"]
        def _boas(self, nomes): return nomes

        def _clique(self, x, y):
            nome = self.ultima
            registrar("clique " + nome)
            if nome == "bandeira.png": tela.discard(nome); tela.update(MENUS - falha)
            if nome == "executar.png": tela.add("suporte_ativo.png")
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
    "erro: mapa não aparece": {"tela": {"bandeira.png"}, "nunca": {"mapa_vale.png"}},
    "morreu durante a fuga": {"tela": {"bandeira.png"}, "nunca": {"menu.png"},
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
        assert a == b, f"{nome}: {next((x, y) for x, y in zip(a + [None], b + [None]) if x != y)}"
        feitas = [x[1] for x in a if not x[1].startswith("log ")]
        assert feitas or nome == "nada acontece", f"{nome}: o cenário não exercitou nada"
        print(f"  igual  {nome}: {len(feitas)} ações  {', '.join(dict.fromkeys(feitas))[:150]}")


if __name__ == "__main__":
    print(f"Código: {comparar_codigo()} regras idênticas ao original")
    print("Cenários:")
    comparar_cenarios()
    print("OK: as regras não mudaram")
