# AjaRemote

Painel desktop para Windows que controla matrizes de vídeo AJA KUMO 64x64 pela rede local.

## Como executar

```bash
pip install -r requirements.txt
python main.py
```

Na primeira abertura, informe o endereço da matriz (IP ou nome de host, com porta
opcional) e, se a KUMO estiver com login habilitado, a senha. A conexão é testada
antes de salvar. Depois, use **⚙️ CONFIGURAR MATRIZ** para alterar endereço ou senha.

A configuração fica em `config.json`, na pasta do programa (não vai para o
repositório). A senha é salva protegida pela DPAPI do Windows: só o mesmo usuário,
no mesmo computador, consegue lê-la. Copiado para outra máquina, o `config.json`
não revela a senha, e ela precisa ser informada de novo.

## Autenticação

A KUMO vem de fábrica sem login. Com login habilitado, o AjaRemote faz o login só
quando a matriz pede (`POST /authenticator/login`, como o módulo Bitfocus Companion
para KUMO) e refaz o login se a sessão expirar. Mesmo comportamento do AjaSchedule.

A KUMO só aceita HTTP: a senha e os comandos trafegam sem criptografia na rede
local, como no navegador. Use a matriz numa rede de controle isolada.

## Testes

```bash
pip install -r requirements-dev.txt
python -m pytest
```

Sem a matriz, use o simulador (com ou sem senha) e configure o endereço exibido:

```bash
python tools/simulador_kumo.py --porta 8080 --senha teste
```

## Marcas

Projeto independente, sem vínculo com a AJA Video Systems. AJA e KUMO são marcas
de seus respectivos proprietários e são citadas apenas para indicar compatibilidade.

## Licença

Todos os direitos reservados. Veja [LICENSE](LICENSE).
