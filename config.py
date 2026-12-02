import os
from dotenv import load_dotenv

load_dotenv()

class Config:
    SECRET_KEY = (
        os.environ.get('SECRET_KEY')
        or os.environ.get('FLASK_SECRET_KEY')
    )

    # Configuracoes do Banco de Dados
    SQLALCHEMY_DATABASE_URI = (
        os.environ.get('DATABASE_URL')
        or os.environ.get('SQLALCHEMY_DATABASE_URI')
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    
    # Previne que a conexao caia (MySQL has gone away) na hospedagem
    SQLALCHEMY_ENGINE_OPTIONS = {
        'pool_recycle': 280,
        'pool_pre_ping': True
    }

    # Definicao do Fuso Horario Local
    TIMEZONE = 'America/Sao_Paulo'

    # Hardening de sessao/cookies para ambiente publico
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SECURE = True
    SESSION_COOKIE_SAMESITE = 'Strict'
    REMEMBER_COOKIE_HTTPONLY = True
    REMEMBER_COOKIE_SECURE = True