import pytest

import kumo
from kumo import KumoClient
from simulador_kumo import SimuladorKumo


class _Resp:
    def __init__(self, status_code, text=""):
        self.status_code = status_code
        self.text = text


class _SessaoGravadora:
    def __init__(self):
        self.chamadas = []

    def get(self, url, params=None, **kw):
        self.chamadas.append((url, dict(params)))
        if params["action"] == "get":
            return _Resp(200, '{"paramid":"x","value":"7"}')
        return _Resp(200, "{}")


@pytest.fixture
def simulador():
    with SimuladorKumo() as sim:
        yield sim


# ---------------------------------------------------------------- protocolo

def test_formato_exato_do_comando_enviado_para_a_kumo():
    sessao = _SessaoGravadora()
    KumoClient("10.0.0.5", session=sessao).comutar(12, 7)

    url, params = next(c for c in sessao.chamadas if c[1]["action"] == "set")
    assert url == "http://10.0.0.5/config"
    assert params == {
        "action": "set",
        "configid": "0",
        "paramid": "eParamID_XPT_Destination12_Status",
        "value": "7",
    }


@pytest.mark.parametrize("corpo", ['{"value":"3"}', '{"value":3}', '{"paramid":"a", "value" : "3", "x":1}'])
def test_le_valor_em_formatos_variados(corpo):
    assert kumo._extrair_valor(corpo) == 3


def test_nao_usa_proxy_do_sistema():
    assert KumoClient("10.0.0.5").http.trust_env is False


# ---------------------------------------------------------------- contra o simulador HTTP

def test_comuta_e_confirma_no_simulador(simulador):
    r = KumoClient(simulador.endereco, espera_entre_tentativas=0).comutar(5, 33)

    assert r.sucesso
    assert r.origem_anterior == 5  # estado de fábrica do simulador: 5 -> 5
    assert r.origem_confirmada == 33
    assert simulador.estado.roteamento[5] == 33


def test_le_estado_completo(simulador):
    simulador.estado.roteamento[64] = 2
    estado = KumoClient(simulador.endereco).ler_estado()
    assert len(estado) == 64
    assert estado[64] == 2 and estado[1] == 1


def test_ler_estado_de_matriz_offline_falha_rapido():
    with SimuladorKumo() as sim:
        endereco = sim.endereco  # porta que ficará fechada
    with pytest.raises(kumo.requests.exceptions.RequestException):
        KumoClient(endereco, timeout=0.5).ler_estado()


def test_erro_http_tenta_novamente_e_falha(simulador):
    simulador.estado.status_forcado = 500
    r = KumoClient(simulador.endereco, espera_entre_tentativas=0).comutar(1, 2, tentativas=3)

    assert not r.sucesso
    assert r.status_http == 500
    assert r.tentativas == 3
    assert not r.falha_conexao


def test_matriz_que_nao_comuta_e_detectada(simulador):
    simulador.estado.ignorar_set = True
    r = KumoClient(simulador.endereco, espera_entre_tentativas=0).comutar(1, 9, tentativas=2)

    assert not r.sucesso
    assert r.origem_confirmada == 1


def test_matriz_offline():
    with SimuladorKumo() as sim:
        endereco = sim.endereco
    r = KumoClient(endereco, timeout=0.5, espera_entre_tentativas=0).comutar(1, 2, tentativas=2)

    assert not r.sucesso
    assert r.falha_conexao


# ---------------------------------------------------------------- endereço da matriz

@pytest.mark.parametrize("valor,esperado", [
    ("192.168.0.2", "192.168.0.2"),
    (" 10.0.0.5 ", "10.0.0.5"),
    ("127.0.0.1:8080", "127.0.0.1:8080"),
    ("http://192.168.0.2/", "192.168.0.2"),
    ("kumo.local", "kumo.local"),
])
def test_endereco_valido(valor, esperado):
    assert kumo.validar_endereco(valor) == esperado


@pytest.mark.parametrize("valor", [
    "", "256.1.1.1", "10.0.0.5:0", "10.0.0.5:99999", "10.0.0.5/config?x=1",
    "user@evil.com", "a b", "10.0.0.5:80/x", "-host",
])
def test_endereco_invalido(valor):
    assert kumo.validar_endereco(valor) is None


