"""Janela do Noctis: o que cada botão faz. O layout está em telas.py."""
import os
import queue
import sys
import threading
import time
import tkinter as tk
import winsound
from tkinter import filedialog, messagebox, simpledialog

from . import nativo as N
from . import tema
from .componentes import SeletorArea, imagem_tk
from .config import PASTA, PASTA_IMG, Fluxo, carregar_config
from .motor import Motor
from .passos import (TIPOS_IMAGEM, alvo_rodizio, faltam_rodizio, ler_passo, ler_rodizio, montar_passo, rotulo,
                     validar_passo)
from .telas import LARGURA, Telas
from .visao import avaliar_imagem, ler_imagem, salvar_png

# Para que serve cada imagem (aba Imagens). Chave = nome do arquivo sem .png
PARA_QUE = {
    "reviver": "botão \"Reviver na Base\": mostra que morreu (dispara a Morte)",
    "caixao": "caixão/lápide: também DISPARA a Morte e é conferido na base depois do 1",
    "lapide": "lápide: também dispara a Morte e é conferida na base depois do 1",
    "recuperar": "botão Recuperar (depois do caixão)",
    "confirmar": "botão Confirmar (fim da recuperação)",
    "bandeira": "bandeirinha vermelha no mapa: alguém perto, foge (1 + troca)",
    "base": "árvore VERDE: base, zona segura. Ignora gente no mapa e não aperta a tecla da base de novo",
    "hostil": "árvore DOURADA: mapa hostil. Pode fugir mesmo com o tempo do boss contando, porque não está onde ele nasce",
    "boss": "ícone VERMELHO (Incursionando): já está no boss. Fica até acabar o tempo definido em Ajustes",
    "menu_boss": "caveira com CALENDÁRIO: é só o menu de horários do boss. Fica sempre na tela e é ignorada",
    "incursao": "ícone BRANCO (Incursão): fora do boss. Clica para ir",
    "ir_boss": "ícone BRANCO do boss, sem o texto: fora do boss. Clica para ir",
    "build_boss": "letra da build do boss (A): se não for ela no horário de boss, aperta a tecla da build do boss",
    "build_farm": "letra da build de farmar (C): se não for ela fora do boss, aperta a tecla da build de farmar",
    "menu": "botão ≡ do menu: recorte o ícone INTEIRO, não só uma barrinha",
    "suporte": "opção \"Modo de Suporte\" dentro do menu",
    "cinco": "botão 5 dentro do Modo de Suporte",
    "executar": "botão Executar (ativa o suporte no mapa escolhido)",
    "suporte_ativo": "faixa \"Modo de Suporte em Andamento\": se sumir, reativa no mesmo mapa",
}
VERBO = {"clicar": "clicar", "clicaropc": "clicar (opcional)", "esperarimg": "conferir", "boss": "ir ao boss:"}


def para_que(nome, tipo=""):
    base = os.path.splitext(os.path.basename(nome or ""))[0]
    if base.startswith("mapa_"):
        return f"nome do mapa {rotulo(nome)} na lista do Modo de Suporte"
    return PARA_QUE.get(base, f"{VERBO.get(tipo, 'imagem')} {rotulo(nome)}")


AJUDA_PASSO = ("tecla|1   (Space, Enter, F5, Numpad1...)\n"
               "clicar|img.png|3000   (timeout opcional)\n"
               "clicar|#RRGGBB\n"
               "clicaropc|img.png   (não para se faltar)\n"
               "esperarimg|img.png   (valida sem clicar)\n"
               "esperar|15000   (continua vigiando; Morte interrompe)\n"
               "fluxo|Suporte   (roda outro fluxo)\n"
               "base|0   (tecla da base + conta o teleporte; a espera\n"
               "      é a de Ajustes, Espera na base)\n"
               "contar|tp   (conta um teleporte)\n"
               "rodizio|a.png,b.png,c.png@tp/1   (clica na imagem da vez;\n"
               "      troca a cada teleporte)\n"
               "boss|incursao.png|3000   (clica e começa a espera do boss)\n"
               "clicarxy|100,200")


