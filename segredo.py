# ==============================================================================
# Proteção da senha da matriz no config.json (mesmo esquema do AjaSchedule).
#
# No Windows usa a DPAPI (CryptProtectData): o valor salvo só pode ser lido
# pelo mesmo usuário no mesmo computador. Um config.json copiado para outra
# máquina não revela a senha; nesse caso ela precisa ser informada de novo.
# Em outros sistemas (só testes), guarda em base64 com o prefixo "texto:".
# ==============================================================================

import base64
import sys

PREFIXO_DPAPI = "dpapi:"
PREFIXO_TEXTO = "texto:"

_CRYPTPROTECT_UI_FORBIDDEN = 0x1
_ENTROPIA = b"AjaRemote-senha-matriz"


def _dpapi(dados, proteger):
    import ctypes
    from ctypes import wintypes

    class DATA_BLOB(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    def blob(b):
        buf = ctypes.create_string_buffer(b, len(b))
        return DATA_BLOB(len(b), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    crypt32 = ctypes.WinDLL("crypt32", use_last_error=True)
    kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
    entrada, _buf_entrada = blob(dados)
    entropia, _buf_entropia = blob(_ENTROPIA)
    saida = DATA_BLOB()
    funcao = crypt32.CryptProtectData if proteger else crypt32.CryptUnprotectData
    ok = funcao(
        ctypes.byref(entrada), None, ctypes.byref(entropia), None, None,
        _CRYPTPROTECT_UI_FORBIDDEN, ctypes.byref(saida),
    )
    if not ok:
        raise OSError(ctypes.get_last_error(), "falha na DPAPI")
    try:
        return ctypes.string_at(saida.pbData, saida.cbData)
    finally:
        kernel32.LocalFree(saida.pbData)


def proteger(senha):
    """Senha -> texto para salvar no config.json ("" se não houver senha)."""
    if not senha:
        return ""
    dados = senha.encode("utf-8")
    if sys.platform == "win32":
        try:
            return PREFIXO_DPAPI + base64.b64encode(_dpapi(dados, True)).decode("ascii")
        except OSError:
            pass
    return PREFIXO_TEXTO + base64.b64encode(dados).decode("ascii")


def revelar(valor):
    """
    Texto salvo -> senha. "" se não houver senha; None se ela existir mas
    não puder ser lida (ex.: config.json vindo de outro computador/usuário).
    """
    valor = str(valor or "")
    if not valor:
        return ""
    try:
        if valor.startswith(PREFIXO_DPAPI):
            if sys.platform != "win32":
                return None
            return _dpapi(base64.b64decode(valor[len(PREFIXO_DPAPI):]), False).decode("utf-8")
        if valor.startswith(PREFIXO_TEXTO):
            return base64.b64decode(valor[len(PREFIXO_TEXTO):]).decode("utf-8")
    except (OSError, ValueError):
        return None
    return valor  # senha digitada à mão no config.json, sem prefixo
