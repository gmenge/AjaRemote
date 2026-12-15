import sys

import pytest

import segredo


@pytest.mark.parametrize("senha", ["password", "Sênha com espaço & símbolos #1", "x" * 200])
def test_protege_e_revela(senha):
    salvo = segredo.proteger(senha)
    assert senha not in salvo
    assert segredo.revelar(salvo) == senha


def test_sem_senha():
    assert segredo.proteger("") == ""
    assert segredo.revelar("") == ""
    assert segredo.revelar(None) == ""


@pytest.mark.skipif(sys.platform != "win32", reason="DPAPI só no Windows")
def test_usa_dpapi_no_windows():
    assert segredo.proteger("abc").startswith(segredo.PREFIXO_DPAPI)


def test_valor_de_outro_computador_nao_pode_ser_lido():
    assert segredo.revelar(segredo.PREFIXO_DPAPI + "QUJDREVG") is None


def test_senha_digitada_a_mao_no_config():
    assert segredo.revelar("senha-manual") == "senha-manual"
