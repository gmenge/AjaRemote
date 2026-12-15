import json
import os

import pytest

import backend
import segredo


@pytest.fixture
def pasta(tmp_path, monkeypatch):
    monkeypatch.setenv(backend.VARIAVEL_PASTA, str(tmp_path))
    return tmp_path


def test_salvar_preserva_outras_configuracoes(pasta):
    (pasta / "config.json").write_text(json.dumps({"tema": "escuro"}), encoding="utf-8")

    assert backend.ConfigManager.salvar_matriz("10.0.0.5", "")

    assert backend.ConfigManager.carregar_ip() == "10.0.0.5"
    assert json.loads((pasta / "config.json").read_text(encoding="utf-8"))["tema"] == "escuro"


def test_sem_arquivo_nao_ha_ip(pasta):
    assert backend.ConfigManager.carregar_ip() is None
    assert backend.ConfigManager.carregar_senha() == ""


def test_config_corrompido_nao_derruba(pasta):
    (pasta / "config.json").write_text("{ pela metade", encoding="utf-8")
    assert backend.ConfigManager.carregar_ip() is None
    assert backend.ConfigManager.salvar_matriz("10.0.0.6", "")
    assert backend.ConfigManager.carregar_ip() == "10.0.0.6"


def test_senha_salva_protegida_e_lida_de_volta(pasta):
    assert backend.ConfigManager.salvar_matriz("10.0.0.5", "minha-senha-secreta")

    bruto = (pasta / "config.json").read_text(encoding="utf-8")
    assert "minha-senha-secreta" not in bruto
    assert backend.ConfigManager.carregar_senha() == "minha-senha-secreta"


def test_remover_senha(pasta):
    backend.ConfigManager.salvar_matriz("10.0.0.5", "abc")
    backend.ConfigManager.salvar_matriz("10.0.0.5", "")
    assert backend.ConfigManager.carregar_senha() == ""


def test_senha_de_outro_computador_e_ilegivel(pasta):
    (pasta / "config.json").write_text(
        json.dumps({"ip_matriz": "10.0.0.5", "senha_matriz": segredo.PREFIXO_DPAPI + "QUJDREVG"}),
        encoding="utf-8",
    )
    assert backend.ConfigManager.carregar_senha() is None


def test_config_fica_na_pasta_do_programa_e_nao_na_pasta_atual(tmp_path, monkeypatch):
    monkeypatch.delenv(backend.VARIAVEL_PASTA, raising=False)
    monkeypatch.chdir(tmp_path)
    assert os.path.dirname(backend.caminho_config()) == os.path.dirname(os.path.abspath(backend.__file__))


def test_gravacao_nao_deixa_temporarios(pasta):
    backend.ConfigManager.salvar_matriz("10.0.0.5", "x")
    assert [p.name for p in pasta.iterdir()] == ["config.json"]
