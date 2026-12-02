import sys
from app import create_app, db
from sqlalchemy import text

app = create_app()

def set_os_auto_increment():
    with app.app_context():
        print("🔧 Iniciando alteração do AUTO_INCREMENT da tabela ordens_servico...")
        try:
            # Comando SQL para alterar o valor inicial do ID (Ordem de Serviço)
            # O MySQL usará esse número para a próxima inserção
            db.session.execute(text("ALTER TABLE ordens_servico AUTO_INCREMENT = 3125;"))
            db.session.commit()
            print("✅ Sucesso! A próxima Ordem de Serviço será gerada com o número 3125.")
        except Exception as e:
            db.session.rollback()
            print(f"❌ Erro ao tentar alterar o AUTO_INCREMENT: {str(e)}")
            print("Lembre-se: O SQLite local pode não suportar esse comando exatamente igual ao MySQL de produção.")

if __name__ == '__main__':
    set_os_auto_increment()
