from app import create_app, db
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        is_sqlite = 'sqlite' in str(db.engine.url)

        if is_sqlite:
            print("SQLite não impõe NOT NULL em colunas já existentes de forma simples; nada a fazer (novas instalações já usam o schema atual via db.create_all()).")
            return

        colunas = [
            ("descricao_cobertura", "TEXT NULL"),
            ("prazo_garantia", "VARCHAR(100) NULL"),
            ("data_inicio", "DATE NULL"),
            ("data_termino", "DATE NULL"),
            ("emissor_nome", "VARCHAR(100) NULL"),
        ]

        for coluna, tipo in colunas:
            try:
                db.session.execute(text(f"ALTER TABLE termos_garantia MODIFY COLUMN {coluna} {tipo};"))
                db.session.commit()
                print(f"Coluna '{coluna}' agora aceita NULL.")
            except Exception as e:
                db.session.rollback()
                print(f"Erro ao alterar '{coluna}': {e}")

        print("Migração finalizada.")

if __name__ == '__main__':
    run_migration()
