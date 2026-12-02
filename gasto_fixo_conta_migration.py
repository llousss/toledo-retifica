import sys
from app import create_app, db
from sqlalchemy import text

app = create_app()

def migrate_is_gasto_fixo():
    with app.app_context():
        print("🔧 Iniciando migração: Adicionando coluna 'is_gasto_fixo' na tabela 'contas_pagar'...")
        try:
            db.session.execute(text("ALTER TABLE contas_pagar ADD COLUMN is_gasto_fixo BOOLEAN NOT NULL DEFAULT 0;"))
            db.session.commit()
            print("✅ Sucesso! Coluna 'is_gasto_fixo' adicionada com sucesso.")
        except Exception as e:
            db.session.rollback()
            erro = str(e)
            if "Duplicate column name" in erro or "duplicate column" in erro.lower():
                print("✅ A coluna 'is_gasto_fixo' já existe no banco de dados. Nenhuma alteração foi necessária.")
            else:
                print(f"❌ Erro ao rodar a migração (SQLite local pode não suportar ou outro erro ocorreu): {erro}")
                return

        try:
            db.session.execute(text("UPDATE contas_pagar SET is_gasto_fixo = 0 WHERE is_gasto_fixo IS NULL;"))
            db.session.commit()
            print("✅ Registros antigos normalizados (is_gasto_fixo = 0).")
        except Exception as e:
            db.session.rollback()
            print(f"⚠️ Não foi possível normalizar os registros antigos: {str(e)}")

if __name__ == '__main__':
    migrate_is_gasto_fixo()
