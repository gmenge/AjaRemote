import datetime
import gc
import os
import queue
import threading
import tkinter as tk
from tkinter import messagebox, scrolledtext

import requests
from PIL import Image, ImageTk

from backend import DEFAULT_IP, ConfigManager, caminho_config
from kumo import ErroAutenticacao, KumoClient, diagnosticar_conexao, validar_endereco
from utils import aplicar_icone, resource_path

MAX_LINHAS_LOG = 500
TENTATIVAS_COMUTACAO = 2

COR_FUNDO = "#1E1E1E"
COR_CAMPO = "#2B2B2B"
COR_DESTAQUE = "#00E5FF"
COR_OK = "#00FF66"
COR_ALERTA = "#FFCC00"
COR_ERRO = "#FF4444"
COR_TEXTO_SEC = "#AAAAAA"

DICA_CONFIG = "verifique em ⚙️ CONFIGURAR MATRIZ"


def mensagem_diagnostico(codigo, ip, detalhe=""):
    """Texto para o resultado de kumo.diagnosticar_conexao (nunca contém a senha)."""
    if codigo == "ok":
        return f"Conectado com sucesso à matriz ({ip})."
    if codigo == ErroAutenticacao.SENHA_NECESSARIA:
        return f"Falha de AUTENTICAÇÃO na matriz ({ip}): a matriz exige senha e nenhuma está configurada."
    if codigo == ErroAutenticacao.SENHA_RECUSADA:
        return f"Falha de AUTENTICAÇÃO na matriz ({ip}): a senha configurada foi recusada."
    if codigo == "timeout":
        return f"Falha de CONEXÃO com a matriz ({ip}): tempo limite esgotado. Verifique o cabo de rede e o endereço."
    if codigo == "sem_conexao":
        return f"Falha de CONEXÃO com a matriz ({ip}): rede inacessível ou endereço incorreto."
    if codigo == "vazio":
        return f"A matriz ({ip}) respondeu, mas nenhum destino pôde ser lido. O endereço é de uma AJA KUMO?"
    return f"Resposta inesperada da matriz ({ip}): HTTP {detalhe}."


def solicitar_matriz_inicial():
    """Primeira execução: (ip, senha) testados e salvos, ou (None, "") se cancelado."""
    win = InitialIPWindow()
    win.mainloop()
    resultado = win.resultado
    # Libera os objetos Tk desta janela agora, na thread principal. Se ficassem
    # para o coletor de lixo, ele poderia rodar na thread de rede do painel,
    # e uma imagem Tk liberada fora da thread principal trava ou vaza.
    del win
    gc.collect()
    if resultado:
        ip, senha, _codigo = resultado
        return ip, senha
    return None, ""


def _trabalhador_matriz(fila_matriz, fila_ui):
    """
    Thread única que executa os pedidos à matriz, em ordem. Não guarda
    referência à janela (objetos Tk só podem ser liberados na thread principal):
    cada tarefa recebe a fila da interface e responde com (método, argumentos).
    """
    while True:
        tarefa = fila_matriz.get()
        if tarefa is None:
            return
        try:
            tarefa(fila_ui)
        except Exception as e:
            fila_ui.put(("_erro_inesperado", (str(e),)))