# ---------------------------------------------------------------- autenticação

@pytest.mark.parametrize("sem_login", ["401", "redirect", "html"])
def test_comuta_com_senha_correta(sem_login):
    with SimuladorKumo(senha="segredo", sem_login=sem_login) as sim:
        r = KumoClient(sim.endereco, senha="segredo", espera_entre_tentativas=0).comutar(7, 21)
        assert r.sucesso, r.erro
        assert sim.estado.roteamento[7] == 21
        assert sim.estado.logins == [("segredo", True)]  # um login, reaproveitado


@pytest.mark.parametrize("sem_login", ["401", "redirect", "html"])
def test_le_estado_com_senha(sem_login):
    with SimuladorKumo(senha="segredo", sem_login=sem_login) as sim:
        assert len(KumoClient(sim.endereco, senha="segredo").ler_estado()) == 64
        assert len(sim.estado.logins) == 1


@pytest.mark.parametrize("sem_login", ["401", "redirect", "html"])
def test_senha_errada_e_falha_de_autenticacao(sem_login):
    """No modo 'html' a página de login vem com HTTP 200: não pode virar sucesso."""
    with SimuladorKumo(senha="segredo", sem_login=sem_login) as sim:
        r = KumoClient(sim.endereco, senha="errada", espera_entre_tentativas=0).comutar(7, 21)
        assert not r.sucesso
        assert r.falha_autenticacao and not r.falha_conexao
        assert r.motivo_autenticacao == kumo.ErroAutenticacao.SENHA_RECUSADA
        assert sim.estado.comandos == []


@pytest.mark.parametrize("sem_login", ["401", "redirect", "html"])
def test_ler_estado_sem_senha_levanta_erro_de_autenticacao(sem_login):
    """Antes, a página de login (HTTP 200) era aceita como estado válido."""
    with SimuladorKumo(senha="segredo", sem_login=sem_login) as sim:
        with pytest.raises(kumo.ErroAutenticacao) as erro:
            KumoClient(sim.endereco).ler_estado()
        assert erro.value.motivo == kumo.ErroAutenticacao.SENHA_NECESSARIA


def test_senha_configurada_em_matriz_sem_autenticacao_nao_atrapalha(simulador):
    r = KumoClient(simulador.endereco, senha="qualquer", espera_entre_tentativas=0).comutar(3, 9)
    assert r.sucesso
    assert simulador.estado.logins == []  # só faz login (e envia a senha) se a matriz pedir


def test_sessao_expirada_faz_login_de_novo():
    with SimuladorKumo(senha="segredo") as sim:
        cliente = KumoClient(sim.endereco, senha="segredo", espera_entre_tentativas=0)
        assert cliente.comutar(1, 5).sucesso
        sim.estado.encerrar_sessoes()
        assert cliente.comutar(1, 6).sucesso
        assert len(sim.estado.logins) == 2


def test_destino_bloqueado_403_nao_e_confundido_com_senha():
    with SimuladorKumo(senha="segredo") as sim:
        sim.estado.bloqueados.add(4)
        r = KumoClient(sim.endereco, senha="segredo", espera_entre_tentativas=0).comutar(4, 9, tentativas=2)
        assert not r.sucesso
        assert not r.falha_autenticacao and not r.falha_conexao
        assert r.status_http == 403


@pytest.mark.parametrize("senha,esperado", [
    ("segredo", "ok"), ("errada", "senha_recusada"), ("", "senha_necessaria"),
])
def test_diagnostico_de_conexao(senha, esperado):
    with SimuladorKumo(senha="segredo") as sim:
        assert kumo.diagnosticar_conexao(sim.endereco, senha)[0] == esperado


def test_senha_nao_aparece_no_erro():
    with SimuladorKumo(senha="segredo") as sim:
        r = KumoClient(sim.endereco, senha="minha-senha-secreta", espera_entre_tentativas=0).comutar(1, 2)
        assert "minha-senha-secreta" not in r.erro
