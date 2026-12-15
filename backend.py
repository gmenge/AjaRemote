# ==============================================================================
# Configuração local do AjaRemote (config.json).
#
# - O arquivo fica na pasta do programa (do .exe ou do script), e não na pasta
#   de trabalho atual: aberto por um atalho ou pelo Agendador de Tarefas, a
#   pasta atual pode ser outra (ex.: C:\Windows\System32).
# - A gravação é atômica (arquivo temporário + os.replace).
# - A senha da matriz é salva protegida pela DPAPI (segredo.py).
# ==============================================================================

import json
import os
import sys
import tempfile

import segredo

DEFAULT_IP = "192.168.1.100"
NOME_CONFIG = "config.json"
VARIAVEL_PASTA = "AJAREMOTE_PASTA"


def pasta_aplicacao():
    """Pasta onde fica o config.json."""
    pasta = os.environ.get(VARIAVEL_PASTA)
    if pasta:
        return os.path.abspath(pasta)
    if getattr(sys, "frozen", False):  # executável do PyInstaller
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(__file__))


def caminho_config():
    return os.path.join(pasta_aplicacao(), NOME_CONFIG)


class ConfigManager:

    @staticmethod
    def _ler():
        try:
            with open(caminho_config(), "r", encoding="utf-8") as f:
                dados = json.load(f)
            return dados if isinstance(dados, dict) else {}
        except (OSError, ValueError):
            return {}

    @staticmethod
    def _salvar(**valores):
        dados = ConfigManager._ler()
        dados.update(valores)
        caminho = caminho_config()
        pasta = os.path.dirname(caminho)
        os.makedirs(pasta, exist_ok=True)
        fd, temporario = tempfile.mkstemp(prefix=".tmp-", suffix=".json", dir=pasta)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(dados, f, ensure_ascii=False, indent=4)
                f.flush()
                os.fsync(f.fileno())
            os.replace(temporario, caminho)
        except BaseException:
            try:
                os.remove(temporario)
            except OSError:
                pass
            raise

    @staticmethod
    def carregar_ip():
        return str(ConfigManager._ler().get("ip_matriz") or "").strip() or None

    @staticmethod
    def carregar_senha():
        """
        Senha da matriz salva; "" se não houver. None se existir mas não puder
        ser lida (config.json vindo de outro computador ou usuário).
        """
        return segredo.revelar(ConfigManager._ler().get("senha_matriz", ""))

    @staticmethod
    def salvar_matriz(ip, senha):
        """Salva endereço e senha (protegida). True se gravou."""
        try:
            ConfigManager._salvar(ip_matriz=ip, senha_matriz=segredo.proteger(senha))
            return True
        except OSError as e:
            print(f"Erro ao salvar {caminho_config()}: {e}", file=sys.stderr)
            return False
