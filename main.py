import backend
import frontend


def main():
    ip_configurado = backend.ConfigManager.carregar_ip()
    senha = ""
    senha_ilegivel = False

    if ip_configurado:
        senha = backend.ConfigManager.carregar_senha()
        if senha is None:  # config.json de outro computador/usuário
            senha, senha_ilegivel = "", True
    else:
        # Primeira execução: pede endereço e senha, testa e salva
        ip_configurado, senha = frontend.solicitar_matriz_inicial()

    if ip_configurado:
        app = frontend.GerenciadorEncoders(
            ip_matriz=ip_configurado, senha_matriz=senha, senha_ilegivel=senha_ilegivel
        )
        app.mainloop()


if __name__ == "__main__":
    main()
