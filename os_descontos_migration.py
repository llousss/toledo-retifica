from app import create_app, db
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        # Verificando qual dialeto de banco de dados estamos usando
        is_sqlite = 'sqlite' in str(db.engine.url)
        
        try:
            print("Tentando adicionar coluna 'desconto_mao_de_obra'...")
            if is_sqlite:
                db.session.execute(text("ALTER TABLE ordens_servico ADD COLUMN desconto_mao_de_obra NUMERIC(10, 2) DEFAULT 0"))
            else:
                db.session.execute(text("ALTER TABLE ordens_servico ADD COLUMN desconto_mao_de_obra NUMERIC(10, 2) DEFAULT 0;"))
            print("Coluna 'desconto_mao_de_obra' adicionada com sucesso.")
        except Exception as e:
            if "duplicate column" in str(e).lower() or "already exists" in str(e).lower() or "duplicate column name" in str(e).lower():
                print("A coluna 'desconto_mao_de_obra' já existe.")
            else:
                print(f"Erro ao adicionar 'desconto_mao_de_obra': {e}")
                
        try:
            print("Tentando adicionar coluna 'desconto_pecas'...")
            if is_sqlite:
                db.session.execute(text("ALTER TABLE ordens_servico ADD COLUMN desconto_pecas NUMERIC(10, 2) DEFAULT 0"))
            else:
                db.session.execute(text("ALTER TABLE ordens_servico ADD COLUMN desconto_pecas NUMERIC(10, 2) DEFAULT 0;"))
            print("Coluna 'desconto_pecas' adicionada com sucesso.")
        except Exception as e:
            if "duplicate column" in str(e).lower() or "already exists" in str(e).lower() or "duplicate column name" in str(e).lower():
                print("A coluna 'desconto_pecas' já existe.")
            else:
                print(f"Erro ao adicionar 'desconto_pecas': {e}")
                
        db.session.commit()
        print("Migração finalizada.")

if __name__ == '__main__':
    run_migration()
