import sys
from app import create_app, db
from sqlalchemy import text

app = create_app()

def migrate_dia_vencimento():
    with app.app_context():
        print("🔧 Iniciando migração: Adicionando coluna 'dia_vencimento' na tabela 'cartoes_credito'...")
        try:
            db.session.execute(text("ALTER TABLE cartoes_credito ADD COLUMN dia_vencimento INTEGER;"))
            db.session.commit()
            print("✅ Sucesso! Coluna 'dia_vencimento' adicionada com sucesso.")
        except Exception as e:
            db.session.rollback()
            erro = str(e)
            if "Duplicate column name" in erro or "duplicate column" in erro.lower():
                print("✅ A coluna 'dia_vencimento' já existe no banco de dados. Nenhuma alteração foi necessária.")
            else:
                print(f"❌ Erro ao rodar a migração (SQLite local pode não suportar ou outro erro ocorreu): {erro}")

if __name__ == '__main__':
    migrate_dia_vencimento()
