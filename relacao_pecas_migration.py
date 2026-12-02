from app import create_app, db
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        is_sqlite = 'sqlite' in str(db.engine.url)

        try:
            print("Tentando adicionar coluna 'arquivo_relacao_pecas'...")
            if is_sqlite:
                db.session.execute(text("ALTER TABLE fechamento_os ADD COLUMN arquivo_relacao_pecas VARCHAR(255)"))
            else:
                db.session.execute(text("ALTER TABLE fechamento_os ADD COLUMN arquivo_relacao_pecas VARCHAR(255);"))
            db.session.commit()
            print("Coluna 'arquivo_relacao_pecas' adicionada com sucesso.")
        except Exception as e:
            db.session.rollback()
            if "duplicate column" in str(e).lower() or "already exists" in str(e).lower():
                print("A coluna 'arquivo_relacao_pecas' já existe.")
            else:
                print(f"Erro ao adicionar 'arquivo_relacao_pecas': {e}")

        print("Migração finalizada.")

if __name__ == '__main__':
    run_migration()
