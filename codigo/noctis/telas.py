"""Montagem das telas: só layout. O que cada botão faz está em app.py."""
import os
import tkinter as tk
from tkinter import ttk

from .componentes import CartaoFluxo
from .config import PASTA
from .tema import COR, FONTE

LARGURA = 372            # largura útil do conteúdo


def _botoes(dono, itens, linha, **grid):
    """Linha de botões com a mesma largura. itens: (texto, comando)"""
    f = ttk.Frame(dono)
    f.grid(row=linha, column=0, sticky="ew", **grid)
    for i, (texto, comando) in enumerate(itens):
        ttk.Button(f, text=texto, command=comando).grid(row=0, column=i, sticky="ew", padx=(0 if i == 0 else 4, 0))
        f.columnconfigure(i, weight=1)
    return f


class Telas:
    """Mixin de App: cria os widgets e as variáveis de tela."""

    # cores da atividade por tipo de ação
    CORES_LOG = (
        ("erro", COR["erro"], ("✖", "erro:", "erro na", "não achou", "falhou", "inválid", "não existe", "desconhecida")),
        ("aviso", COR["aviso"], ("⏸", "↺", "aviso", "⚠", "interromp", "sem foco", "em uso", "desligado", "pulou")),
        ("ok", COR["ok"], ("✔", "concluíd", "trocou para", "confirmou", "ligado", "salva", "anexada", "encontrado")),
        ("acao", COR["acao"], ("▶", "apertou", "clicou", "esperou", "contou", "base")),
    )

    def _montar(self):
        self._cabecalho()
        self._rodape()           # antes das abas, para nunca ser espremido para fora da janela
        self.abas = ttk.Notebook(self.r)
        self.abas.pack(fill="both", expand=True)
        self._aba_inicio()
        self._aba_imagens()
        self._aba_regras()
        self._aba_ajustes()
        self.abas.bind("<<NotebookTabChanged>>", lambda e: self._ao_trocar_aba())

    def _pagina(self, titulo):
        p = ttk.Frame(self.abas, padding=(12, 10, 12, 4))
        p.columnconfigure(0, weight=1, minsize=LARGURA)
        self.abas.add(p, text=titulo)
        return p

    def _cabecalho(self):
        f = ttk.Frame(self.r, padding=(12, 10, 12, 8))
        f.pack(fill="x")
        f.columnconfigure(1, weight=1)
        self.cv_lua = tk.Canvas(f, width=30, height=30, bg=COR["fundo"], highlightthickness=0)
        self.lua = self.cv_lua.create_oval(3, 5, 27, 29, width=0, fill=COR["apagado"])
        self.cv_lua.create_oval(12, 0, 34, 22, width=0, fill=COR["fundo"])
        self.cv_lua.grid(row=0, column=0, rowspan=2, padx=(0, 10))
        ttk.Label(f, text="Noctis", font=(FONTE, 13, "bold")).grid(row=0, column=1, sticky="w")
        self.v_status = tk.StringVar()
        ttk.Label(f, textvariable=self.v_status, style="Suave.TLabel", width=34).grid(row=1, column=1, sticky="w")
        self.bt_ativo = ttk.Button(f, text="Ligar", style="Principal.TButton", width=10,
                                   command=lambda: self.alternar_ativo(not self.motor.ativo))
        self.bt_ativo.grid(row=0, column=2, rowspan=2, ipady=4)

    def _mostrar_ativo(self, ligado):
        """Lua acesa e botão 'Desligar' enquanto está vigiando."""
        self.bt_ativo.configure(text="Desligar" if ligado else "Ligar",
                                style="TButton" if ligado else "Principal.TButton")
        self.cv_lua.itemconfigure(self.lua, fill=COR["luar"] if ligado else COR["apagado"])

    def _rodape(self):
        f = ttk.Frame(self.r, padding=(12, 6, 12, 10))
        f.pack(side="bottom", fill="x")
        self.v_atalhos = tk.StringVar()
        ttk.Label(f, textvariable=self.v_atalhos, style="Suave.TLabel").pack(side="left")
        ttk.Button(f, text="Salvar", command=self.salvar).pack(side="right")

    def _mostrar_atalhos(self):
        c = self.cfg
        self.v_atalhos.set(f"{c.HkToggle} liga e desliga, {c.HkConfig} mostra a janela")

    # ============================================================ Início

    def _aba_inicio(self):
        p = self._pagina("Início")
        self.quadro_cartoes = ttk.Frame(p)
        self.quadro_cartoes.grid(row=0, column=0, sticky="ew")
        self.quadro_cartoes.columnconfigure(0, weight=1)
        self.cartoes = []

        f = ttk.Frame(p)
        f.grid(row=1, column=0, sticky="ew", pady=(8, 0))
        f.columnconfigure(0, weight=1)
        self.v_rodizio, self.v_rodizio_info = tk.StringVar(), tk.StringVar()
        ttk.Label(f, textvariable=self.v_rodizio, style="Titulo.TLabel").grid(row=0, column=0, sticky="w")
        ttk.Label(f, textvariable=self.v_rodizio_info, style="Suave.TLabel").grid(row=1, column=0, sticky="w")
        ttk.Button(f, text="Voltar ao 1º mapa", command=self._zerar_rodizio).grid(row=0, column=1, rowspan=2)

        f = ttk.Frame(p)
        f.grid(row=2, column=0, sticky="nsew", pady=(10, 4))
        p.rowconfigure(2, weight=1)
        self.txt = tk.Text(f, height=10, width=10, bg=COR["console"], fg=COR["texto"], highlightthickness=0,
                           font=("Consolas", 9), wrap="word", relief="flat", padx=8, pady=6, spacing1=1,
                           state="disabled", cursor="arrow")
        sb = ttk.Scrollbar(f, orient="vertical", command=self.txt.yview)
        self.txt.configure(yscrollcommand=sb.set)
        sb.pack(side="right", fill="y")
        self.txt.pack(side="left", fill="both", expand=True)
        self.txt.tag_configure("hora", foreground=COR["apagado"])
        for tag, cor, _ in self.CORES_LOG:
            self.txt.tag_configure(tag, foreground=cor)
        menu = tk.Menu(self.txt, tearoff=0)
        menu.add_command(label="Copiar tudo", command=self._copiar_log)
        menu.add_command(label="Limpar", command=self._limpar_log)
        self.txt.bind("<Button-3>", lambda e: menu.tk_popup(e.x_root, e.y_root))

    def _atualizar_painel(self, linhas):
        while len(self.cartoes) < len(linhas):
            c = CartaoFluxo(self.quadro_cartoes)
            c.grid(row=len(self.cartoes), column=0, sticky="ew", pady=(0, 4))
            self.cartoes.append(c)
        while len(self.cartoes) > len(linhas):
            self.cartoes.pop().destroy()
        for c, (i, (nome, gat, est)) in zip(self.cartoes, enumerate(linhas, 1)):
            c.mostrar(i, nome, gat, est)

    # ============================================================ Imagens

    def _aba_imagens(self):
        """Todas as imagens, regra por regra: selecione a regra, veja a imagem e troque."""
        p = self._pagina("Imagens")
        ttk.Label(p, text="No jogo, recorte com Win+Shift+S. Depois escolha a regra e clique em Colar.",
                  style="Suave.TLabel", wraplength=LARGURA, justify="left").grid(row=0, column=0, sticky="w")
        self.tv_img = ttk.Treeview(p, columns=("st",), show="tree", height=9, selectmode="browse")
        self.tv_img.column("#0", width=LARGURA - 90, stretch=True, anchor="w")
        self.tv_img.column("st", width=90, stretch=False, anchor="w")
        self.tv_img.tag_configure("fluxo", foreground=COR["luar"])
        self.tv_img.tag_configure("ruim", foreground=COR["aviso"])
        self.tv_img.tag_configure("falta", foreground=COR["erro"])
        self.tv_img.grid(row=1, column=0, sticky="nsew", pady=(6, 0))
        p.rowconfigure(1, weight=1)
        self.tv_img.bind("<<TreeviewSelect>>", lambda e: self._detalhe_imagem())
        self.tv_img.bind("<Double-1>", lambda e: self._abrir_imagem(self._imagem_sel()))
        self._regras_img = {}

        _botoes(p, (("Colar", lambda: self._trocar_imagem(True)),
                    ("Anexar", lambda: self._trocar_imagem(False)),
                    ("Está na tela?", self._testar_imagem),
                    ("Abrir", lambda: self._abrir_imagem(self._imagem_sel()))), 2, pady=(6, 0))

        # alturas fixas: a janela não muda de tamanho ao trocar de regra
        caixa = tk.Frame(p, bg=COR["console"], height=60)
        caixa.grid(row=3, column=0, sticky="ew", pady=(6, 0))
        caixa.pack_propagate(False)
        self.lbl_img = tk.Label(caixa, bg=COR["console"], bd=0)
        self.lbl_img.pack(expand=True)
        self._foto_img = None
        self.v_img_info = tk.StringVar()
        tk.Label(p, textvariable=self.v_img_info, bg=COR["fundo"], fg=COR["texto"], wraplength=LARGURA,
                 justify="left", anchor="nw", height=5).grid(row=4, column=0, sticky="ew", pady=(4, 0))
        _botoes(p, (("Somar imagem ao gatilho", self._mais_gatilho),
                    ("Tirar do gatilho", self._tirar_gatilho)), 5, pady=(2, 4))

    # ============================================================ Regras

    def _aba_regras(self):
        p = self._pagina("Regras")
        self.v_nome, self.v_ligado = tk.StringVar(), tk.BooleanVar()
        self.v_gatilho, self.v_negar = tk.StringVar(), tk.BooleanVar()
        self.v_cooldown, self.v_confirmar, self.v_olhar = tk.StringVar(), tk.StringVar(), tk.StringVar()

        # qual fluxo; a ordem da lista é a prioridade
        f = ttk.Frame(p)
        f.grid(row=0, column=0, sticky="ew")
        self.cbo = ttk.Combobox(f, state="readonly", width=13)
        self.cbo.pack(side="left")
        self.cbo.bind("<<ComboboxSelected>>", lambda e: self._trocar_fluxo())
        ttk.Checkbutton(f, text="Ligado", variable=self.v_ligado).pack(side="left", padx=(10, 0))
        for texto, comando in (("Excluir", self._excluir_fluxo), ("Novo", self._novo_fluxo),
                               ("▼", lambda: self._mover_fluxo(1)), ("▲", lambda: self._mover_fluxo(-1))):
            ttk.Button(f, text=texto, command=comando).pack(side="right", padx=(4, 0))

        ttk.Label(p, text="Quando disparar", style="Titulo.TLabel").grid(row=1, column=0, sticky="w", pady=(10, 2))
        f = ttk.Frame(p)
        f.grid(row=2, column=0, sticky="ew")
        f.columnconfigure(1, weight=1)
        ttk.Label(f, text="Nome", style="Suave.TLabel").grid(row=0, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(f, textvariable=self.v_nome).grid(row=0, column=1, columnspan=3, sticky="ew", pady=1)
        ttk.Label(f, text="Imagem", style="Suave.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8))
        ttk.Entry(f, textvariable=self.v_gatilho).grid(row=1, column=1, sticky="ew", pady=1)
        self.v_gatilho.trace_add("write", lambda *a: None if self.carregando else self._previa_gatilho())
        ttk.Button(f, text="Colar", command=lambda: self._anexar_gatilho(True)).grid(row=1, column=2, padx=(4, 0))
        ttk.Button(f, text="Anexar", command=lambda: self._anexar_gatilho(False)).grid(row=1, column=3, padx=(4, 0))
        self.v_prev_g = tk.StringVar()
        lbl = ttk.Label(f, textvariable=self.v_prev_g, style="Suave.TLabel", cursor="hand2", width=10)
        lbl.grid(row=2, column=1, columnspan=3, sticky="ew")
        lbl.bind("<Double-Button-1>", lambda e: self._abrir_imagem(self.v_gatilho.get()))
        ttk.Checkbutton(p, text="Disparar quando a imagem NÃO estiver na tela", variable=self.v_negar).grid(
            row=3, column=0, sticky="w")

        f = ttk.Frame(p)
        f.grid(row=4, column=0, sticky="ew", pady=(2, 0))
        for i, (texto, var, ate, inc) in enumerate((("Repetir a cada (ms)", self.v_cooldown, 3_600_000, 100),
                                                    ("Confirmar por (ms)", self.v_confirmar, 600_000, 100),
                                                    ("Olhar a cada (ms)", self.v_olhar, 600_000, 500))):
            esq = 0 if i == 0 else 6
            ttk.Label(f, text=texto, style="Suave.TLabel").grid(row=0, column=i, sticky="w", padx=(esq, 0))
            ttk.Spinbox(f, from_=0, to=ate, increment=inc, width=8, textvariable=var).grid(
                row=1, column=i, sticky="ew", padx=(esq, 0))
            f.columnconfigure(i, weight=1, uniform="t")

        ttk.Label(p, text="O que fazer", style="Titulo.TLabel").grid(row=5, column=0, sticky="w", pady=(10, 2))
        self.lv = ttk.Treeview(p, columns=("n", "passo", "st"), show="", height=7, selectmode="browse")
        for col, w in (("n", 24), ("passo", LARGURA - 134), ("st", 110)):
            self.lv.column(col, width=w, stretch=col == "passo", anchor="w")
        self.lv.grid(row=6, column=0, sticky="nsew")
        p.rowconfigure(6, weight=1)
        self.lv.bind("<Double-1>", lambda e: self._editar_passo(False))
        self.lv.bind("<<TreeviewSelect>>", lambda e: self._previa_passo())
        self.v_prev_p = tk.StringVar()
        lbl = ttk.Label(p, textvariable=self.v_prev_p, style="Suave.TLabel", cursor="hand2", width=10)
        lbl.grid(row=7, column=0, sticky="ew", pady=(2, 0))
        lbl.bind("<Double-Button-1>", lambda e: self._abrir_imagem(self._imagem_do_passo()))
        _botoes(p, (("Novo", lambda: self._editar_passo(True)), ("Editar", lambda: self._editar_passo(False)),
                    ("▲", lambda: self._mover_passo(-1)), ("▼", lambda: self._mover_passo(1)),
                    ("Remover", self._remover_passo)), 8, pady=(4, 0))
        _botoes(p, (("Testar gatilho", self.testar_gatilho), ("Conferir imagens", self.verificar),
                    ("Rodar agora", self.rodar_fluxo)), 9, pady=(4, 4))

    # ============================================================ Ajustes

    def _aba_ajustes(self):
        p = self._pagina("Ajustes")
        self.v_tecla_boss, self.v_tecla_farm = tk.StringVar(), tk.StringVar()
        self.v_janela, self.v_area, self.v_tecla_base = tk.StringVar(), tk.StringVar(), tk.StringVar()
        self.v_admin, self.v_escalas, self.v_ocultar = tk.BooleanVar(), tk.BooleanVar(), tk.BooleanVar()
        self.v_ligar = tk.BooleanVar()

        ttk.Label(p, text="Jogo", style="Titulo.TLabel").grid(row=0, column=0, sticky="w", pady=(0, 2))
        f = ttk.Frame(p)
        f.grid(row=1, column=0, sticky="ew")
        f.columnconfigure(1, weight=1)
        for i, (texto, var, bt, cmd) in enumerate((("Programa", self.v_janela, "Escolher", self.pegar_janela),
                                                   ("Área de busca", self.v_area, "Marcar", self.definir_area))):
            ttk.Label(f, text=texto, style="Suave.TLabel").grid(row=i, column=0, sticky="w", padx=(0, 8))
            ttk.Entry(f, textvariable=var).grid(row=i, column=1, sticky="ew", pady=1)
            ttk.Button(f, text=bt, command=cmd).grid(row=i, column=2, sticky="ew", padx=(4, 0))
        f = ttk.Frame(p)
        f.grid(row=2, column=0, sticky="ew", pady=(4, 0))
        for i, (texto, var) in enumerate((("Ligar ao abrir", self.v_ligar), ("Abrir como administrador", self.v_admin),
                                          ("Testar várias escalas", self.v_escalas),
                                          ("Ocultar das capturas", self.v_ocultar))):
            ttk.Checkbutton(f, text=texto, variable=var).grid(row=i // 2, column=i % 2, sticky="w")
            f.columnconfigure(i % 2, weight=1, uniform="c")

        ttk.Label(p, text="Tempos e precisão", style="Titulo.TLabel").grid(row=3, column=0, sticky="w", pady=(10, 2))
        self.v_num = {}
        campos = (("RadarMs", "Espera do radar ao chegar no mapa (ms)", 0, 60_000, 500),
                  ("BossSegundos", "Tempo no boss (segundos)", 0, 3600, 30),
                  ("EsperaBase", "Espera na base após teleportar (ms)", 0, 120_000, 1000), ("Precisao", "Precisão mínima (%)", 30, 100, 1),
                  ("Intervalo", "Intervalo de busca (ms)", 10, 5000, 10), ("Timeout", "Procurar imagem por (ms)", 100, 120_000, 100),
                  ("DuracaoTecla", "Tecla pressionada (ms)", 1, 1000, 5), ("AtrasoTecla", "Pausa após tecla (ms)", 0, 2000, 5),
                  ("AtrasoClique", "Pausa do clique (ms)", 0, 2000, 5))
        f = ttk.Frame(p)
        f.grid(row=4, column=0, sticky="ew")
        f.columnconfigure(0, weight=1)
        for i, (k, texto, a, b, inc) in enumerate(campos):
            self.v_num[k] = v = tk.StringVar()
            ttk.Label(f, text=texto, style="Suave.TLabel").grid(row=i, column=0, sticky="w")
            ttk.Spinbox(f, from_=a, to=b, increment=inc, width=9, textvariable=v).grid(row=i, column=1, sticky="e", pady=1)

        ttk.Label(p, text="Teclas", style="Titulo.TLabel").grid(row=5, column=0, sticky="w", pady=(10, 2))
        self.v_hk = {k: tk.StringVar() for k in ("HkToggle", "HkRodar", "HkConfig")}
        f = ttk.Frame(p)
        f.grid(row=6, column=0, sticky="ew")
        for i, (texto, var) in enumerate((("Liga/desliga", self.v_hk["HkToggle"]), ("Rodar agora", self.v_hk["HkRodar"]),
                                          ("Janela", self.v_hk["HkConfig"]), ("Ir à base", self.v_tecla_base))):
            esq = 0 if i == 0 else 6
            ttk.Label(f, text=texto, style="Suave.TLabel").grid(row=0, column=i, sticky="w", padx=(esq, 0))
            ttk.Entry(f, textvariable=var, width=7).grid(row=1, column=i, sticky="ew", padx=(esq, 0))
            f.columnconfigure(i, weight=1, uniform="k")

        f = ttk.Frame(p)
        f.grid(row=7, column=0, sticky="ew", pady=(4, 0))
        for i, (texto, var) in enumerate((("Build do boss", self.v_tecla_boss), ("Build de farmar", self.v_tecla_farm))):
            ttk.Label(f, text=texto, style="Suave.TLabel").grid(row=0, column=2 * i, sticky="w", padx=(0 if i == 0 else 12, 6))
            ttk.Entry(f, textvariable=var, width=7).grid(row=0, column=2 * i + 1, sticky="w")

        # regras fixas do motor (não dependem da configuração)
        ttk.Label(p, style="Suave.TLabel", justify="left", wraplength=LARGURA,
                  text="Regras fixas: trocar de mapa é sempre base e depois o próximo mapa. Um erro leva à troca "
                       "de mapa. Se o suporte sair sozinho, ele volta no mesmo mapa. Na base, gente no mapa é ignorada.").grid(
            row=8, column=0, sticky="w", pady=(10, 0))
        ttk.Button(p, text="Abrir pasta de dados", command=lambda: os.startfile(PASTA)).grid(
            row=9, column=0, sticky="w", pady=(8, 4))
