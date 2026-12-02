from app import create_app, db
from sqlalchemy import text

app = create_app()

with app.app_context():
    try:
        print("Adicionando coluna ip_address em logs_sistema...")
        db.session.execute(text("ALTER TABLE logs_sistema ADD COLUMN ip_address VARCHAR(45);"))
        db.session.commit()
        print("Coluna ip_address adicionada com sucesso.")
    except Exception as e:
        print(f"Erro (ou a coluna já existe): {e}")
        db.session.rollback()
