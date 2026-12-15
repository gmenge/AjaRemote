# ==============================================================================
# Simulador da API HTTP da AJA KUMO 64x64 para testes sem a matriz.
#
# Uso manual:
#     python tools/simulador_kumo.py --porta 8080
# e configure o IP da matriz no AjaRemote como 127.0.0.1:8080
#
# Emula:
#     GET /config?action=get&paramid=eParamID_SysName
#     GET /config?action=get&paramid=eParamID_XPT_Destination<N>_Status
#     GET /config?action=set&paramid=eParamID_XPT_Destination<N>_Status&value=<origem>
#     POST /authenticator/login  (password_provided=<senha>) quando há senha
#
# Com senha (--senha), pedidos sem login são recusados como definido em
# --sem-login: 401, redirecionamento para a tela de login ou página HTML 200.
# ==============================================================================

import argparse
import json
import re
import secrets
import threading
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

_RE_DESTINO = re.compile(r"^eParamID_XPT_Destination(\d+)_Status$")


class EstadoKumo:
    def __init__(self, tamanho=64, nome="KUMO-SIMULADA"):
        self.tamanho = tamanho
        self.nome = nome
        self.roteamento = {d: d for d in range(1, tamanho + 1)}  # padrão: 1->1, 2->2...
        self.comandos = []  # histórico de 'set' recebidos: (destino, origem, horario)
        self.ignorar_set = False  # simula matriz que responde 200 mas não comuta
        self.status_forcado = None  # simula erro HTTP (ex.: 500)
        self.senha = None  # None = autenticação desabilitada (padrão de fábrica da KUMO)
        self.sem_login = "401"  # resposta sem login: "401", "redirect" ou "html"
        self.sessoes = set()
        self.bloqueados = set()  # destinos travados (lock): 'set' responde 403
        self.logins = []  # histórico: (senha_recebida, sucesso)
        self.lock = threading.Lock()

    def encerrar_sessoes(self):
        """Simula a sessão expirando na matriz."""
        with self.lock:
            self.sessoes.clear()


def _criar_handler(estado, verbose):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt, *args):
            if verbose:
                super().log_message(fmt, *args)

        def _responder(self, status, corpo):
            dados = json.dumps(corpo).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def _autenticado(self):
            if estado.senha is None:
                return True
            cookies = self.headers.get("Cookie", "")
            m = re.search(r"serenity-session=([0-9a-f]+)", cookies)
            return bool(m) and m.group(1) in estado.sessoes

        def _recusar_sem_login(self):
            if estado.sem_login == "redirect":
                self.send_response(302)
                self.send_header("Location", "/login.html")
                self.send_header("Content-Length", "0")
                self.end_headers()
            elif estado.sem_login == "html":
                dados = b"<html><body><form>Login - Password: <input type=password></form></body></html>"
                self.send_response(200)
                self.send_header("Content-Type", "text/html")
                self.send_header("Content-Length", str(len(dados)))
                self.end_headers()
                self.wfile.write(dados)
            else:
                self._responder(401, {"error": "authentication required"})

        def do_POST(self):
            url = urlparse(self.path)
            if url.path != "/authenticator/login":
                return self._responder(404, {"error": "not found"})
            tamanho = int(self.headers.get("Content-Length") or 0)
            campos = {k: v[0] for k, v in parse_qs(self.rfile.read(tamanho).decode("utf-8")).items()}
            recebida = campos.get("password_provided", "")
            sucesso = estado.senha is not None and recebida == estado.senha
            estado.logins.append((recebida, sucesso))
            if not sucesso:
                return self._responder(200, {"login": "failure"})
            token = secrets.token_hex(8)
            with estado.lock:
                estado.sessoes.add(token)
            dados = json.dumps({"login": "success"}).encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Set-Cookie", f"serenity-session={token}; Path=/")
            self.send_header("Content-Length", str(len(dados)))
            self.end_headers()
            self.wfile.write(dados)

        def do_GET(self):
            url = urlparse(self.path)
            if url.path != "/config":
                return self._responder(404, {"error": "not found"})

            if not self._autenticado():
                return self._recusar_sem_login()

            if estado.status_forcado:
                return self._responder(estado.status_forcado, {"error": "simulated"})

            q = {k: v[0] for k, v in parse_qs(url.query).items()}
            acao, param = q.get("action"), q.get("paramid", "")

            if param == "eParamID_SysName" and acao == "get":
                return self._responder(200, {"paramid": param, "value": estado.nome})

            m = _RE_DESTINO.match(param)
            if not m:
                return self._responder(400, {"error": f"paramid desconhecido: {param}"})

            destino = int(m.group(1))
            if not 1 <= destino <= estado.tamanho:
                return self._responder(400, {"error": f"destino fora da faixa: {destino}"})

            with estado.lock:
                if acao == "get":
                    valor = estado.roteamento[destino]
                    return self._responder(200, {"paramid": param, "value": str(valor)})

                if acao == "set":
                    try:
                        origem = int(q.get("value", ""))
                    except ValueError:
                        return self._responder(400, {"error": "value invalido"})
                    if not 1 <= origem <= estado.tamanho:
                        return self._responder(400, {"error": f"origem fora da faixa: {origem}"})
                    if destino in estado.bloqueados:
                        return self._responder(403, {"error": "destination locked"})
                    estado.comandos.append((destino, origem, datetime.now()))
                    if not estado.ignorar_set:
                        estado.roteamento[destino] = origem
                    if verbose:
                        print(f"[SIMULADOR] SET Destino {destino:02d} <- Origem {origem:02d}")
                    return self._responder(200, {"paramid": param, "value": str(origem)})

            return self._responder(400, {"error": f"action desconhecida: {acao}"})

    return Handler


class SimuladorKumo:
    """Servidor HTTP em thread; use como context manager nos testes."""

    def __init__(self, host="127.0.0.1", porta=0, verbose=False, senha=None, sem_login="401"):
        self.estado = EstadoKumo()
        self.estado.senha = senha
        self.estado.sem_login = sem_login
        self.servidor = ThreadingHTTPServer((host, porta), _criar_handler(self.estado, verbose))
        self.thread = threading.Thread(target=self.servidor.serve_forever, daemon=True)

    @property
    def endereco(self):
        host, porta = self.servidor.server_address[:2]
        return f"{host}:{porta}"

    def iniciar(self):
        self.thread.start()
        return self

    def parar(self):
        self.servidor.shutdown()
        self.servidor.server_close()

    def __enter__(self):
        return self.iniciar()

    def __exit__(self, *exc):
        self.parar()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Simulador da AJA KUMO para testes")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--porta", type=int, default=8080)
    parser.add_argument("--senha", default=None, help="exige login com esta senha")
    parser.add_argument("--sem-login", choices=["401", "redirect", "html"], default="401",
                        help="resposta a pedidos sem login (quando há senha)")
    args = parser.parse_args()

    sim = SimuladorKumo(args.host, args.porta, verbose=True, senha=args.senha, sem_login=args.sem_login)
    print(f"Simulador KUMO ouvindo em http://{sim.endereco}/config")
    print(f"No AjaRemote, configure o IP da matriz como: {sim.endereco}")
    if args.senha:
        print(f"Autenticação habilitada (senha: {args.senha!r}; sem login: {args.sem_login})")
    try:
        sim.servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nEncerrado.")
