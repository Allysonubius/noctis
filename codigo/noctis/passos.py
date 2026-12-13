"""Passos dos fluxos ("tipo|valor|timeout"): leitura, descrição, rodízio e validação."""
import os

from . import nativo as N

TIPOS_IMAGEM = ("clicar", "clicaropc", "esperarimg")


def ler_passo(s):
    """'tipo|valor|timeout' -> (tipo, valor, timeout ou None)"""
    p = [x.strip() for x in (s or "").split("|", 2)]
    t = int(p[2]) if len(p) > 2 and p[2].lstrip("-").isdigit() else None
    return p[0].lower(), (p[1] if len(p) > 1 else ""), t


def montar_passo(tipo, valor, timeout):
    return f"{tipo}|{valor}" + (f"|{timeout}" if timeout is not None else "")


NOMES_MAPAS = {"vale": "Vale da Pedra Cinzenta", "habitacoes": "Habitações Desmoronadas",
               "pedreira": "Pedreira de Minério Vermelho", "vento": "Passo do Vento Desolado"}


def rotulo(nome):
    """'mapa_vale.png' -> 'Vale'; 'suporte.png' -> 'suporte' (nomes curtos para o log)."""
    base = os.path.splitext(os.path.basename(nome or ""))[0]
    if base.startswith("mapa_"):
        return NOMES_MAPAS.get(base[5:], base[5:].replace("_", " ").capitalize())
    return base.replace("_", " ")


def descrever_passo(s):
    """Texto curto do passo para o log (ex.: 'clicar em cinco')."""
    tipo, valor, _ = ler_passo(s)
    return {"clicar": f"clicar em {rotulo(valor)}", "clicaropc": f"clicar em {rotulo(valor)}",
            "esperarimg": f"confirmar {rotulo(valor)}", "rodizio": "trocar de mapa",
            "fluxo": f"fluxo {valor}", "base": "ir para a base", "tecla": f"apertar {valor}",
            "esperar": "esperar", "lapides": "conferir/recolher lápides"}.get(tipo, s)


def ler_rodizio(valor):
    """'a.png,b.png,c.png@tp/2' -> (['a.png','b.png','c.png'], 'tp', 2). Padrão: contador tp, troca a cada 2."""
    imagens_txt, _, regra = (valor or "").partition("@")
    imagens = [x.strip() for x in imagens_txt.split(",") if x.strip()]
    contador, cada = "tp", 2
    if regra:
        c, _, n = regra.partition("/")
        contador = c.strip() or "tp"
        if n.strip().isdigit() and int(n) > 0:
            cada = int(n)
    return imagens, contador, cada


def alvo_rodizio(valor, contadores):
    """Imagem da vez: troca a cada `cada` contagens. -> (imagem, índice, contagem, cada, contador)"""
    imagens, contador, cada = ler_rodizio(valor)
    n = int(contadores.get(contador, 0))
    # o contar|tp roda antes do Suporte: TP 1-2 -> 1º mapa, TP 3-4 -> 2º, TP 5-6 -> 3º, depois volta
    i = (max(n - 1, 0) // cada) % len(imagens) if imagens else 0
    return (imagens[i] if imagens else ""), i, n, cada, contador


def faltam_rodizio(n, cada):
    """Quantos teleportes faltam para trocar de mapa."""
    grupo = max(n - 1, 0) // cada
    return (grupo + 1) * cada + 1 - n


def validar_passo(s, existe, nomes_fluxos=None):
    """None se válido; senão o problema."""
    bruto = [x.strip() for x in (s or "").split("|", 2)]
    if len(bruto) > 2 and not bruto[2].lstrip("-").isdigit():
        return "timeout inválido"
    tipo, valor, _ = ler_passo(s)
    if tipo in ("contar", "lapides"):
        return None
    if tipo == "base":
        return None if not valor or valor.isdigit() else "use base|0 (ms de espera)"
    if tipo == "rodizio":
        imagens, _, _ = ler_rodizio(valor)
        if len(imagens) < 2:
            return "use img1,img2,..."
        faltando = [i for i in imagens if not existe(i)]
        return f"sem arquivo: {faltando[0]}" if faltando else None
    if tipo == "fluxo":
        if not valor:
            return "falta o nome do fluxo"
        if nomes_fluxos is not None and valor.lower() not in {n.lower() for n in nomes_fluxos}:
            return "fluxo não existe"
        return None
    if tipo == "tecla":
        return None if N.codigo_tecla(valor) else "tecla desconhecida"
    if tipo == "esperar":
        return None if valor.isdigit() else "falta o tempo"
    if tipo == "clicarxy":
        c = [x.strip() for x in valor.split(",")]
        return None if len(c) == 2 and all(x.lstrip("-").isdigit() for x in c) else "use x,y"
    if tipo in TIPOS_IMAGEM:
        if not valor:
            return "falta a imagem"
        if valor.startswith("#"):
            try:
                int(valor[1:], 16)
                return None if len(valor) == 7 else "cor inválida"
            except ValueError:
                return "cor inválida"
        return None if existe(valor) else "sem arquivo"
    return "tipo inválido"
