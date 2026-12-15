# Changelog

## Registro de correções

### Revisão de segurança e senha da matriz: 15/12/2026

- **Crítico:** o painel usava uma API que não é a da KUMO (`POST /options` com `eParamID_XKEY_Destination<N>Source`), introduzida na reescrita da interface. Voltou a usar a API da versão original e do AjaSchedule: `GET /config?action=get|set&paramid=eParamID_XPT_Destination<N>_Status`. O cliente HTTP (`kumo.py`) é o mesmo do AjaSchedule.
- **Novo:** suporte a KUMO com login habilitado, igual ao AjaSchedule: campo de senha no primeiro prompt e em **Configurar Matriz**; `POST /authenticator/login` com `password_provided` só quando a matriz pede; novo login automático se a sessão expirar.
- A página HTML de login (HTTP 200) não é mais tomada como resposta válida; um 403 de destino travado (lock) não é confundido com senha.
- Log e barra de status distinguem **falha de AUTENTICAÇÃO** de **falha de CONEXÃO**; falha de autenticação ao comutar mostra um alerta.
- A senha fica no `config.json` protegida com DPAPI do Windows (`segredo.py`) e nunca vai para o log. O painel avisa quando a senha salva não pode ser lida (config de outro computador).
- O endereço é validado (IP ou host, porta opcional; aceita colar `http://...`) e a conexão é testada antes de salvar, com opção de salvar mesmo assim.
- Pedidos à matriz não usam o proxy do sistema (a senha iria para o proxy).
- `config.json` ficava na pasta de trabalho atual; aberto por atalho ou agendador, o programa não achava a configuração. Agora fica na pasta do programa e é gravado de forma atômica.
- A interface era acessada a partir das threads de rede. Agora os pedidos passam por uma única thread, em ordem (o cliente e a sessão de login não são thread-safe), e as respostas voltam por fila para a thread da interface.
- Ao trocar o IP, o estado lido da matriz anterior continuava sendo exibido, e uma resposta atrasada do IP antigo podia sobrescrever o novo. Respostas antigas agora são descartadas.
- Se o operador trocava de destino antes da resposta de uma comutação, o tally do destino novo mostrava a origem errada.
- Comutação confirmada lendo a matriz de volta; a origem realmente roteada é exibida se a matriz não confirmar.
- Botão **↻ Reconectar** (antes era preciso reiniciar o programa se a matriz estivesse fora do ar na abertura). Histórico limitado às últimas 500 linhas.
- Simulador da KUMO (`tools/simulador_kumo.py`, com `--senha`) e testes ponta a ponta do painel contra ele.
- **Testado com:** `python -m pytest` (68 testes), `python -m pyflakes` e o painel aberto contra o simulador com senha. **Ainda não testado numa KUMO física com login habilitado.**

### GL-01 a GL-06: 02/11/2026

- **GL-03:** adicionados `README.md` e `LICENSE`.
- **GL-04:** adicionados testes automatizados, verificação no GitHub Actions e Dependabot.
- **GL-06:** versões fixadas; `requirements-dev.txt` separa as ferramentas de compilação e teste.
- **Testado com:** `python -m pytest` e `python -m compileall`.