def _centralizar(janela):
    janela.update_idletasks()
    x = (janela.winfo_screenwidth() // 2) - (janela.winfo_width() // 2)
    y = (janela.winfo_screenheight() // 2) - (janela.winfo_height() // 2)
    janela.geometry(f"+{x}+{y}")


class _FormularioMatriz:
    """Campos de endereço e senha da matriz, testados antes de salvar (Tk ou Toplevel)."""

    def _montar_formulario(self, mensagem, ip_inicial, senha_inicial, texto_salvar, com_cancelar):
        self.resultado = None  # (ip, senha, codigo_diagnostico) após salvar
        self._testando = False

        def campo(**extra):
            return tk.Entry(
                self,
                font=("Arial", 12),
                bg=COR_CAMPO,
                fg="#FFFFFF",
                insertbackground="white",
                relief="flat",
                justify="center",
                bd=5,
                width=28,
                **extra,
            )

        tk.Label(
            self, text=mensagem, font=("Arial", 11, "bold"), bg=COR_FUNDO,
            fg=COR_DESTAQUE, wraplength=400,
        ).pack(pady=(20, 6))
        self.ent_ip = campo()
        self.ent_ip.pack(pady=(0, 10), ipadx=10, ipady=3)
        self.ent_ip.insert(0, ip_inicial)

        tk.Label(
            self, text="Senha da matriz (deixe em branco se não houver):",
            font=("Arial", 10), bg=COR_FUNDO, fg=COR_TEXTO_SEC,
        ).pack(pady=(4, 6))
        self.ent_senha = campo(show="•")
        self.ent_senha.pack(ipadx=10, ipady=3)
        self.ent_senha.insert(0, senha_inicial or "")

        self.lbl_status = tk.Label(
            self, text="", font=("Arial", 9, "italic"), bg=COR_FUNDO,
            fg=COR_TEXTO_SEC, wraplength=420,
        )
        self.lbl_status.pack(pady=(10, 0))

        botoes = tk.Frame(self, bg=COR_FUNDO)
        botoes.pack(pady=15)
        tk.Button(
            botoes, text=texto_salvar, font=("Arial", 10, "bold"), bg=COR_DESTAQUE, fg="#000000",
            activebackground="#00B2CC", activeforeground="#000000", bd=0, padx=20, pady=6,
            cursor="hand2", command=self._salvar_formulario,
        ).pack(side="left", padx=10)
        if com_cancelar:
            tk.Button(
                botoes, text="CANCELAR", font=("Arial", 10, "bold"), bg="#444444", fg="#FFFFFF",
                activebackground="#555555", activeforeground="#FFFFFF", bd=0, padx=15, pady=6,
                cursor="hand2", command=self.destroy,
            ).pack(side="left", padx=10)
            self.bind("<Escape>", lambda e: self.destroy())

        self.bind("<Return>", lambda e: self._salvar_formulario())
        self.ent_ip.focus_set()
        self.ent_ip.select_range(0, tk.END)

    def _salvar_formulario(self):
        if self._testando:
            return
        ip = validar_endereco(self.ent_ip.get())
        if not ip:
            messagebox.showerror(
                "Endereço inválido",
                "Use um IP ou nome de host, com porta opcional (ex.: 192.168.0.2 ou 192.168.0.2:8080).",
                parent=self,
            )
            self.ent_ip.focus_set()
            self.ent_ip.select_range(0, tk.END)
            return
        senha = self.ent_senha.get()

        # Testa antes de salvar: diferencia senha errada de matriz inacessível
        self._testando = True
        self.lbl_status.config(text="Testando conexão...", fg=COR_ALERTA)
        self.config(cursor="watch")
        self.update()
        try:
            codigo, detalhe = diagnosticar_conexao(ip, senha)
        finally:
            self.config(cursor="")
            self._testando = False
        texto = mensagem_diagnostico(codigo, ip, detalhe)
        self.lbl_status.config(text=texto, fg=COR_OK if codigo == "ok" else COR_ERRO)

        if codigo != "ok" and not messagebox.askyesno(
            "Verificação da Matriz", f"{texto}\n\nSalvar mesmo assim?", icon="warning", parent=self
        ):
            return

        if not ConfigManager.salvar_matriz(ip, senha):
            messagebox.showerror("Erro", f"Não foi possível salvar {caminho_config()}.", parent=self)
            return
        self.resultado = (ip, senha, codigo)
        self.destroy()


class ConfigMatrizDialog(_FormularioMatriz, tk.Toplevel):
    """Pop-up para alterar endereço e senha da matriz."""

    def __init__(self, parent, ip_atual, senha_atual):
        tk.Toplevel.__init__(self, parent)
        self.title("Configurar Matriz")
        self.resizable(False, False)
        self.configure(bg=COR_FUNDO)
        aplicar_icone(self)
        self.transient(parent)

        self._montar_formulario(
            "Endereço da Matriz AJA KUMO:", ip_atual, senha_atual, "SALVAR", com_cancelar=True
        )
        _centralizar(self)
        self.grab_set()
        self.wait_window()


class InitialIPWindow(_FormularioMatriz, tk.Tk):
    """Janela de configuração inicial (endereço e senha)."""

    def __init__(self):
        tk.Tk.__init__(self)
        self.title("Configuração Inicial - Aja Remote")
        self.resizable(False, False)
        self.configure(bg=COR_FUNDO)
        aplicar_icone(self)

        self._montar_formulario(
            "Digite o IP da Matriz AJA KUMO:", DEFAULT_IP, "", "SALVAR E CONTINUAR", com_cancelar=False
        )
        _centralizar(self)


class GerenciadorEncoders(tk.Tk):

    def __init__(self, ip_matriz: str, senha_matriz: str = "", senha_ilegivel: bool = False):
        super().__init__()
        self.title("Aja Remote - Painel 64x64")
        self.configure(bg=COR_FUNDO)
        self.minsize(1100, 750)

        self.state("zoomed")
        aplicar_icone(self)

        self.ip_matriz = ip_matriz
        self.senha_matriz = senha_matriz or ""
        self.destino_selecionado = None
        self.matriz_estado = {}

        self.tally_destinos = {}
        self.tally_origens = {}

        # Tkinter só pode ser usado na thread principal: as threads de rede
        # entregam mensagens (método, argumentos) nesta fila, processada pelo loop da interface.
        self._fila_ui = queue.Queue()
        # Todos os pedidos à matriz passam por uma única thread, em ordem
        # (o cliente HTTP e a sessão de login não são thread-safe).
        self._fila_matriz = queue.Queue()
        self._geracao = 0  # muda a cada troca de endereço/senha: descarta respostas antigas
        self._cliente = None
        self._novo_cliente()
        threading.Thread(
            target=_trabalhador_matriz, args=(self._fila_matriz, self._fila_ui), daemon=True
        ).start()

        self.img_logo = None
        self.carregar_imagens()
        self.criar_interface()
        self.criar_rodape()
        self.after(50, self._processar_fila_ui)

        if senha_ilegivel:
            self.adicionar_log(
                "A senha salva não pôde ser lida (config.json de outro computador ou usuário?). "
                "Informe a senha novamente em CONFIGURAR MATRIZ.",
                "ERRO",
            )
        self.carregar_estado_inicial()

    # ------------------------------------------------------------------ threads

    def _processar_fila_ui(self):
        """Executa, na thread da interface, as mensagens (método, argumentos) das threads de rede."""
        while True:
            try:
                nome, args = self._fila_ui.get_nowait()
            except queue.Empty:
                break
            try:
                getattr(self, nome)(*args)
            except Exception as e:  # não deixa um erro parar o processamento da fila
                print(f"Erro na interface: {e}")
        self.after(50, self._processar_fila_ui)

    def _erro_inesperado(self, mensagem):
        self.adicionar_log(f"Erro inesperado: {mensagem}", "ERRO")

    def destroy(self):
        self._fila_matriz.put(None)  # encerra a thread de trabalho
        super().destroy()

    def _novo_cliente(self):
        self._geracao += 1
        self._cliente = KumoClient(self.ip_matriz, senha=self.senha_matriz)
        self.matriz_estado = {}

    # ------------------------------------------------------------------ interface

    def carregar_imagens(self):
        caminho_logo = resource_path("logo.png")
        if os.path.exists(caminho_logo):
            try:
                img_pil = Image.open(caminho_logo)
                img_pil.thumbnail((250, 50))
                self.img_logo = ImageTk.PhotoImage(img_pil)
            except Exception:
                self.img_logo = None

    def adicionar_log(self, mensagem: str, tipo: str = "INFO"):
        """Adiciona uma linha ao painel de eventos. Só na thread da interface."""
        hora = datetime.datetime.now().strftime("%H:%M:%S")
        tag = tipo.upper()

        self.txt_log.config(state="normal")
        self.txt_log.insert(tk.END, f"[{hora}] ", "TIME")
        self.txt_log.insert(tk.END, f"[{tag}] ", tag)
        self.txt_log.insert(tk.END, f"{mensagem}\n", "TEXTO")
        linhas = int(self.txt_log.index("end-1c").split(".")[0]) - 1
        if linhas > MAX_LINHAS_LOG:
            self.txt_log.delete("1.0", f"{linhas - MAX_LINHAS_LOG + 1}.0")
        self.txt_log.see(tk.END)
        self.txt_log.config(state="disabled")

    def _status(self, texto, cor):
        self.lbl_status_selecao.config(text=texto, fg=cor)

    def criar_interface(self):
        # Cabeçalho da Aplicação (Altura fixa para permitir sobreposição perfeita)
        topo_frame = tk.Frame(self, bg=COR_FUNDO, height=60)
        topo_frame.pack(fill="x", padx=15, pady=(10, 5))
        topo_frame.pack_propagate(False)  # Mantém a altura fixa

        # 1. Logo perfeitamente centralizada via posicionamento relativo (relx=0.5)
        center_header = tk.Frame(topo_frame, bg=COR_FUNDO)
        center_header.place(relx=0.5, rely=0.5, anchor="center")

        if self.img_logo:
            lbl_logo = tk.Label(center_header, image=self.img_logo, bg=COR_FUNDO)
            lbl_logo.pack()
        else:
            lbl_logo_txt = tk.Label(
                center_header,
                text="AJA REMOTE",
                font=("Arial", 16, "bold"),
                bg=COR_FUNDO,
                fg=COR_DESTAQUE,
            )
            lbl_logo_txt.pack()

        # 2. Informações de IP e botões ancorados estritamente à direita
        right_header = tk.Frame(topo_frame, bg=COR_FUNDO)
        right_header.pack(side="right", fill="y")

        self.lbl_ip_info = tk.Label(
            right_header,
            text=self._texto_ip(),
            font=("Arial", 10, "bold"),
            bg=COR_CAMPO,
            fg=COR_DESTAQUE,
            padx=10,
            pady=5,
            bd=1,
            relief="solid",
        )
        self.lbl_ip_info.pack(side="left", padx=(0, 10), pady=12)

        estilo_botao = dict(
            font=("Arial", 9, "bold"),
            bg="#333333",
            fg="#FFFFFF",
            activebackground=COR_DESTAQUE,
            activeforeground="#000000",
            bd=0,
            padx=12,
            pady=5,
            cursor="hand2",
        )
        tk.Button(
            right_header, text="↻ RECONECTAR", command=self.carregar_estado_inicial, **estilo_botao
        ).pack(side="left", padx=(0, 10), pady=12)
        tk.Button(
            right_header, text="⚙️ CONFIGURAR MATRIZ", command=self.configurar_matriz, **estilo_botao
        ).pack(side="left", pady=12)

        # Barra de Status de Seleção
        self.lbl_status_selecao = tk.Label(
            self,
            text="Nenhum Destino Selecionado — Selecione um Destino abaixo para operar",
            font=("Arial", 11, "bold"),
            bg=COR_CAMPO,
            fg=COR_ALERTA,
            bd=1,
            relief="solid",
            padx=15,
            pady=5,
        )
        self.lbl_status_selecao.pack(fill="x", padx=15, pady=(5, 5))

        # Painel Central (Matriz de Botões)
        main_frame = tk.Frame(self, bg=COR_FUNDO)
        main_frame.pack(expand=True, fill="both", padx=15, pady=0)

        cols = 16

        # Destinos (Saídas) - Tema Grafite Médio (#333333) com Texto Claro (#E0E0E0)
        box_destinos = tk.LabelFrame(
            main_frame,
            text=" 1. SELEÇÃO DE DESTINO (SAÍDAS 1-64) ",
            font=("Arial", 10, "bold"),
            fg=COR_DESTAQUE,
            bg=COR_CAMPO,
            bd=1,
            relief="solid",
            padx=6,
            pady=6,
        )
        box_destinos.pack(expand=True, fill="both", pady=(0, 4))

        for c in range(cols):
            box_destinos.grid_columnconfigure(c, weight=1)

        for i in range(1, 65):
            r = (i - 1) // cols
            c = (i - 1) % cols
            box_destinos.grid_rowconfigure(r, weight=1)

            tally_frame = tk.Frame(
                box_destinos,
                highlightbackground="#444444",
                highlightthickness=2,
                bg=COR_CAMPO,
            )
            tally_frame.grid(row=r, column=c, padx=2, pady=2, sticky="nsew")
            self.tally_destinos[i] = tally_frame

            btn = tk.Button(
                tally_frame,
                text=f"Destino {i}",
                font=("Arial", 8, "bold"),
                bg="#333333",
                fg="#E0E0E0",
                activebackground=COR_DESTAQUE,
                activeforeground="#000000",
                bd=0,
                cursor="hand2",
                command=lambda d=i: self.selecionar_destino(d),
            )
            btn.pack(fill="both", expand=True)

        # Origens (Entradas) - Tema Grafite Escuro (#262626) com Texto Suave (#CCCCCC)
        box_origens = tk.LabelFrame(
            main_frame,
            text=" 2. SELEÇÃO DE ORIGEM (ENTRADAS 1-64) ",
            font=("Arial", 10, "bold"),
            fg=COR_DESTAQUE,
            bg=COR_CAMPO,
            bd=1,
            relief="solid",
            padx=6,
            pady=6,
        )
        box_origens.pack(expand=True, fill="both", pady=(4, 4))

        for c in range(cols):
            box_origens.grid_columnconfigure(c, weight=1)

        for i in range(1, 65):
            r = (i - 1) // cols
            c = (i - 1) % cols
            box_origens.grid_rowconfigure(r, weight=1)

            tally_frame = tk.Frame(
                box_origens,
                highlightbackground="#444444",
                highlightthickness=2,
                bg=COR_CAMPO,
            )
            tally_frame.grid(row=r, column=c, padx=2, pady=2, sticky="nsew")
            self.tally_origens[i] = tally_frame

            btn = tk.Button(
                tally_frame,
                text=f"Origem {i}",
                font=("Arial", 8, "bold"),
                bg="#262626",
                fg="#CCCCCC",
                activebackground=COR_OK,
                activeforeground="#000000",
                bd=0,
                cursor="hand2",
                command=lambda o=i: self.comutar_origem(o),
            )
            btn.pack(fill="both", expand=True)

        # Painel Inferior de Log Integrado
        box_log = tk.LabelFrame(
            main_frame,
            text=" HISTÓRICO DE AÇÕES ",
            font=("Arial", 9, "bold"),
            fg="#888888",
            bg=COR_FUNDO,
            bd=1,
            relief="solid",
        )
        box_log.pack(fill="x", pady=(2, 0))

        self.txt_log = scrolledtext.ScrolledText(
            box_log,
            height=4,
            bg="#121212",
            fg="#FFFFFF",
            font=("Consolas", 9),
            bd=0,
            state="disabled",
        )
        self.txt_log.pack(fill="both", expand=True, padx=4, pady=4)

        self.txt_log.tag_config("TIME", foreground="#666666")
        self.txt_log.tag_config("INFO", foreground=COR_DESTAQUE, font=("Consolas", 9, "bold"))
        self.txt_log.tag_config("OK", foreground=COR_OK, font=("Consolas", 9, "bold"))
        self.txt_log.tag_config("ERRO", foreground=COR_ERRO, font=("Consolas", 9, "bold"))
        self.txt_log.tag_config("TEXTO", foreground="#CCCCCC")

    def criar_rodape(self):
        footer_label = tk.Label(
            self,
            text="Desenvolvido por Gabriel Menge",
            font=("Helvetica", 8),
            bg=COR_FUNDO,
            fg="#555555",
        )
        footer_label.pack(side="bottom", fill="x", pady=(2, 2))

    def _texto_ip(self):
        cadeado = "  🔒" if self.senha_matriz else ""
        return f"IP Matriz: {self.ip_matriz}{cadeado}"

    # ------------------------------------------------------------------ configuração

    def configurar_matriz(self):
        dialog = ConfigMatrizDialog(self, self.ip_matriz, self.senha_matriz)
        if not dialog.resultado:
            return
        novo_ip, nova_senha, _codigo = dialog.resultado

        if novo_ip != self.ip_matriz:
            self.adicionar_log(f"IP alterado de {self.ip_matriz} para {novo_ip}", "INFO")
        if nova_senha != self.senha_matriz:
            self.adicionar_log(
                "Senha da matriz alterada." if nova_senha else "Senha da matriz removida.", "INFO"
            )
        self.ip_matriz, self.senha_matriz = novo_ip, nova_senha
        self.lbl_ip_info.config(text=self._texto_ip())

        # Estado lido da configuração anterior não vale mais
        self._novo_cliente()
        self.atualizar_tally_origens(None)
        self.carregar_estado_inicial()

    # ------------------------------------------------------------------ leitura do estado

    def carregar_estado_inicial(self):
        cliente, geracao, ip = self._cliente, self._geracao, self.ip_matriz
        self._status("Conectando à matriz AJA KUMO...", COR_ALERTA)
        self.adicionar_log(f"Conectando ao IP {ip}...", "INFO")

        def tarefa(fila_ui):
            estado = None
            try:
                estado = cliente.ler_estado()
                codigo = "ok" if estado else "vazio"
            except ErroAutenticacao as err:
                codigo = err.motivo
            except requests.exceptions.ConnectTimeout:
                codigo = "timeout"
            except requests.exceptions.RequestException:
                codigo = "sem_conexao"
            fila_ui.put(("_estado_lido", (geracao, ip, codigo, estado)))

        self._fila_matriz.put(tarefa)

    def _estado_lido(self, geracao, ip, codigo, estado):
        if geracao != self._geracao:
            return  # resposta de uma configuração anterior
        if codigo != "ok":
            texto = mensagem_diagnostico(codigo, ip)
            if codigo in (ErroAutenticacao.SENHA_NECESSARIA, ErroAutenticacao.SENHA_RECUSADA):
                self._status(f"FALHA DE AUTENTICAÇÃO NA MATRIZ — {DICA_CONFIG}", COR_ERRO)
            else:
                self._status(f"Sem conexão com a matriz — {DICA_CONFIG} ou clique em ↻ RECONECTAR", COR_ERRO)
            self.adicionar_log(texto, "ERRO")
            return

        self.matriz_estado = estado
        self.adicionar_log(f"Matriz conectada e pronta para uso ({len(estado)} destinos lidos).", "OK")
        if self.destino_selecionado:
            self.selecionar_destino(self.destino_selecionado, registrar=False)
        else:
            self._status("Conectado com sucesso! Selecione um Destino abaixo.", COR_OK)

    # ------------------------------------------------------------------ operação

    def selecionar_destino(self, num_destino: int, registrar: bool = True):
        self.destino_selecionado = num_destino

        for d, frame in self.tally_destinos.items():
            if d == num_destino:
                frame.config(highlightbackground=COR_DESTAQUE, highlightthickness=3)
            else:
                frame.config(highlightbackground="#444444", highlightthickness=2)

        origem_atual = self.matriz_estado.get(num_destino)

        if origem_atual:
            self._status(
                f"DESTINO {num_destino} SELECIONADO  --->  ORIGEM ATIVA: ORIGEM {origem_atual}", COR_OK
            )
            if registrar:
                self.adicionar_log(f"Destino {num_destino} selecionado (Origem atual: {origem_atual})", "INFO")
        else:
            self._status(f"DESTINO {num_destino} SELECIONADO", COR_DESTAQUE)
            if registrar:
                self.adicionar_log(f"Destino {num_destino} selecionado", "INFO")

        self.atualizar_tally_origens(origem_atual)

    def comutar_origem(self, num_origem: int):
        if not self.destino_selecionado:
            self.adicionar_log("Selecione um Destino antes de escolher uma Origem.", "ERRO")
            self._status("ATENÇÃO: Selecione primeiro um Destino antes de escolher uma Origem!", COR_ERRO)
            return

        dest = self.destino_selecionado
        cliente, geracao = self._cliente, self._geracao
        self.adicionar_log(f"Alterando: Destino {dest} para Origem {num_origem}...", "INFO")

        def tarefa(fila_ui):
            resultado = cliente.comutar(dest, num_origem, tentativas=TENTATIVAS_COMUTACAO)
            fila_ui.put(("_resultado_comutacao", (geracao, resultado)))

        self._fila_matriz.put(tarefa)

    def _resultado_comutacao(self, geracao, r):
        if geracao != self._geracao:
            return  # enviada para a configuração anterior
        destino, origem = r.destino, r.origem

        if r.sucesso:
            self.matriz_estado[destino] = r.origem_confirmada or origem
            self.adicionar_log(f"Sucesso: Destino {destino} trocado para Origem {origem}", "OK")
            # Só mexe no tally se o operador ainda estiver neste destino
            if self.destino_selecionado == destino:
                self._status(f"COMUTAÇÃO OK: DESTINO {destino}  <===  ORIGEM {origem}", COR_OK)
                self.atualizar_tally_origens(origem)
            return

        if r.falha_autenticacao:
            exige = r.motivo_autenticacao == ErroAutenticacao.SENHA_NECESSARIA
            motivo = (
                "a matriz exige senha e nenhuma está configurada"
                if exige else "a matriz recusou a senha configurada"
            )
            self._status(f"FALHA DE AUTENTICAÇÃO AO ALTERAR DESTINO {destino} — {DICA_CONFIG}", COR_ERRO)
            self.adicionar_log(f"Falha de AUTENTICAÇÃO ao alterar o Destino {destino}: {motivo}.", "ERRO")
            messagebox.showerror(
                "Falha de Autenticação",
                f"A matriz em {self.ip_matriz}: {motivo}.\n\nInforme a senha em CONFIGURAR MATRIZ.",
                parent=self,
            )
            return

        if r.falha_conexao:
            motivo = "sem conexão com a matriz"
        elif r.status_http == 403:
            motivo = "a matriz recusou o comando (HTTP 403, destino bloqueado?)"
        elif r.status_http and r.status_http != 200:
            motivo = f"a matriz respondeu HTTP {r.status_http}"
        else:
            motivo = f"a matriz não confirmou a troca (origem lida: {r.origem_confirmada})"
            if r.origem_confirmada is not None:
                self.matriz_estado[destino] = r.origem_confirmada
                if self.destino_selecionado == destino:
                    self.atualizar_tally_origens(r.origem_confirmada)

        self._status(f"FALHA AO ALTERAR DESTINO {destino}: {motivo}", COR_ERRO)
        self.adicionar_log(f"Não foi possível alterar o Destino {destino}: {motivo}", "ERRO")

    def atualizar_tally_origens(self, origem_ativa):
        for o, frame in self.tally_origens.items():
            if o == origem_ativa:
                frame.config(highlightbackground="#FF0000", highlightthickness=4)
            else:
                frame.config(highlightbackground="#444444", highlightthickness=2)
