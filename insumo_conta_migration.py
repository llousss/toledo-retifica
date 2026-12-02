import sys
from app import create_app, db
from sqlalchemy import text

app = create_app()

def migrate_is_insumo():
    with app.app_context():
        print("🔧 Iniciando migração: Adicionando coluna 'is_insumo' na tabela 'contas_pagar'...")
        try:
            db.session.execute(text("ALTER TABLE contas_pagar ADD COLUMN is_insumo BOOLEAN NOT NULL DEFAULT 0;"))
            db.session.commit()
            print("✅ Sucesso! Coluna 'is_insumo' adicionada com sucesso.")
        except Exception as e:
            db.session.rollback()
            erro = str(e)
            if "Duplicate column name" in erro or "duplicate column" in erro.lower():
                print("✅ A coluna 'is_insumo' já existe no banco de dados. Nenhuma alteração foi necessária.")
            else:
                print(f"❌ Erro ao rodar a migração (SQLite local pode não suportar ou outro erro ocorreu): {erro}")
                return

        try:
            db.session.execute(text("UPDATE contas_pagar SET is_insumo = 0 WHERE is_insumo IS NULL;"))
            db.session.commit()
            print("✅ Registros antigos normalizados (is_insumo = 0).")
        except Exception as e:
            db.session.rollback()
            print(f"⚠️ Não foi possível normalizar os registros antigos: {str(e)}")

if __name__ == '__main__':
    migrate_is_insumo()