class App(Telas):
    def __init__(self, raiz, cfg, origem, minimizado=False):
        self.r = raiz
        self.cfg = cfg
        self.atual = 0
        self.carregando = False
        self.fila = queue.Queue()
        self._ult_vigia = 0
        self._arq_log, self._dia_log = None, ""
        self._ult_erro_interno = ("", 0.0)
        raiz.report_callback_exception = lambda tipo, e, tb: self._erro_interno(e, tb)

        raiz.title("Noctis")
        raiz.resizable(False, False)
        raiz.attributes("-topmost", True)
        raiz.protocol("WM_DELETE_WINDOW", self.sair)
        tema.aplicar(raiz)
        self._montar()

        self.motor = Motor(cfg,
                           ao_log=lambda m: self.fila.put(("log", m)),
                           ao_status=lambda m: self.fila.put(("status", m)),
                           ao_executar=lambda ligado: self.fila.put(("executando", ligado)),
                           ao_clique=self._atravessar,
                           ao_painel=lambda linhas: self.fila.put(("painel", linhas)))
        self.atalhos = N.Atalhos()
        self._registrar_atalhos()

        raiz.update_idletasks()
        self.hwnd = N.janela_topo(raiz.winfo_id())
        tema.barra_titulo_escura(self.hwnd)
        self._aplicar_ocultar()

        self._carregar_ajustes()
        self._mostrar_atalhos()
        self._carregar_fluxos()
        self._mostrar_ativo(False)
        self.status("Pausado")
        self.log(f"Iniciado{' como administrador' if N.eh_admin() else ''}. Dados em {PASTA}")
        if minimizado:
            raiz.iconify()
        if cfg.LigarAoAbrir:
            raiz.after(800, lambda: self.alternar_ativo(True))
        raiz.after(50, self._processar_fila)

    # ============================================================ atividade e janela

    def _ao_trocar_aba(self):
        if self.abas.tab("current", "text") == "Imagens":
            self._coletar_fluxo()
            self._atualizar_imagens()

    def _processar_fila(self):
        """A cada 50 ms: mensagens do motor e atalhos. Um erro numa mensagem não pode parar este laço,
        senão o log, o painel e os atalhos congelam para sempre (e a janela pode ficar sem aceitar cliques)."""
        try:
            for _ in range(500):                # no máximo 500 por vez: a janela continua respondendo
                try:
                    tipo, val = self.fila.get_nowait()
                except queue.Empty:
                    break
                try:
                    if tipo == "log":
                        self.log(val)
                    elif tipo == "status":
                        self.status(val)
                    elif tipo == "painel":
                        self._atualizar_painel(val)
                        self._atualizar_rodizio()
                    elif tipo == "executando":
                        self._executando(val)
                    elif tipo == "chamar":
                        val()
                except Exception as e:
                    self._erro_interno(e, e.__traceback__)
            while True:
                try:
                    tipo, val = self.atalhos.fila.get_nowait()
                except queue.Empty:
                    break
                try:
                    if tipo == "erro":
                        self.log(val)
                    elif val == 1:
                        self.alternar_ativo(not self.motor.ativo)
                    elif val == 2:
                        self.rodar_fluxo()
                    elif val == 3:
                        self.mostrar()
                except Exception as e:
                    self._erro_interno(e, e.__traceback__)
            self._vigiar_janela()
        finally:
            self.r.after(50, self._processar_fila)

    def _erro_interno(self, e, tb=None):
        """Erro da própria janela: registra (no log e no arquivo, com o local) sem derrubar nada."""
        import traceback
        onde = traceback.extract_tb(tb)[-1] if tb else None
        msg = f"Erro interno: {type(e).__name__}: {e}" + (f" ({os.path.basename(onde.filename)}:{onde.lineno})" if onde else "")
        agora = time.monotonic()
        if self._ult_erro_interno[0] == msg and agora - self._ult_erro_interno[1] < 60:
            return                              # o mesmo erro repetido: registra no máximo 1 vez por minuto
        self._ult_erro_interno = (msg, agora)
        try:
            self.log(msg)                       # vai para a tela e para o arquivo
        except Exception:
            self._gravar_log(msg)
        if tb:
            self._gravar_log("".join(traceback.format_tb(tb)).rstrip())

    def na_tela(self, fn):
        self.fila.put(("chamar", fn))

    def log(self, m):
        """Acrescenta uma linha no console (colorida pelo tipo) e rola até o fim se já estava no fim."""
        t = self.txt
        no_fim = not t.winfo_ismapped() or t.yview()[1] >= 0.999
        baixo = m.lower()
        tag = next((tag for tag, _, chaves in self.CORES_LOG if any(k in baixo for k in chaves)), "")
        self._gravar_log(m.rstrip())
        t.configure(state="normal")
        t.insert("end", time.strftime("%H:%M:%S") + " ", "hora")
        t.insert("end", m.strip() if not m.startswith("   ") else "  " + m.strip(), tag)
        t.insert("end", "\n")
        linhas = int(t.index("end-1c").split(".")[0])
        if linhas > 500:
            t.delete("1.0", f"{linhas - 500}.0")
        t.configure(state="disabled")
        if no_fim:
            t.see("end")

    def _gravar_log(self, linha):
        """Também grava o log em logs\\noctis-AAAA-MM-DD.log (ficam os 7 dias mais recentes), para consultar depois."""
        try:
            dia = time.strftime("%Y-%m-%d")
            if dia != self._dia_log:
                if self._arq_log:
                    self._arq_log.close()
                pasta = os.path.join(PASTA, "logs")
                os.makedirs(pasta, exist_ok=True)
                self._arq_log = open(os.path.join(pasta, f"noctis-{dia}.log"), "a", encoding="utf-8", buffering=1)
                self._dia_log = dia
                for velho in sorted(f for f in os.listdir(pasta) if f.startswith("noctis-"))[:-7]:
                    os.remove(os.path.join(pasta, velho))
            self._arq_log.write(time.strftime("%H:%M:%S ") + linha + "\n")
        except OSError:
            pass

    def _copiar_log(self):
        self.r.clipboard_clear()
        self.r.clipboard_append(self.txt.get("1.0", "end-1c"))

    def _limpar_log(self):
        self.txt.configure(state="normal")
        self.txt.delete("1.0", "end")
        self.txt.configure(state="disabled")

    def status(self, m):
        self.v_status.set(m)

    def aviso(self, msg, erro=False):
        (messagebox.showerror if erro else messagebox.showinfo)("Noctis", msg, parent=self.r)

    def mostrar(self):
        self.r.deiconify()
        self.r.lift()
        self.r.focus_force()

    def _atravessar(self, ligado):
        """Chamado pelo motor só no instante do clique automático: o clique atravessa a janela até o jogo."""
        try:
            N.atravessar(self.hwnd, ligado)
        except Exception:
            pass

    def _executando(self, ligado):
        """Só visual: semitransparente enquanto um fluxo roda. A janela continua clicável."""
        try:
            N.transparencia(self.hwnd, 0.85 if ligado else 1.0)
        except Exception:
            pass

    def _vigiar_janela(self):
        """A cada 1 s: atualiza o HWND (o Tk pode recriar a janela) e nunca deixa a janela presa sem aceitar cliques."""
        agora = time.monotonic()
        if agora - self._ult_vigia < 1.0:
            return
        self._ult_vigia = agora
        try:
            hwnd = N.janela_topo(self.r.winfo_id())
            if hwnd and hwnd != self.hwnd:
                self.hwnd = hwnd
                tema.barra_titulo_escura(hwnd)
                self._aplicar_ocultar()
            if not self.motor.clicando and N.atravessando(self.hwnd):
                N.atravessar(self.hwnd, False)
            if not self.motor.rodando:
                N.transparencia(self.hwnd, 1.0)
        except Exception:
            pass

    def _aplicar_ocultar(self):
        if not N.excluir_da_captura(self.hwnd, self.cfg.OcultarNaCaptura) and self.cfg.OcultarNaCaptura:
            self.log("Não foi possível ocultar a janela das capturas (requer Windows 10 2004+)")

    def _registrar_atalhos(self):
        self.atalhos.definir({1: self.cfg.HkToggle, 2: self.cfg.HkRodar, 3: self.cfg.HkConfig})

    def sair(self):
        self.motor.parar()
        if self._arq_log:
            self._arq_log.close()
            self._arq_log = None
        self.r.destroy()

    # ============================================================ painel

    def _atualizar_rodizio(self):
        """Mostra o mapa da vez do primeiro passo 'rodizio' encontrado nos fluxos."""
        with self.motor.trava:
            passo = next((s for f in self.cfg.Fluxos for s in f.Passos if ler_passo(s)[0] == "rodizio"), None)
        if not passo:
            self.v_rodizio.set("Sem rodízio de mapas")
            self.v_rodizio_info.set("")
            return
        valor = ler_passo(passo)[1]
        alvo, i, n, cada, _ = alvo_rodizio(valor, self.motor.contadores)
        falta = faltam_rodizio(n, cada)
        self.v_rodizio.set(f"Mapa {i + 1} de {len(ler_rodizio(valor)[0])}")
        self.v_rodizio_info.set(f"{alvo}. Troca em {falta} "
                                f"teleporte{'s' if falta != 1 else ''} (feitos: {n}).")

    def _painel_inicial(self):
        self._atualizar_painel([(f.Nome, "periódico" if not f.Gatilho else "—",
                                 ("desligado" if not f.Habilitado else "pausado" if not self.motor.ativo else "—"))
                                for f in self.cfg.Fluxos])
        self._atualizar_rodizio()

    def _zerar_rodizio(self):
        self.motor.zerar_contadores()
        self.log("Rodízio zerado: volta ao primeiro mapa")
        self._atualizar_rodizio()

    # ============================================================ ligar, rodar e testar

    def alternar_ativo(self, ligar):
        self.motor.ativo = ligar
        self._mostrar_ativo(ligar)
        threading.Thread(target=winsound.Beep, args=(1200 if ligar else 600, 60), daemon=True).start()
        self.status("Ativo" if ligar else "Pausado")
        self.log("Ligado" if ligar else "Desligado")
        if ligar and self.motor.jogo_elevado():
            self.log("AVISO: o jogo roda como administrador e o Noctis não. Marque 'Abrir como "
                     "administrador' em Ajustes, senão os cliques são bloqueados.")

    @property
    def fluxo(self):
        return self.cfg.Fluxos[self.atual]

    def rodar_fluxo(self):
        """Atalho / Rodar agora: executa com cliques. A janela continua visível."""
        self._coletar_fluxo()
        f = self.fluxo
        if self.motor.rodando:
            self.log("Já existe um fluxo em execução")
            return

        def tarefa():
            if not self.motor.jogo_em_foco() and not self.motor.focar_jogo():
                self.motor.log("Jogo não encontrado: abra o jogo ou ajuste o processo em Ajustes")
                return
            self.motor.executar(f, automatico=False)

        threading.Thread(target=tarefa, daemon=True).start()

    def testar_gatilho(self):
        self._coletar_fluxo()
        f = self.fluxo

        def tarefa():
            h = self.motor.janela_jogo()
            if not h:
                msg = "Janela do jogo não encontrada. Abra o jogo ou ajuste o processo em Ajustes."
            elif not self.motor.imagens_gatilho(f):
                msg = f"{f.Gatilho}: nenhuma imagem boa. Troque na aba Imagens."
            else:
                x, y, w, hh = self.motor.area_busca(h)
                r = self.motor.ver_gatilho(N.capturar(x, y, w, hh), f, x, y)
                if r.achou:
                    msg = f"{r.nome} ENCONTRADO ({r.pct}) em {r.x},{r.y}."
                else:
                    msg = (f"{', '.join(self.motor.imagens_gatilho(f))} não está visível agora (maior semelhança {r.pct}, mínimo {self.cfg.Precisao}%).\n\n"
                           "Teste com o item aparecendo no jogo. Se aparecer e ainda falhar, cole um recorte "
                           "mais justo (só o item, sem fundo) ou baixe a precisão mínima em Ajustes.")
                if f.Negar:
                    msg += f"\n\nEste fluxo dispara quando NÃO encontra, então {'não dispararia' if r.achou else 'dispararia'} agora."
            self.motor.log("Teste: " + msg.split("\n")[0])
            self.na_tela(lambda: self.aviso(msg))

        threading.Thread(target=tarefa, daemon=True).start()

    def verificar(self):
        self._coletar_fluxo()
        f = self.fluxo

        def tarefa():
            gat, st = self.motor.verificar(f)

            def mostrar():
                self._atualizar_lista(st)
                linhas = "\n".join(f"{i}. {s}  →  {st[i - 1] if i <= len(st) else ''}" for i, s in enumerate(f.Passos, 1))
                self.log(f"Verificação {f.Nome}: gatilho {gat}")
                self.aviso(f"Gatilho {f.Gatilho}: {gat}\n\n{linhas}\n\n"
                           f"● visível agora   ○ não visível   ✖ erro   (mínimo {self.cfg.Precisao}%)\n"
                           "Nada foi clicado. Verifique em cada momento do jogo.")

            self.na_tela(mostrar)

        threading.Thread(target=tarefa, daemon=True).start()

    # ============================================================ fluxos

    def _carregar_fluxos(self):
        self.carregando = True
        self.cbo["values"] = [f.Nome for f in self.cfg.Fluxos]
        self.atual = max(0, min(self.atual, len(self.cfg.Fluxos) - 1))
        self.cbo.current(self.atual)
        self.carregando = False
        self._mostrar_fluxo()
        self._painel_inicial()
        self._atualizar_imagens()

    def _mostrar_fluxo(self):
        self.carregando = True
        f = self.fluxo
        self.v_nome.set(f.Nome)
        self.v_ligado.set(f.Habilitado)
        self.v_gatilho.set(f.Gatilho)
        self.v_negar.set(f.Negar)
        self.v_cooldown.set(str(f.Cooldown))
        self.v_confirmar.set(str(f.Confirmar))
        self.v_olhar.set(str(f.Olhar))
        self.carregando = False
        self._atualizar_lista()
        self._previa_gatilho()
        self._previa_passo()

    def _coletar_fluxo(self):
        if not (0 <= self.atual < len(self.cfg.Fluxos)):
            return
        f = self.fluxo
        with self.motor.trava:
            f.Nome = self.v_nome.get().strip() or f.Nome
            f.Habilitado = self.v_ligado.get()
            f.Gatilho = self.v_gatilho.get().strip()
            f.Negar = self.v_negar.get()
            f.Cooldown = _inteiro(self.v_cooldown.get(), f.Cooldown)
            f.Confirmar = _inteiro(self.v_confirmar.get(), f.Confirmar)
            f.Olhar = max(0, _inteiro(self.v_olhar.get(), f.Olhar))
        nomes = list(self.cbo["values"])
        if self.atual < len(nomes) and nomes[self.atual] != f.Nome:
            nomes[self.atual] = f.Nome
            self.cbo["values"] = nomes
            self.cbo.current(self.atual)

    def _trocar_fluxo(self):
        if self.carregando:
            return
        self._coletar_fluxo()
        self.atual = self.cbo.current()
        self._mostrar_fluxo()

    def _novo_fluxo(self):
        self._coletar_fluxo()
        with self.motor.trava:
            self.cfg.Fluxos.append(Fluxo(f"Fluxo {len(self.cfg.Fluxos) + 1}"))
        self.atual = len(self.cfg.Fluxos) - 1
        self._carregar_fluxos()

    def _mover_fluxo(self, d):
        """Muda a prioridade: quem está mais acima interrompe quem está abaixo."""
        self._coletar_fluxo()
        n = self.atual + d
        fl = self.cfg.Fluxos
        if not (0 <= n < len(fl)):
            return
        with self.motor.trava:
            fl[self.atual], fl[n] = fl[n], fl[self.atual]
        self.atual = n
        self._carregar_fluxos()
        self.status("Prioridade alterada (clique em Salvar)")

    def _excluir_fluxo(self):
        if len(self.cfg.Fluxos) <= 1:
            return
        if not messagebox.askyesno("Noctis", f"Excluir o fluxo '{self.fluxo.Nome}'?", parent=self.r):
            return
        with self.motor.trava:
            del self.cfg.Fluxos[self.atual]
        self.atual = min(self.atual, len(self.cfg.Fluxos) - 1)
        self._carregar_fluxos()

    # ============================================================ passos

    def _atualizar_lista(self, status=None):
        sel = self._passo_sel()
        self.lv.delete(*self.lv.get_children())
        for i, s in enumerate(self.fluxo.Passos):
            if status is not None and i < len(status):
                st = status[i]
            else:
                e = validar_passo(s, self.motor.busca.existe, [f.Nome for f in self.cfg.Fluxos])
                tipo, valor, _ = ler_passo(s)
                q = None if e or tipo not in TIPOS_IMAGEM else self.motor.busca.qualidade(valor)
                st = "✖ " + e if e else ("⚠ " + q if q else "✔")
            self.lv.insert("", "end", iid=str(i), values=(i + 1, s, st))
        self._selecionar(sel)

    def _passo_sel(self):
        s = self.lv.selection()
        return int(s[0]) if s else -1

    def _selecionar(self, i):
        if 0 <= i < len(self.fluxo.Passos):
            self.lv.selection_set(str(i))
            self.lv.see(str(i))

    def _editar_passo(self, novo):
        row = self._passo_sel()
        if not novo and row < 0:
            return
        passos = self.fluxo.Passos
        s = simpledialog.askstring("Passo", AJUDA_PASSO, initialvalue="clicar|" if novo else passos[row], parent=self.r)
        if not s or not s.strip():
            return
        s = s.strip()
        with self.motor.trava:
            if novo:
                alvo = row + 1 if row >= 0 else len(passos)
                passos.insert(alvo, s)
            else:
                alvo = row
                passos[row] = s
        self._atualizar_lista()
        self._selecionar(alvo)
        self._previa_passo()

    def _mover_passo(self, d):
        row = self._passo_sel()
        n = row + d
        passos = self.fluxo.Passos
        if row < 0 or not (0 <= n < len(passos)):
            return
        with self.motor.trava:
            passos[row], passos[n] = passos[n], passos[row]
        self._atualizar_lista()
        self._selecionar(n)

    def _remover_passo(self):
        row = self._passo_sel()
        if row < 0:
            return
        with self.motor.trava:
            del self.fluxo.Passos[row]
        self._atualizar_lista()
        self._selecionar(min(row, len(self.fluxo.Passos) - 1))
        self._previa_passo()

    def _imagem_do_passo(self):
        row = self._passo_sel()
        if row < 0:
            return ""
        tipo, valor, _ = ler_passo(self.fluxo.Passos[row])
        if tipo == "rodizio":
            return alvo_rodizio(valor, self.motor.contadores)[0]
        return valor if tipo in TIPOS_IMAGEM else ""

    # ============================================================ imagens das regras

    def _regras_com_imagem(self):
        """[(fluxo, texto da regra, arquivo, tipo, índice do passo ou -1 = gatilho, posição no rodízio)]"""
        out = []
        with self.motor.trava:
            fluxos = [(f.Nome, f.Gatilho, f.Negar, list(f.Passos)) for f in self.cfg.Fluxos]
        for nome, gat, negar, passos in fluxos:
            gats = [x.strip() for x in (gat or "").split(",") if x.strip() and not x.strip().startswith("#")]
            quando = "quando some" if negar else "quando aparece"
            for j, g in enumerate(gats):
                num = f" {j + 1}/{len(gats)}" if len(gats) > 1 else ""
                out.append((nome, f"Gatilho{num}: {rotulo(g)} ({quando})", g, "gatilho", -1, j))
            for i, s in enumerate(passos):
                tipo, valor, _ = ler_passo(s)
                if tipo in TIPOS_IMAGEM and valor and not valor.startswith("#"):
                    out.append((nome, f"{i + 1}. {VERBO[tipo]} {rotulo(valor)}", valor, tipo, i, -1))
                elif tipo == "rodizio":
                    imgs = ler_rodizio(valor)[0]
                    vez = alvo_rodizio(valor, self.motor.contadores)[1]
                    for j, im in enumerate(imgs):
                        marca = "  ◀ da vez" if j == vez else ""
                        out.append((nome, f"{i + 1}. mapa {j + 1}/{len(imgs)}: {rotulo(im)}{marca}", im, tipo, i, j))
        if self.cfg.ImagemBase:
            out.append(("Zonas", "segura (base)", self.cfg.ImagemBase, "zona", -1, 0))
        if self.cfg.ImagemHostil:
            out.append(("Zonas", "hostil", self.cfg.ImagemHostil, "zona", -1, 0))
        if self.cfg.ImagemBoss:
            out.append(("Horário de boss", "já está no boss: fica", self.cfg.ImagemBoss, "boss", -1, 0))
        if self.cfg.ImagemMenuBoss:
            out.append(("Horário de boss", "menu de horários: ignora", self.cfg.ImagemMenuBoss, "boss", -1, 1))
        for j, (texto, img) in enumerate(((f"boss (tecla {self.cfg.TeclaBoss})", self.cfg.ImagemBuildBoss),
                                          (f"farmar (tecla {self.cfg.TeclaFarm})", self.cfg.ImagemBuildFarm))):
            if img:
                out.append(("Página da build", texto, img, "build", -1, 0))
        return out

    def _atualizar_imagens(self):
        tv = self.tv_img
        sel = self._regra_sel()
        chave_sel = (sel[0], sel[2], sel[4], sel[5]) if sel else None
        tv.delete(*tv.get_children())
        self._regras_img = {}
        pais, escolher = {}, None
        for regra in self._regras_com_imagem():
            fluxo, texto, arq, *_ = regra
            if fluxo not in pais:
                pais[fluxo] = tv.insert("", "end", text=fluxo, open=True, tags=("fluxo",))
            caminho = self._caminho_img(arq)
            img = ler_imagem(caminho) if os.path.isfile(caminho) else None
            if img is None:
                st, tag = "✖ falta", "falta"
            elif avaliar_imagem(img):
                st, tag = f"⚠ {img.shape[1]}x{img.shape[0]}", "ruim"
            else:
                st, tag = f"✔ {img.shape[1]}x{img.shape[0]}", ""
            iid = tv.insert(pais[fluxo], "end", text=texto, values=(st,), tags=(tag,))
            self._regras_img[iid] = regra
            if chave_sel == (regra[0], regra[2], regra[4], regra[5]):
                escolher = iid
        if escolher:
            tv.selection_set(escolher)
            tv.see(escolher)
        self._detalhe_imagem()

    def _regra_sel(self):
        s = self.tv_img.selection()
        return self._regras_img.get(s[0]) if s else None

    def _imagem_sel(self):
        r = self._regra_sel()
        return r[2] if r else ""

    def _detalhe_imagem(self, extra=""):
        r = self._regra_sel()
        self._foto_img = None
        self.lbl_img.configure(image="")
        if not r:
            self.v_img_info.set("Selecione uma regra (as linhas abaixo do nome de cada fluxo)")
            return
        fluxo, texto, arq, tipo, idx, pos = r
        outros = [(f"{x[0]} gatilho" if x[4] < 0 else f"{x[0]} passo {x[4] + 1}")
                  for x in self._regras_img.values() if x[2] == arq and x is not r]
        caminho = self._caminho_img(arq)
        img = ler_imagem(caminho) if os.path.isfile(caminho) else None
        linhas = [f"{arq}: {para_que(arq, tipo)}"]
        if img is None:
            linhas.append("✖ o arquivo não existe: recorte e clique em Colar")
        else:
            aviso = avaliar_imagem(img)
            linhas.append(f"{img.shape[1]}x{img.shape[0]} px" + (f"  ⚠ {aviso}" if aviso else "  (duplo clique abre)"))
            self._foto_img = imagem_tk(img, LARGURA - 16, 52)
            self.lbl_img.configure(image=self._foto_img)
        if outros:
            linhas.append("Trocar vale também para: " + ", ".join(outros))
        if extra:
            linhas.append(extra)
        self.v_img_info.set("\n".join(linhas))

    def _trocar_imagem(self, colar):
        r = self._regra_sel()
        if not r:
            self.aviso("Selecione na lista a regra cuja imagem quer trocar.")
            return
        arq = r[2]
        if self._anexar(arq, colar):        # mesmo nome: a regra continua igual, só a imagem muda
            self.log(f"Imagem trocada: {arq} ({r[0]}: {r[1].replace('  ◀ da vez', '')})")
            self._atualizar_imagens()
            self._atualizar_lista()
            self._previa_gatilho()
            self._previa_passo()

    def _fluxo_sel_img(self):
        """Fluxo da linha selecionada na aba Imagens (linha de regra ou o próprio nome do fluxo)."""
        s = self.tv_img.selection()
        if not s:
            return None
        r = self._regras_img.get(s[0])
        nome = r[0] if r else self.tv_img.item(s[0], "text")
        return next((f for f in self.cfg.Fluxos if f.Nome == nome), None)

    def _mais_gatilho(self):
        """Acrescenta mais uma imagem ao gatilho (basta UMA aparecer). Ex.: outra bandeira, a lápide."""
        f = self._fluxo_sel_img()
        if not f:
            self.aviso("Selecione na lista o fluxo (ou uma regra dele) que vai ganhar mais uma imagem de gatilho.\n\n"
                       "Ex.: Mapa → outra imagem de gente vindo; Morte → a lápide.")
            return
        sugestao = {"mapa": "bandeira2", "morte": "lapide"}.get(f.Nome.lower(), f.Nome.lower() + "2")
        nome = simpledialog.askstring("Imagem no gatilho",
                                      f"Nova imagem para o gatilho de {f.Nome}.\n"
                                      "Antes, recorte no jogo com Win+Shift+S.\n\nNome da imagem:",
                                      initialvalue=sugestao, parent=self.r)
        if not nome or not nome.strip():
            return
        arq = self._anexar(nome.strip(), True)
        if not arq:
            return
        with self.motor.trava:
            atuais = [x.strip() for x in f.Gatilho.split(",") if x.strip()]
            if arq not in atuais:
                f.Gatilho = ",".join(atuais + [arq])
        self.cfg.salvar()
        self.log(f"Gatilho de {f.Nome}: {f.Gatilho}")
        self._mostrar_fluxo()
        self._atualizar_imagens()

    def _tirar_gatilho(self):
        r = self._regra_sel()
        if not r or r[3] != "gatilho":
            self.aviso("Selecione uma linha \"Gatilho\" para tirar essa imagem do gatilho.")
            return
        f = self._fluxo_sel_img()
        with self.motor.trava:
            atuais = [x.strip() for x in f.Gatilho.split(",") if x.strip()]
            if len(atuais) <= 1:
                self.aviso("É a única imagem do gatilho. Use Colar para trocá-la.")
                return
            f.Gatilho = ",".join(a for a in atuais if a != r[2])
        self.cfg.salvar()
        self.log(f"Gatilho de {f.Nome}: {f.Gatilho}")
        self._mostrar_fluxo()
        self._atualizar_imagens()

    def _testar_imagem(self):
        r = self._regra_sel()
        if not r:
            self.aviso("Selecione na lista a regra que quer testar.")
            return
        arq = r[2]

        def tarefa():
            h = self.motor.janela_jogo()
            if not h:
                msg = "✖ janela do jogo não encontrada"
            elif not self.motor.busca.existe(arq):
                msg = "✖ o arquivo não existe"
            else:
                res = self.motor.procurar(h, arq)
                zona = self.motor.zona_agora(h) if r[3] == "zona" else None
                msg = (f"● está na tela agora ({res.pct})" if res.achou else
                       f"○ não está na tela agora (maior semelhança {res.pct}; mínimo {self.cfg.Precisao}%)")
                if r[3] == "build":          # a letra é lida pelo traço, em um canto fixo da tela
                    msg = {"boss": "● build do BOSS ativa agora", "farm": "● build de FARMAR ativa agora",
                           "outra": "○ outra página de build ativa agora"}.get(
                        self.motor.build_agora(h), "○ nenhuma das duas letras na tela agora")
                if zona is not None:         # as duas árvores se parecem: o que vale é a cor
                    msg = f"Pela cor da árvore, agora está em zona {zona.upper()}" if zona else "○ nenhuma árvore na tela agora"
            self.na_tela(lambda: (self._detalhe_imagem(msg), self.log(f"Teste {arq}: {msg}")))

        threading.Thread(target=tarefa, daemon=True).start()

    # ============================================================ trocar imagem

    def _anexar_gatilho(self, colar):
        nome = self._anexar(self.v_gatilho.get().split(",")[0], colar)
        if nome:
            self.v_gatilho.set(nome)
            self._coletar_fluxo()
            self._previa_gatilho()
            self._atualizar_lista()

    def _anexar_passo(self, colar):
        row = self._passo_sel()
        if row < 0:
            self.aviso("Selecione um passo de imagem (clicar, clicaropc ou esperarimg).")
            return
        tipo, valor, tmo = ler_passo(self.fluxo.Passos[row])
        if tipo == "rodizio":
            # substitui a imagem do mapa DA VEZ (para trocar outro, edite o passo ou use Anexar no arquivo)
            alvo = alvo_rodizio(valor, self.motor.contadores)[0]
            if self._anexar(alvo, colar):
                self._atualizar_lista()
                self._previa_passo()
            return
        if tipo not in TIPOS_IMAGEM:
            self.aviso("Este passo não usa imagem. Selecione um passo clicar, clicaropc, esperarimg ou rodizio.")
            return
        nome = self._anexar(valor, colar)
        if nome:
            with self.motor.trava:
                self.fluxo.Passos[row] = montar_passo(tipo, nome, tmo)
            self._atualizar_lista()
            self._selecionar(row)
            self._previa_passo()
            self._previa_gatilho()

    def _anexar(self, nome_atual, colar):
        """Salva a imagem (arquivo ou área de transferência) em img\\ como PNG com o nome do passo."""
        nome_atual = (nome_atual or "").strip()
        sem_nome = not nome_atual or nome_atual.startswith("#")
        if colar:
            img = N.imagem_copiada()
            if img is None:
                self.aviso("Não há imagem copiada.\n\nNo jogo, aperte Win+Shift+S, recorte só o botão/ícone e depois clique em Colar.")
                return None
            if sem_nome:
                nome_atual = (simpledialog.askstring("Colar imagem", "Nome da imagem (ex: botao):", parent=self.r) or "").strip()
                if not nome_atual:
                    return None
        else:
            arq = filedialog.askopenfilename(parent=self.r, title="Anexar imagem",
                                             filetypes=[("Imagens", "*.png *.jpg *.jpeg *.bmp *.webp"), ("Todos", "*.*")])
            if not arq:
                return None
            img = ler_imagem(arq)
            if img is None:
                self.aviso("Não foi possível ler essa imagem.", erro=True)
                return None
            if sem_nome:
                nome_atual = os.path.splitext(os.path.basename(arq))[0]

        pasta = PASTA_IMG
        if colar:
            # REGRA: recorte feito com o jogo em outra resolução vale só nela (img\\<altura>p); as do PC continuam iguais
            busca = self.motor.busca
            jogo = self.motor.janela_jogo()
            altura = N.area_cliente(jogo)[3] if jogo else 0
            if altura and busca.resolucao_propria(altura):
                pasta = busca.pasta_resolucao(altura)
                os.makedirs(pasta, exist_ok=True)
        base = os.path.splitext(nome_atual)[0]
        nome = "".join(c if c not in '\\/:*?"<>|' else "_" for c in base) + ".png"
        destino = os.path.join(pasta, nome)
        if os.path.isfile(destino):          # guarda a anterior em img/antigas (dá para voltar)
            try:
                antigas = os.path.join(PASTA_IMG, "antigas")
                os.makedirs(antigas, exist_ok=True)
                os.replace(destino, os.path.join(antigas, f"{os.path.splitext(nome)[0]}_{time.strftime('%Y%m%d-%H%M%S')}.png"))
            except OSError:
                pass
        if not salvar_png(img, destino):
            self.aviso(f"Não foi possível salvar {nome}", erro=True)
            return None
        self.motor.busca.esquecer(nome)
        onde = "" if pasta == PASTA_IMG else f", só para a resolução {os.path.basename(pasta)}"
        self.log(f"Imagem anexada: {nome} ({img.shape[1]}x{img.shape[0]} px{onde})")
        self.status("Imagem: " + nome)
        aviso = avaliar_imagem(img)
        if aviso:
            self.log(f"   ⚠ {nome}: {aviso}")
            self.aviso(f"{nome} ({img.shape[1]}x{img.shape[0]} px): {aviso}.\n\n"
                       "Imagens muito pequenas ou lisas (ex.: uma só barrinha do ≡) combinam com qualquer coisa "
                       "na tela e causam cliques errados. Recorte o ícone/texto inteiro, sem fundo sobrando.")
        return nome

    def _previa_gatilho(self):
        self._previa(self.v_prev_g, self.v_gatilho.get().strip(), "(sem gatilho: roda periodicamente)")

    def _previa_passo(self):
        if self._passo_sel() < 0:
            self._previa(self.v_prev_p, "", "Selecione um passo")
        else:
            self._previa(self.v_prev_p, self._imagem_do_passo(), "")

    def _previa(self, var, nome, vazio):
        """Resumo da imagem em texto (a imagem abre com duplo clique)."""
        if not nome:
            var.set(vazio)
            return
        if nome.startswith("#"):
            var.set("Cor " + nome)
            return
        arq = self._caminho_img(nome)
        img = ler_imagem(arq) if os.path.isfile(arq) else None
        if img is None:
            var.set(f"✖ {nome} não existe: use Anexar ou Colar")
            return
        aviso = avaliar_imagem(img)
        var.set(f"{nome}  {img.shape[1]}x{img.shape[0]} px" + (f"  ⚠ {aviso}" if aviso else "  (duplo clique abre)"))

    def _caminho_img(self, nome):
        """O recorte da resolução atual do jogo (img\\<altura>p), se houver; senão o de referência."""
        jogo = self.motor.janela_jogo()
        if jogo:
            self.motor.busca.definir_altura(N.area_cliente(jogo)[3])
        return self.motor.busca._arquivo((nome or "").strip())[0]

    def _abrir_imagem(self, nome):
        arq = self._caminho_img(nome)
        if nome and os.path.isfile(arq):
            os.startfile(arq)

    # ============================================================ ajustes

    def _carregar_ajustes(self):
        c = self.cfg
        self.v_janela.set(c.Janela)
        self.v_area.set(c.Area)
        self.v_admin.set(c.Admin)
        self.v_escalas.set(c.Escalas)
        self.v_ocultar.set(c.OcultarNaCaptura)
        self.v_ligar.set(c.LigarAoAbrir)

        for k, v in self.v_num.items():
            v.set(str(getattr(c, k)))
        for k, v in self.v_hk.items():
            v.set(getattr(c, k))
        self.v_tecla_base.set(c.TeclaBase)
        self.v_tecla_boss.set(c.TeclaBoss)
        self.v_tecla_farm.set(c.TeclaFarm)

    def salvar(self):
        self._coletar_fluxo()
        c = self.cfg
        pedir_admin = self.v_admin.get() and not c.Admin and not N.eh_admin()
        c.Janela = N.normalizar_processo(self.v_janela.get())
        c.Area = self.v_area.get().strip()
        c.Admin = self.v_admin.get()
        c.Escalas = self.v_escalas.get()
        c.OcultarNaCaptura = self.v_ocultar.get()
        c.LigarAoAbrir = self.v_ligar.get()
        limites = {"Intervalo": (10, 5000), "Precisao": (30, 100), "Timeout": (100, 120_000),
                   "DuracaoTecla": (1, 1000), "AtrasoTecla": (0, 2000), "AtrasoClique": (0, 2000),
                   "EsperaBase": (0, 120_000), "BossSegundos": (0, 3600), "RadarMs": (0, 60_000)}
        for k, v in self.v_num.items():
            a, b = limites[k]
            setattr(c, k, max(a, min(b, _inteiro(v.get(), getattr(c, k)))))
        for k, v in self.v_hk.items():
            setattr(c, k, v.get().strip())
        if N.codigo_tecla(self.v_tecla_base.get()):
            c.TeclaBase = self.v_tecla_base.get().strip()
        for k, v in (("TeclaBoss", self.v_tecla_boss), ("TeclaFarm", self.v_tecla_farm)):
            t = v.get().strip()
            if not t or N.codigo_tecla(t):          # vazio = não troca de build
                setattr(c, k, t)
        self.v_janela.set(c.Janela)
        self._carregar_ajustes()
        with self.motor.trava:
            c.salvar()
        self.motor.busca.esquecer()
        self._aplicar_ocultar()
        self._registrar_atalhos()
        self._mostrar_atalhos()
        self._atualizar_lista()
        self.log("Configuração salva")
        self.status("Salvo")
        if pedir_admin and messagebox.askyesno("Noctis", "Reiniciar agora como administrador?", parent=self.r):
            self.motor.parar()
            self.r.destroy()
            reiniciar(admin=True)

    def pegar_janela(self):
        self.status("Clique na janela do jogo (10 s)...")
        fim = time.monotonic() + 10

        def checar():
            h = N.GetForegroundWindow()
            if h and N.pid_da_janela(h) != N.MEU_PID:
                self.v_janela.set(N.nome_processo(h))
                self.status(f"Jogo: {self.v_janela.get()} (clique em Salvar)")
            elif time.monotonic() > fim:
                self.status("Nenhuma janela escolhida")
            else:
                self.r.after(150, checar)

        checar()

    def definir_area(self):
        h = self.motor.janela_jogo()
        if not h:
            self.aviso("Janela do jogo não encontrada. Abra o jogo (ou use Pegar) primeiro.")
            return
        self.motor.focar_jogo()
        s = SeletorArea(self.r)
        self.r.wait_window(s)
        if s.resultado:
            cx, cy, _, _ = N.area_cliente(h)
            x, y, w, hh = s.resultado
            self.v_area.set(f"{x - cx},{y - cy},{w},{hh}")
            self.status("Área definida (clique em Salvar)")
        self.mostrar()


