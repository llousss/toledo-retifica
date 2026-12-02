import os
from flask import Flask
from flask_sqlalchemy import SQLAlchemy
from flask_login import LoginManager
from config import Config
from flask import redirect, url_for
from flask_login import current_user
from flask_wtf.csrf import CSRFProtect
from flask_limiter import Limiter
from flask_limiter.util import get_remote_address


db = SQLAlchemy()
login_manager = LoginManager()
csrf = CSRFProtect()
limiter = Limiter(
    key_func=get_remote_address,
    default_limits=["300 per day", "100 per hour"],
    storage_uri="memory://"
)

def create_app():
    app = Flask(__name__)
    app.config.from_object(Config)

    # Falha rapida se configuracoes criticas de producao nao forem definidas
    if not app.config.get('SECRET_KEY'):
        raise RuntimeError(
            "SECRET_KEY nao configurada. Defina SECRET_KEY (ou FLASK_SECRET_KEY) no ambiente."
        )
    if not app.config.get('SQLALCHEMY_DATABASE_URI'):
        raise RuntimeError("DATABASE_URL/SQLALCHEMY_DATABASE_URI nao configurada.")
    if os.environ.get('FLASK_ENV') != 'production':
        # Em ambiente local, evita bloquear testes por HTTPS/cookies seguros.
        app.config['SESSION_COOKIE_SECURE'] = False
        app.config['REMEMBER_COOKIE_SECURE'] = False

    db.init_app(app)
    login_manager.init_app(app)
    csrf.init_app(app)
    limiter.init_app(app)
    login_manager.login_view = 'auth.login'

    # IMPORTAÇÃO DIRETA DO ARQUIVO
    from app.routes.auth import auth_bp
    from app.routes.os import os_bp
    from app.routes.admin import admin_bp
    from app.routes.financeiro import financeiro_bp
    from app.routes.clientes import clientes_bp
    from app.routes.produtos import produtos_bp 
    from app.routes.combustiveis import combustiveis_bp 
    from app.routes.rh import rh_bp 
    # ADICIONADO: Importação do novo módulo de Relatórios
    from app.routes.relatorios import relatorios_bp 
    
    # REGISTRO
    app.register_blueprint(auth_bp)
    app.register_blueprint(os_bp, url_prefix='/os')
    app.register_blueprint(admin_bp, url_prefix='/admin')
    app.register_blueprint(financeiro_bp, url_prefix='/financeiro')
    app.register_blueprint(clientes_bp, url_prefix='/clientes')
    app.register_blueprint(produtos_bp, url_prefix='/produtos')
    app.register_blueprint(combustiveis_bp, url_prefix='/combustiveis')
    app.register_blueprint(rh_bp, url_prefix='/rh')
    # ADICIONADO: Registro do novo módulo de Relatórios com o prefixo /relatorios
    app.register_blueprint(relatorios_bp, url_prefix='/relatorios')

    @app.route('/')
    def index():
        if current_user.is_authenticated:
            return redirect(url_for(current_user.get_home_url()))
        return redirect(url_for('auth.login'))

    @app.after_request
    def add_security_headers(response):
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['X-Frame-Options'] = 'SAMEORIGIN'
        response.headers['Referrer-Policy'] = 'strict-origin-when-cross-origin'
        response.headers['Content-Security-Policy'] = "default-src 'self' https: data: 'unsafe-inline' 'unsafe-eval'"
        return response
    
    # --- FILTROS DE FORMATAÇÃO (JINJA2) ---

    @app.template_filter('moeda')
    def moeda(valor):
        if valor is None:
            return "R$ 0,00"
        return f"R$ {float(valor):,.2f}".replace(',', 'X').replace('.', ',').replace('X', '.')

    @app.template_filter('formata_doc')
    def formata_doc(v):
        """Filtro para formatar CPF (11 dígitos) ou CNPJ (14 dígitos)"""
        if not v: return ""
        v = "".join(filter(str.isdigit, str(v))) # Garante que só existam números
        if len(v) == 11:
            return f"{v[:3]}.{v[3:6]}.{v[6:9]}-{v[9:]}"
        elif len(v) == 14:
            return f"{v[:2]}.{v[2:5]}.{v[5:8]}/{v[8:12]}-{v[12:]}"
        return v

    @app.template_filter('formata_tel')
    def formata_tel(v):
        """Filtro para formatar Telefone (10 dígitos) ou Celular (11 dígitos)"""
        if not v: return ""
        v = "".join(filter(str.isdigit, str(v)))
        if len(v) == 11:
            return f"({v[:2]}) {v[2:7]}-{v[7:]}"
        elif len(v) == 10:
            return f"({v[:2]}) {v[2:6]}-{v[6:]}"
        return v

    return app