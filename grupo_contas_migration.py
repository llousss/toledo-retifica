import sys
from app import create_app, db
from sqlalchemy import text

app = create_app()

def migrate_grupo_id():
    with app.app_context():
        print("🔧 Iniciando migração: Adicionando coluna 'grupo_id' na tabela 'contas_pagar'...")
        try:
            db.session.execute(text("ALTER TABLE contas_pagar ADD COLUMN grupo_id VARCHAR(50);"))
            db.session.commit()
            print("✅ Sucesso! Coluna 'grupo_id' adicionada com sucesso.")
        except Exception as e:
            db.session.rollback()
            erro = str(e)
            if "Duplicate column name" in erro or "duplicate column" in erro.lower():
                print("✅ A coluna 'grupo_id' já existe no banco de dados. Nenhuma alteração foi necessária.")
            else:
                print(f"❌ Erro ao rodar a migração (SQLite local pode não suportar ou outro erro ocorreu): {erro}")

if __name__ == '__main__':
    migrate_grupo_id()