def _inteiro(s, padrao):
    try:
        return int(str(s).strip())
    except ValueError:
        return padrao


def _comando():
    """(executável, argumentos fixos) para reabrir o Noctis: o próprio .exe ou pythonw + Noctis.pyw."""
    if getattr(sys, "frozen", False):
        return sys.executable, []
    script = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "Noctis.pyw")
    return sys.executable.replace("python.exe", "pythonw.exe"), [script]


def reiniciar(admin, extras=()):
    exe, fixos = _comando()
    params = " ".join(f'"{a}"' for a in [*fixos, *extras])
    if admin:
        return N.reiniciar_como_admin(exe, params)
    N.ShellExecuteW(None, "open", exe, params, None, 1)
    return True


def caminho_icone():
    """noctis.ico: dentro do .exe (PyInstaller) ou na pasta recursos."""
    base = getattr(sys, "_MEIPASS", None) or os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "recursos")
    arq = os.path.join(base, "noctis.ico")
    return arq if os.path.isfile(arq) else None


def nova_raiz():
    """Janela raiz com o ícone do Noctis (sem a pena do Tk) em todas as janelas e diálogos."""
    raiz = tk.Tk()
    ico = caminho_icone()
    if ico:
        try:
            raiz.iconbitmap(default=ico)
        except tk.TclError:
            pass
    return raiz


def main():
    N.tornar_dpi_aware()
    # identidade própria na barra de tarefas (não agrupa com o Python nem usa o ícone dele)
    try:
        N.shell32.SetCurrentProcessExplicitAppUserModelID("Noctis.Ferramenta")
    except Exception:
        pass
    mutex = N.instancia_unica()
    if not mutex:
        r = nova_raiz()
        r.withdraw()
        messagebox.showinfo("Noctis", "O Noctis já está aberto.", parent=r)
        r.destroy()
        return
    cfg, origem = carregar_config()
    args = [a.lower() for a in sys.argv[1:]]
    if cfg.Admin and not N.eh_admin() and "/semadmin" not in args:
        N.CloseHandle(mutex)
        if reiniciar(admin=True, extras=sys.argv[1:]):
            return
        mutex = N.instancia_unica()   # UAC recusado: segue sem administrador
    raiz = nova_raiz()
    App(raiz, cfg, origem, minimizado="/bandeja" in args)
    raiz.mainloop()
