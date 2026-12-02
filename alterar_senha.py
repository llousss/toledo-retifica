import sys
from app import create_app, db
from app.models import Usuario

def alterar_senha(email, nova_senha):
    app = create_app()
    with app.app_context():
        usuario = Usuario.query.filter_by(email=email).first()
        if usuario:
            usuario.set_senha(nova_senha)
            db.session.commit()
            print(f"Senha do usuário {email} alterada com sucesso!")
        else:
            print(f"Usuário {email} não encontrado.")

if __name__ == '__main__':
    if len(sys.argv) != 3:
        print("Uso: python alterar_senha.py <email> <nova_senha>")
        print("Exemplo: python alterar_senha.py admin@exemplo.invalid nova_senha_123")
    else:
        email = sys.argv[1]
        nova_senha = sys.argv[2]
        alterar_senha(email, nova_senha)
