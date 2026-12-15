"""Painel de verdade (Tkinter) contra o simulador, com e sem senha."""

import gc
import time
import tkinter as tk

import pytest

import frontend
from kumo import ErroAutenticacao
from simulador_kumo import SimuladorKumo


def _esperar(app, condicao, limite=10.0):
    fim = time.monotonic() + limite
    while time.monotonic() < fim:
        app.update()
        if condicao():
            return True
        time.sleep(0.02)
    return False


@pytest.fixture(autouse=True)
def coletar_tk_na_thread_principal():
    """
    Janelas destruídas ficam em ciclos de referência. Se o coletor de lixo
    rodar depois numa thread do simulador, a imagem Tk liberada lá trava
    esperando a thread principal (que espera o simulador): coleta aqui.
    """
    yield
    gc.collect()


@pytest.fixture
def painel(monkeypatch):
    # Nenhum messagebox pode travar o teste
    monkeypatch.setattr(frontend.messagebox, "showerror", lambda *a, **k: None)
    criados = []

    def criar(sim, senha=""):
        try:
            app = frontend.GerenciadorEncoders(ip_matriz=sim.endereco, senha_matriz=senha)
        except tk.TclError as err:  # sem tela disponível
            pytest.skip(f"Tkinter indisponível: {err}")
        app.withdraw()
        criados.append(app)
        return app

    yield criar
    for app in criados:
        app.destroy()


def _texto_log(app):
    return app.txt_log.get("1.0", tk.END)


def test_conecta_com_senha_le_estado_e_comuta(painel):
    with SimuladorKumo(senha="segredo", sem_login="html") as sim:
        sim.estado.roteamento[3] = 10
        app = painel(sim, senha="segredo")
        assert _esperar(app, lambda: len(app.matriz_estado) == 64)

        app.selecionar_destino(3)
        assert app.tally_origens[10].cget("highlightbackground") == "#FF0000"

        app.comutar_origem(20)
        assert _esperar(app, lambda: sim.estado.roteamento[3] == 20 and app.matriz_estado[3] == 20)
        assert _esperar(app, lambda: app.tally_origens[20].cget("highlightbackground") == "#FF0000")
        assert "segredo" not in _texto_log(app)


def test_sem_senha_mostra_falha_de_autenticacao_e_nao_comuta(painel):
    with SimuladorKumo(senha="segredo", sem_login="html") as sim:
        app = painel(sim)
        assert _esperar(app, lambda: "AUTENTICAÇÃO" in app.lbl_status_selecao.cget("text"))
        assert app.matriz_estado == {}

        app.selecionar_destino(1)
        app.comutar_origem(5)
        assert _esperar(app, lambda: "AUTENTICAÇÃO ao alterar o Destino 1" in _texto_log(app))
        assert sim.estado.comandos == []


def test_resposta_de_configuracao_anterior_e_descartada(painel):
    with SimuladorKumo() as sim:
        app = painel(sim)
        assert _esperar(app, lambda: len(app.matriz_estado) == 64)
        geracao_antiga = app._geracao
        app._novo_cliente()  # como ao trocar o IP

        app._estado_lido(geracao_antiga, sim.endereco, ErroAutenticacao.SENHA_RECUSADA, None)
        assert "AUTENTICAÇÃO" not in app.lbl_status_selecao.cget("text")


def test_tally_nao_muda_se_o_operador_trocou_de_destino(painel):
    with SimuladorKumo() as sim:
        app = painel(sim)
        assert _esperar(app, lambda: len(app.matriz_estado) == 64)
        app.selecionar_destino(1)
        app.comutar_origem(40)
        app.selecionar_destino(2)  # antes da resposta chegar
        assert _esperar(app, lambda: app.matriz_estado.get(1) == 40)
        assert app.tally_origens[40].cget("highlightbackground") != "#FF0000"
        assert app.tally_origens[2].cget("highlightbackground") == "#FF0000"


def test_log_tem_limite_de_linhas(painel):
    with SimuladorKumo() as sim:
        app = painel(sim)
        for i in range(frontend.MAX_LINHAS_LOG + 50):
            app.adicionar_log(f"linha {i}")
        linhas = int(app.txt_log.index("end-1c").split(".")[0]) - 1
        assert linhas <= frontend.MAX_LINHAS_LOG


@pytest.mark.parametrize("senha,salvar_mesmo_assim,salvo", [
    ("segredo", False, True),   # teste ok: salva sem perguntar
    ("errada", False, False),   # senha recusada e o operador não confirma
    ("errada", True, True),     # senha recusada, mas o operador manda salvar
])
def test_formulario_inicial_testa_antes_de_salvar(tmp_path, monkeypatch, senha, salvar_mesmo_assim, salvo):
    monkeypatch.setenv("AJAREMOTE_PASTA", str(tmp_path))
    perguntas = []
    monkeypatch.setattr(frontend.messagebox, "askyesno", lambda *a, **k: perguntas.append(a) or salvar_mesmo_assim)
    with SimuladorKumo(senha="segredo") as sim:
        try:
            janela = frontend.InitialIPWindow()
        except tk.TclError as err:
            pytest.skip(f"Tkinter indisponível: {err}")
        janela.withdraw()
        janela.ent_ip.delete(0, tk.END)
        janela.ent_ip.insert(0, f"http://{sim.endereco}/")
        janela.ent_senha.insert(0, senha)
        janela._salvar_formulario()

        assert bool(perguntas) == (senha != "segredo")
        if salvo:
            assert janela.resultado[:2] == (sim.endereco, senha)
            assert frontend.ConfigManager.carregar_ip() == sim.endereco
            assert frontend.ConfigManager.carregar_senha() == senha
            assert senha not in (tmp_path / "config.json").read_text(encoding="utf-8")
        else:
            assert janela.resultado is None
            assert not (tmp_path / "config.json").exists()
            janela.destroy()


def test_formulario_recusa_endereco_invalido(tmp_path, monkeypatch):
    monkeypatch.setenv("AJAREMOTE_PASTA", str(tmp_path))
    erros = []
    monkeypatch.setattr(frontend.messagebox, "showerror", lambda *a, **k: erros.append(a))
    try:
        janela = frontend.InitialIPWindow()
    except tk.TclError as err:
        pytest.skip(f"Tkinter indisponível: {err}")
    janela.withdraw()
    janela.ent_ip.delete(0, tk.END)
    janela.ent_ip.insert(0, "10.0.0.5/config?x=1")
    janela._salvar_formulario()
    assert erros and janela.resultado is None
    janela.destroy()
