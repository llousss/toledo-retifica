from app import create_app, db
from app.models import Usuario, Role, Modulo
import sqlalchemy
from sqlalchemy import text
import os
import secrets

app = create_app()

def garantir_banco_existe(app):
    uri = app.config['SQLALCHEMY_DATABASE_URI']
    if 'sqlite' in uri: return 
    base_uri, db_name = uri.rsplit('/', 1)
    engine = sqlalchemy.create_engine(base_uri)
    with engine.connect() as conn:
        conn.execute(text("COMMIT"))
        conn.execute(text(f"CREATE DATABASE IF NOT EXISTS {db_name} CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"))
    engine.dispose()

with app.app_context():
    try:
        env = os.environ.get("FLASK_ENV", "development")
        if env == "production":
            raise RuntimeError("setup_db.py bloqueado em producao.")

        garantir_banco_existe(app)
        
        print("Limpando banco de dados...")
        
        # --- SOLUÇÃO DO BLOQUEIO DE CHAVE ESTRANGEIRA NO MYSQL ---
        if 'sqlite' not in app.config['SQLALCHEMY_DATABASE_URI']:
            # Usamos a MESMA conexão para desativar a segurança, apagar as tabelas e reativar.
            with db.engine.connect() as conn:
                conn.execute(text("SET FOREIGN_KEY_CHECKS = 0;"))
                db.metadata.drop_all(conn)
                conn.execute(text("SET FOREIGN_KEY_CHECKS = 1;"))
                conn.commit()
        else:
            db.drop_all() # Comportamento normal se for SQLite
            
        # Criação limpa de todas as tabelas com a nova estrutura
        db.create_all()

        # SEED: Módulos (Detalhados tela a tela)
        modulos_padrao = [
            {"nome": "Ordens de Serviço", "chave": "os"},
            {"nome": "Contas a Pagar", "chave": "contas_pagar"},
            {"nome": "Recebíveis", "chave": "recebiveis"},
            {"nome": "Cartões de Crédito", "chave": "cartoes"},
            {"nome": "Clientes e Veículos", "chave": "clientes"},
            {"nome": "Catálogo e Estoque", "chave": "produtos"},
            {"nome": "Recursos Humanos (RH)", "chave": "rh"},
            {"nome": "Controle de Combustíveis", "chave": "combustiveis"},
            {"nome": "Relatórios Internos", "chave": "relatorios"}
        ]
        
        for m in modulos_padrao:
            db.session.add(Modulo(nome=m['nome'], chave=m['chave']))
        
        # SEED: Roles (Níveis de Acesso Globais)
        roles = [Role(nome="Master"), Role(nome="Admin"), Role(nome="Colaborador")]
        for r in roles: db.session.add(r)
        db.session.commit()

        # SEED: Administrador Master (Acesso inquestionável a tudo)
        role_master = Role.query.filter_by(nome="Master").first()
        senha_admin = os.environ.get("SEED_ADMIN_PASSWORD") or secrets.token_urlsafe(12)
        admin = Usuario.query.filter_by(email="admin@exemplo.invalid").first()
        if not admin:
            admin = Usuario(nome="Admin Toledo", email="admin@exemplo.invalid", role_id=role_master.id, forcar_troca_senha=True)
            admin.set_senha(senha_admin)
            db.session.add(admin)

        # SEED: Forçar a numeração da OS a iniciar no 3070
        db_uri = app.config.get('SQLALCHEMY_DATABASE_URI', '')
        if 'mysql' in db_uri:
            db.session.execute(text("ALTER TABLE ordens_servico AUTO_INCREMENT = 3070"))
        elif 'sqlite' in db_uri:
            try:
                db.session.execute(text("INSERT OR IGNORE INTO sqlite_sequence (name, seq) VALUES ('ordens_servico', 3069)"))
            except Exception:
                pass
        
        db.session.commit()
        print(f"Senha temporaria admin@exemplo.invalid: {senha_admin}")
        print("Sistema Retífica Toledo configurado com sucesso!")

    except Exception as e:
        db.session.rollback()
        print(f"Erro: {e}")