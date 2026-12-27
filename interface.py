"""Janelas do tradutor: menu, Live Translate (com legenda) e Translate (texto)."""

import json
import logging
import queue
import threading
import tkinter as tk

import customtkinter as ctk

import captura
from motor import IDIOMAS, NOMES_IDIOMAS, PASTA, Modelos, Sessao, TradutorTexto

FUNDO = "#17191d"
PAINEL = "#212429"
CAMPO = "#2c3037"
CAMPO_ATIVO = "#3a3f48"
REALCE = "#4c8dff"
REALCE_FORTE = "#3a78e6"
PARAR = "#e5534b"
TEXTO = "#f3f4f6"
APAGADO = "#9aa1ac"
PROVISORIO = "#b9c0ca"

AUTOMATICO = "Automático (o que estiver tocando)"
PC = "Todo o som do PC"
MICROFONE = "Microfone: "
DETECTAR = "Detectar idioma"
LOCAL = "Tradução local"
GOOGLE = "Google"
MAX_LEGENDAS = 300
ESPERA_DIGITACAO = 500  # milissegundos sem digitar antes de traduzir o texto
IDIOMAS_TEXTO = {"Português": "pt", **{n: c for n, c in IDIOMAS.items() if c}}


class Preferencias:
    """Escolhas do usuário, guardadas em um arquivo ao lado do programa."""

    def __init__(self):
        self.caminho = PASTA / "preferencias.json"
        try:
            self.valores = json.loads(self.caminho.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            self.valores = {}
        if not isinstance(self.valores, dict):
            self.valores = {}

    def ler(self, chave, validos, padrao):
        valor = self.valores.get(chave)
        return valor if valor in validos else padrao

    def salvar(self, **novos):
        self.valores.update(novos)
        try:
            self.caminho.write_text(
                json.dumps(self.valores, ensure_ascii=False, indent=2), encoding="utf-8"
            )
        except OSError:
            logging.exception("Não foi possível salvar as preferências")


def criar_menu(dono, valores, largura, cor=CAMPO, negrito=False, comando=None):
    return ctk.CTkOptionMenu(
        dono,
        values=valores,
        width=largura,
        command=comando,
        dynamic_resizing=False,
        fg_color=cor,
        button_color=cor,
        button_hover_color=CAMPO_ATIVO,
        text_color=TEXTO,
        text_color_disabled=TEXTO,
        dropdown_fg_color=CAMPO,
        dropdown_hover_color=REALCE_FORTE,
        dropdown_text_color=TEXTO,
        font=("Segoe UI Semibold", 14) if negrito else ("Segoe UI", 13),
        dropdown_font=("Segoe UI", 13),
    )


def criar_chave(dono, texto, comando=None):
    return ctk.CTkSwitch(
        dono,
        text=texto,
        command=comando,
        progress_color=REALCE,
        text_color=APAGADO,
        font=("Segoe UI", 12),
        switch_width=34,
        switch_height=18,
    )


def criar_botao(dono, texto, comando, largura=90):
    return ctk.CTkButton(
        dono,
        text=texto,
        command=comando,
        width=largura,
        fg_color=CAMPO,
        hover_color=CAMPO_ATIVO,
        text_color=TEXTO,
        font=("Segoe UI", 12),
    )


class Painel(ctk.CTkFrame):
    """Área de texto com frases confirmadas e, no fim, as provisórias."""

    def __init__(self, dono, titulo, tamanho, cor, raio=14):
        super().__init__(dono, fg_color=PAINEL, corner_radius=raio)
        self.titulo = ctk.CTkLabel(
            self, text=titulo, text_color=APAGADO, font=("Segoe UI", 12), anchor="w"
        )
        self.titulo.pack(fill="x", padx=16, pady=(10, 0))
        rolagem = ctk.CTkScrollbar(self, fg_color=PAINEL, button_color=CAMPO, width=12)
        rolagem.pack(side="right", fill="y", padx=(0, 4), pady=(0, 10))
        self.texto = tk.Text(
            self,
            bg=PAINEL,
            fg=cor,
            font=("Segoe UI", tamanho),
            wrap="word",
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=8,
            width=1,
            height=1,
            cursor="arrow",
            spacing1=5,
            spacing3=5,
            state="disabled",
            yscrollcommand=rolagem.set,
        )
        self.texto.pack(side="left", fill="both", expand=True, padx=(8, 0), pady=(2, 12))
        rolagem.configure(command=self.texto.yview)
        self.texto.tag_configure("provisoria", foreground=PROVISORIO)
        self.texto.tag_configure("dica", foreground=APAGADO)
        self.frases = 0
        # O que vem depois da marca "fim" ainda pode mudar.
        self.texto.mark_set("fim", "1.0")

    def confirmar(self, frase):
        self._editar(lambda: self._inserir_confirmada(frase))

    def _inserir_confirmada(self, frase):
        self.texto.insert("fim", frase + "\n")
        self.frases += 1
        if self.frases > MAX_LEGENDAS:
            self.texto.delete("1.0", "2.0")
            self.frases -= 1

    def provisorias(self, frases, estilo="provisoria"):
        def trocar():
            inicio = self.texto.index("fim")
            # Com "end", o Tk apagaria também a quebra de linha antes da marca.
            self.texto.delete("fim", "end-1c")
            self.texto.insert("end", "\n".join(frases), estilo)
            self.texto.mark_set("fim", inicio)

        self._editar(trocar)

    def limpar(self):
        # Só as confirmadas: a parte provisória é refeita a cada atualização.
        self._editar(lambda: self.texto.delete("1.0", "fim"))
        self.frases = 0

    def fonte(self, tamanho):
        self.texto.configure(font=("Segoe UI", tamanho))

    def _editar(self, mudanca):
        no_final = self.texto.yview()[1] >= 0.99
        self.texto.configure(state="normal")
        mudanca()
        self.texto.configure(state="disabled")
        if no_final:
            self.texto.see("end")


class JanelaFilha(ctk.CTkToplevel):
    """Base das telas abertas pelo menu."""

    def __init__(self, app, titulo, tamanho, minimo):
        super().__init__(app, fg_color=FUNDO)
        self.app = app
        self.title(titulo)
        self.geometry(tamanho)
        self.minsize(*minimo)
        self.protocol("WM_DELETE_WINDOW", self.fechar)
        self.after(150, self.trazer)

    def trazer(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def fechar(self):
        self.destroy()
        self.app.janela_fechada(self)


class JanelaLive(JanelaFilha):
    """Live Translate: ouve o áudio e legenda enquanto a pessoa fala."""

    MINIMO = (800, 320)
    MINIMO_LEGENDA = (600, 150)

    def __init__(self, app):
        super().__init__(app, "Live Translate", "860x500", self.MINIMO)
        self.eventos = queue.Queue()
        self.sessao = None
        self.microfones = {}
        self.fonte_atual = ""
        self.provisorias = {}  # número da frase -> legenda ainda não confirmada
        self.ultima_confirmada = -1
        self.so_legenda = False
        self.tamanho_letra = app.preferencias.ler("legenda_fonte", range(10, 41), 15)
        self.modelos = app.modelos
        self._montar()
        self._restaurar_preferencias()
        self._mostrar_provisorias()
        self.after(100, self._ler_eventos)
        self.atualizar_fontes()

    # --- Montagem ---

    def _montar(self):
        app = self.app
        self.topo = ctk.CTkFrame(self, fg_color="transparent")
        self.topo.pack(fill="x", padx=14, pady=(12, 0))
        ctk.CTkLabel(self.topo, text="Ouvir", text_color=APAGADO, font=("Segoe UI", 13)).pack(
            side="left", padx=(4, 10)
        )
        self.menu_fonte = criar_menu(self.topo, [AUTOMATICO, PC], 300)
        self.menu_fonte.pack(side="left")
        criar_botao(self.topo, "Atualizar", self.atualizar_fontes, 80).pack(side="left", padx=8)
        criar_botao(self.topo, "Menu", app.mostrar_menu, 60).pack(side="right", padx=(12, 0))
        self.chave_filtro = criar_chave(self.topo, "Filtrar fundo")
        self.chave_filtro.pack(side="right")
        self.menu_tradutor = criar_menu(self.topo, [LOCAL, GOOGLE], 130)
        self.menu_tradutor.pack(side="right", padx=12)

        self.idiomas = ctk.CTkFrame(self, fg_color=PAINEL, corner_radius=14)
        self.idiomas.pack(fill="x", padx=14, pady=(10, 0))
        self.idiomas.columnconfigure((0, 2), weight=1, uniform="lado")
        nomes = [DETECTAR, *(n for n, codigo in IDIOMAS.items() if codigo)]
        self.menu_idioma = criar_menu(self.idiomas, nomes, 170, cor=PAINEL, negrito=True)
        self.menu_idioma.grid(row=0, column=0, pady=6)
        ctk.CTkLabel(
            self.idiomas, text="→", text_color=REALCE, font=("Segoe UI Semibold", 20)
        ).grid(row=0, column=1)
        ctk.CTkLabel(
            self.idiomas, text="Português", text_color=TEXTO, font=("Segoe UI Semibold", 14)
        ).grid(row=0, column=2)

        # O rodapé vem antes dos painéis para continuar visível em janelas pequenas.
        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        self.botao = ctk.CTkButton(
            rodape,
            text="▶  Iniciar",
            width=130,
            height=40,
            corner_radius=20,
            font=("Segoe UI Semibold", 15),
            fg_color=REALCE,
            hover_color=REALCE_FORTE,
            command=self.alternar,
        )
        self.botao.pack(side="left")
        self.status = ctk.CTkLabel(
            rodape, text="Pronto para traduzir.", text_color=APAGADO, anchor="w",
            font=("Segoe UI", 12),
        )  # fmt: skip
        self.chave_topo = criar_chave(rodape, "Sempre visível", self._fixar)
        self.chave_topo.pack(side="right")
        self.botao_legenda = criar_botao(rodape, "Só legenda", self.alternar_legenda, 110)
        self.botao_legenda.pack(side="right", padx=10)
        salva = app.preferencias.valores.get("legenda_opacidade")
        salva = min(1.0, max(0.4, salva)) if isinstance(salva, (int, float)) else 1.0
        self.opacidade = ctk.CTkSlider(
            rodape,
            from_=0.4,
            to=1.0,
            width=80,
            height=14,
            progress_color=REALCE,
            button_color=REALCE,
            button_hover_color=REALCE_FORTE,
            command=lambda valor: self.attributes("-alpha", valor),
        )
        self.opacidade.set(salva)
        self.attributes("-alpha", salva)
        self.opacidade.pack(side="right")
        ctk.CTkLabel(rodape, text="Opacidade", text_color=APAGADO, font=("Segoe UI", 12)).pack(
            side="right", padx=6
        )
        criar_botao(rodape, "A+", lambda: self._mudar_letra(1), 34).pack(side="right")
        criar_botao(rodape, "A−", lambda: self._mudar_letra(-1), 34).pack(side="right", padx=4)
        self.status.pack(side="left", fill="x", expand=True, padx=12)

        self.paineis = ctk.CTkFrame(self, fg_color="transparent")
        self.paineis.pack(fill="both", expand=True, padx=14, pady=10)
        self.paineis.rowconfigure(0, weight=1)
        self.original = Painel(self.paineis, "Original", 12, "#cfd4dc")
        self.traducao = Painel(self.paineis, "Tradução", self.tamanho_letra, TEXTO)
        self._posicionar_paineis()

    def _posicionar_paineis(self):
        grupo = "" if self.so_legenda else "painel"
        self.paineis.columnconfigure(0, weight=0 if self.so_legenda else 1, uniform=grupo)
        self.paineis.columnconfigure(1, weight=1, uniform=grupo)
        if self.so_legenda:
            self.original.grid_forget()
        else:
            self.original.grid(row=0, column=0, sticky="nsew", padx=(0, 10))
        self.traducao.grid(row=0, column=1, sticky="nsew")

    def _fixar(self):
        self.attributes("-topmost", bool(self.chave_topo.get()))

    def _mudar_letra(self, passo):
        self.tamanho_letra = min(40, max(10, self.tamanho_letra + passo))
        self.traducao.fonte(self.tamanho_letra)

    def alternar_legenda(self):
        """Encolhe esta mesma janela para só a legenda, sobre o vídeo, e volta."""
        self.so_legenda = not self.so_legenda
        escala = self._get_window_scaling()
        if self.so_legenda:
            self.tamanho_completo = (
                round(self.winfo_width() / escala), round(self.winfo_height() / escala)
            )  # fmt: skip
            self.fixada_antes = bool(self.chave_topo.get())
            self.topo.pack_forget()
            self.idiomas.pack_forget()
            self.minsize(*self.MINIMO_LEGENDA)
            self.geometry("700x240")
            self.chave_topo.select()
        else:
            self.topo.pack(fill="x", padx=14, pady=(12, 0), before=self.paineis)
            self.idiomas.pack(fill="x", padx=14, pady=(10, 0), before=self.paineis)
            self.minsize(*self.MINIMO)
            self.geometry("{}x{}".format(*self.tamanho_completo))
            if not self.fixada_antes:
                self.chave_topo.deselect()
        self._fixar()
        self._posicionar_paineis()
        self.botao_legenda.configure(text="Tela completa" if self.so_legenda else "Só legenda")

    # --- Fontes e preferências ---

    def atualizar_fontes(self):
        """Procura programas e microfones sem travar a janela."""

        def procurar():
            captura.comtypes.CoInitializeEx(captura.comtypes.COINIT_MULTITHREADED)
            try:
                dado = (captura.listar_programas(), captura.listar_microfones())
            except Exception:
                logging.exception("Falha ao listar as fontes de áudio")
                dado = ({}, {})
            self.eventos.put((None, "fontes", dado))

        threading.Thread(target=procurar, daemon=True).start()

    def _receber_fontes(self, programas, microfones):
        self.microfones = {MICROFONE + nome: indice for nome, indice in microfones.items()}
        # Primeiro quem está tocando, depois em ordem alfabética.
        nomes = sorted(
            programas, key=lambda n: (programas[n][1] < captura.VOLUME_AUDIVEL, n.lower())
        )
        valores = [AUTOMATICO, PC, *nomes, *self.microfones]
        atual = self.menu_fonte.get()
        if atual not in valores:
            if atual.startswith(MICROFONE):
                self.menu_fonte.set(AUTOMATICO)
            else:
                valores.append(atual)  # programa salvo que ainda não está aberto
        self.menu_fonte.configure(values=valores)

    def _origem(self):
        fonte = self.menu_fonte.get()
        if fonte == AUTOMATICO:
            return ("auto",)
        if fonte == PC:
            return ("pc",)
        if fonte.startswith(MICROFONE):
            return ("microfone", self.microfones.get(fonte))
        return ("programa", fonte)

    def _restaurar_preferencias(self):
        salvas = self.app.preferencias
        if isinstance(salvas.valores.get("ouvir"), str):
            self.menu_fonte.set(salvas.valores["ouvir"])
        for chave, menu in (("idioma", self.menu_idioma), ("tradutor", self.menu_tradutor)):
            menu.set(salvas.ler(chave, menu.cget("values"), menu.get()))
        if salvas.ler("filtrar", (True, False), False):
            self.chave_filtro.select()
        if salvas.ler("live_visivel", (True, False), False):
            self.chave_topo.select()
            self._fixar()

    def _salvar_preferencias(self):
        self.app.preferencias.salvar(
            ouvir=self.menu_fonte.get(),
            idioma=self.menu_idioma.get(),
            tradutor=self.menu_tradutor.get(),
            filtrar=bool(self.chave_filtro.get()),
            live_visivel=self.fixada_antes if self.so_legenda else bool(self.chave_topo.get()),
            legenda_fonte=self.tamanho_letra,
            legenda_opacidade=round(self.opacidade.get(), 2),
        )

    # --- Execução ---

    def alternar(self):
        if self.sessao:
            self.encerrar("Parado.")
            return
        origem = self._origem()
        if origem == ("microfone", None):
            self.status.configure(text="Procurando microfones; tente de novo em instantes.")
            self.atualizar_fontes()
            return
        self._salvar_preferencias()
        self.ultima_confirmada = -1
        self.sessao = Sessao(
            self.modelos,
            origem,
            IDIOMAS.get(self.menu_idioma.get()),
            self.menu_tradutor.get() == GOOGLE,
            bool(self.chave_filtro.get()),
            self.eventos,
        )
        self._travar_opcoes("disabled")
        self.botao.configure(text="■  Parar", fg_color=PARAR, hover_color="#c9443d")
        self.status.configure(text="Preparando...")
        self._mostrar_provisorias()
        self.sessao.iniciar()

    def encerrar(self, mensagem):
        if self.sessao:
            self.sessao.parar.set()
            self.sessao = None
        self.provisorias.clear()
        self._mostrar_provisorias()
        self._travar_opcoes("normal")
        self.botao.configure(text="▶  Iniciar", fg_color=REALCE, hover_color=REALCE_FORTE)
        self.status.configure(text=mensagem)
        self.original.titulo.configure(text="Original")

    def _travar_opcoes(self, estado):
        for item in (self.menu_fonte, self.menu_idioma, self.menu_tradutor, self.chave_filtro):
            item.configure(state=estado)

    def _ler_eventos(self):
        if not self.winfo_exists():
            return
        while True:
            try:
                sessao, tipo, dado = self.eventos.get_nowait()
            except queue.Empty:
                break
            if tipo == "fontes":
                self._receber_fontes(*dado)
            elif sessao is self.sessao and sessao is not None:
                self._tratar(tipo, dado)
        self.after(50, self._ler_eventos)

    def _tratar(self, tipo, dado):
        if tipo == "status":
            self.status.configure(text=dado)
        elif tipo == "fonte":
            self.fonte_atual = dado
            self.status.configure(text=f"Ouvindo: {dado}")
        elif tipo == "ignorada":
            nome = NOMES_IDIOMAS.get(dado, dado)
            self.status.configure(text=f"Fala em outro idioma ignorada ({nome})")
        elif tipo == "erro":
            self.encerrar(f"Erro: {dado}")
        elif tipo == "parcial":
            numero, legenda = dado
            if numero > self.ultima_confirmada:
                self.provisorias[numero] = legenda
                self._mostrar_provisorias()
        elif tipo == "legenda":
            numero, legenda, _atraso = dado
            self.ultima_confirmada = numero
            self.provisorias = {n: p for n, p in self.provisorias.items() if n > numero}
            if legenda:
                self.adicionar_legenda(*legenda)
            self._mostrar_provisorias()

    def adicionar_legenda(self, original, traducao, idioma):
        self.original.confirmar(original)
        self.traducao.confirmar(traducao or original)
        if self.sessao:
            self.status.configure(text=f"Ouvindo: {self.fonte_atual}")
        nome = NOMES_IDIOMAS.get(idioma, idioma)
        self.original.titulo.configure(text=f"Original: {nome}")

    def _mostrar_provisorias(self):
        legendas = [self.provisorias[n] for n in sorted(self.provisorias)]
        estilo = "provisoria"
        if legendas:
            originais = [original for original, _, _ in legendas]
            traducoes = [t or original for original, t, _ in legendas]
        elif self.sessao:
            originais = traducoes = ["..."]
        elif self.traducao.frases == 0:
            estilo = "dica"
            originais, traducoes = ["O que for falado aparece aqui."], ["A tradução aparece aqui."]
        else:
            originais = traducoes = []
        self.original.provisorias(originais, estilo)
        self.traducao.provisorias(traducoes, estilo)

    def fechar(self):
        if self.sessao:
            self.sessao.parar.set()
            self.sessao = None
        self._salvar_preferencias()
        super().fechar()


class JanelaTexto(JanelaFilha):
    """Translate: traduz o texto digitado ou colado, em qualquer direção."""

    def __init__(self, app):
        super().__init__(app, "Translate", "820x440", (520, 300))
        self.eventos = queue.Queue()
        self.pedido = 0
        self.agendado = None
        self.ultimo_texto = ""
        self.detectado = None

        barra = ctk.CTkFrame(self, fg_color=PAINEL, corner_radius=14)
        barra.pack(fill="x", padx=14, pady=(12, 0))
        barra.columnconfigure((0, 2), weight=1, uniform="lado")
        nomes, salvas = list(IDIOMAS_TEXTO), app.preferencias
        self.menu_de = criar_menu(barra, [DETECTAR, *nomes], 170, PAINEL, True, self._mudou)
        self.menu_de.set(salvas.ler("texto_de", [DETECTAR, *nomes], DETECTAR))
        self.menu_de.grid(row=0, column=0, pady=6)
        ctk.CTkButton(
            barra,
            text="⇄",
            width=44,
            fg_color=PAINEL,
            hover_color=CAMPO_ATIVO,
            text_color=REALCE,
            font=("Segoe UI Semibold", 20),
            command=self.inverter,
        ).grid(row=0, column=1)
        self.menu_para = criar_menu(barra, nomes, 170, PAINEL, True, self._mudou)
        self.menu_para.set(salvas.ler("texto_para", nomes, "Português"))
        self.menu_para.grid(row=0, column=2, pady=6)

        rodape = ctk.CTkFrame(self, fg_color="transparent")
        rodape.pack(side="bottom", fill="x", padx=14, pady=(0, 12))
        criar_botao(rodape, "Limpar", self.limpar).pack(side="left")
        self.status = ctk.CTkLabel(
            rodape, text="", text_color=APAGADO, anchor="w", font=("Segoe UI", 12)
        )
        self.status.pack(side="left", fill="x", expand=True, padx=12)
        criar_botao(rodape, "Copiar tradução", self.copiar, 120).pack(side="right")
        criar_botao(rodape, "Menu", app.mostrar_menu, 60).pack(side="right", padx=10)
        self.menu_tradutor = criar_menu(rodape, [LOCAL, GOOGLE], 130, comando=self._mudou)
        self.menu_tradutor.set(salvas.ler("texto_tradutor", [LOCAL, GOOGLE], LOCAL))
        self.menu_tradutor.pack(side="right")

        area = ctk.CTkFrame(self, fg_color="transparent")
        area.pack(fill="both", expand=True, padx=14, pady=10)
        area.rowconfigure(0, weight=1)
        area.columnconfigure((0, 1), weight=1, uniform="painel")
        estilo = dict(
            fg_color=PAINEL,
            corner_radius=14,
            text_color=TEXTO,
            font=("Segoe UI", 16),
            wrap="word",
            scrollbar_button_color=CAMPO,
        )
        self.entrada = ctk.CTkTextbox(area, undo=True, **estilo)
        self.entrada.grid(row=0, column=0, sticky="nsew", padx=(0, 5))
        self.saida = ctk.CTkTextbox(area, state="disabled", **estilo)
        self.saida.grid(row=0, column=1, sticky="nsew", padx=(5, 0))
        self.entrada.bind("<<Modified>>", self._digitou)
        self.after(200, self.entrada.focus_set)
        self.after(100, self._ler_eventos)

    def _digitou(self, _evento):
        if not self.entrada.edit_modified():
            return
        self.entrada.edit_modified(False)
        if self.entrada.get("1.0", "end-1c") != self.ultimo_texto:
            self._agendar(ESPERA_DIGITACAO)

    def _mudou(self, _escolha=None):
        self._agendar(1)

    def _agendar(self, espera):
        if self.agendado:
            self.after_cancel(self.agendado)
        self.agendado = self.after(espera, self.traduzir)

    def traduzir(self):
        self.agendado = None
        self.pedido += 1
        pedido = self.pedido
        self.ultimo_texto = texto = self.entrada.get("1.0", "end-1c")
        if not texto.strip():
            self._mostrar("")
            self.status.configure(text="")
            return
        self.status.configure(text="Traduzindo...")
        de = IDIOMAS_TEXTO.get(self.menu_de.get())
        para = IDIOMAS_TEXTO[self.menu_para.get()]
        usar_google = self.menu_tradutor.get() == GOOGLE

        def executar():
            try:
                resultado = self.app.tradutor_texto.traduzir(
                    texto, de, para, usar_google, cancelado=lambda: pedido != self.pedido
                )
            except Exception as erro:
                logging.exception("Falha ao traduzir o texto")
                resultado = erro
            self.eventos.put((pedido, resultado))

        threading.Thread(target=executar, daemon=True).start()

    def _ler_eventos(self):
        if not self.winfo_exists():
            return
        while True:
            try:
                pedido, resultado = self.eventos.get_nowait()
            except queue.Empty:
                break
            if pedido != self.pedido or resultado is None:
                continue  # o texto já mudou
            if isinstance(resultado, Exception):
                self.status.configure(text=f"Erro: {resultado}")
                continue
            traducao, self.detectado, aviso = resultado
            self._mostrar(traducao)
            nome = NOMES_IDIOMAS.get(self.detectado, self.detectado)
            detectado = f"Detectado: {nome}" if self.menu_de.get() == DETECTAR else ""
            self.status.configure(text=" · ".join(p for p in (detectado, aviso) if p))
        self.after(50, self._ler_eventos)

    def _mostrar(self, texto):
        self.saida.configure(state="normal")
        self.saida.delete("1.0", "end")
        self.saida.insert("1.0", texto)
        self.saida.configure(state="disabled")

    def inverter(self):
        nomes = {codigo: nome for nome, codigo in IDIOMAS_TEXTO.items()}
        de = self.menu_de.get()
        if de == DETECTAR:
            de = nomes.get(self.detectado, "Inglês")
        traducao = self.saida.get("1.0", "end-1c")
        self.menu_de.set(self.menu_para.get())
        self.menu_para.set(de)
        if traducao.strip():
            self.entrada.delete("1.0", "end")
            self.entrada.insert("1.0", traducao)
        self._agendar(1)

    def limpar(self):
        self.entrada.delete("1.0", "end")
        self._agendar(1)
        self.entrada.focus_set()

    def copiar(self):
        texto = self.saida.get("1.0", "end-1c")
        if texto.strip():
            self.clipboard_clear()
            self.clipboard_append(texto)
            self.status.configure(text="Tradução copiada.")

    def fechar(self):
        self.pedido += 1  # descarta a tradução em andamento
        self.app.preferencias.salvar(
            texto_de=self.menu_de.get(),
            texto_para=self.menu_para.get(),
            texto_tradutor=self.menu_tradutor.get(),
        )
        super().fechar()


class Menu(ctk.CTk):
    """Tela inicial: abre cada modo em sua própria janela."""

    def __init__(self):
        ctk.set_appearance_mode("dark")
        super().__init__(fg_color=FUNDO)
        self.title("Tradutor ao vivo")
        self.geometry("560x300")
        self.resizable(False, False)
        self.preferencias = Preferencias()
        self.modelos = Modelos()
        self.tradutor_texto = TradutorTexto(self.modelos)
        self.janelas = set()
        self.live = self.texto = None
        self.aviso = "Preparando os modelos..."

        ctk.CTkLabel(
            self, text="O que você quer traduzir?", text_color=TEXTO, font=("Segoe UI Semibold", 20)
        ).pack(pady=(22, 14))
        cartoes = ctk.CTkFrame(self, fg_color="transparent")
        cartoes.pack(fill="both", expand=True, padx=20)
        cartoes.columnconfigure((0, 1), weight=1, uniform="cartao")
        cartoes.rowconfigure(0, weight=1)
        self._cartao(cartoes, 0, "Live Translate", "Áudio ao vivo: lives, vídeos,\njogos e microfone", self.abrir_live)
        self._cartao(cartoes, 1, "Translate", "Texto digitado\nou colado", self.abrir_texto)
        self.status = ctk.CTkLabel(
            self, text=self.aviso, text_color=APAGADO, font=("Segoe UI", 12)
        )
        self.status.pack(pady=(8, 12))
        self.protocol("WM_DELETE_WINDOW", self.fechar)
        self.after(200, self._atualizar_aviso)
        # Carrega em segundo plano para as telas responderem na hora.
        threading.Thread(target=self._precarregar, daemon=True).start()

    def _cartao(self, dono, coluna, titulo, descricao, comando):
        cartao = ctk.CTkFrame(dono, fg_color=PAINEL, corner_radius=16)
        cartao.grid(row=0, column=coluna, sticky="nsew", padx=6)
        ctk.CTkLabel(cartao, text=titulo, text_color=TEXTO, font=("Segoe UI Semibold", 18)).pack(
            pady=(18, 2)
        )
        ctk.CTkLabel(cartao, text=descricao, text_color=APAGADO, font=("Segoe UI", 13)).pack()
        ctk.CTkButton(
            cartao,
            text="Abrir",
            width=120,
            height=34,
            corner_radius=17,
            fg_color=REALCE,
            hover_color=REALCE_FORTE,
            font=("Segoe UI Semibold", 14),
            command=comando,
        ).pack(side="bottom", pady=(8, 16))

    def _precarregar(self):
        def avisar(mensagem):
            self.aviso = mensagem

        try:
            idioma = self.preferencias.ler("idioma", IDIOMAS, None)
            self.modelos.carregar(avisar, IDIOMAS.get(idioma))
            self.aviso = "Pronto."
        except Exception as erro:
            logging.exception("Falha ao preparar os modelos")
            self.aviso = f"Erro ao preparar os modelos: {erro}"

    def _atualizar_aviso(self):
        self.status.configure(text=self.aviso)
        self.after(300, self._atualizar_aviso)

    def abrir_live(self):
        self.live = self._abrir(self.live, JanelaLive)

    def abrir_texto(self):
        self.texto = self._abrir(self.texto, JanelaTexto)

    def _abrir(self, janela, classe):
        if janela is None or not janela.winfo_exists():
            janela = classe(self)
            self.janelas.add(janela)
        else:
            janela.trazer()
        return janela

    def mostrar_menu(self):
        self.deiconify()
        self.lift()
        self.focus_force()

    def janela_fechada(self, janela):
        self.janelas.discard(janela)
        # Com o menu fechado, o programa termina junto com a última janela.
        if not self.janelas and self.state() == "withdrawn":
            self.encerrar()

    def fechar(self):
        if self.janelas:
            self.withdraw()
        else:
            self.encerrar()

    def encerrar(self):
        self.modelos.fechar()
        self.destroy()
