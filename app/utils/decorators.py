from functools import wraps
from flask import abort, redirect, url_for, flash
from flask_login import current_user

def admin_required(f):
    """Acesso restrito para Master (1) e Admin (2)."""
    @wraps(f)
    def decorated_function(*args, **kwargs):
        if not current_user.is_authenticated or current_user.role_id not in [1, 2]:
            abort(403)
        
        # Bloqueio de segurança para troca de senha obrigatória
        if current_user.forcar_troca_senha:
            flash("Você precisa alterar sua senha para acessar esta área.")
            return redirect(url_for('auth.trocar_senha_obrigatoria'))
            
        return f(*args, **kwargs)
    return decorated_function


def permission_required(modulo_chave):
    """
    Novo decorador granular. 
    Verifica se o usuário tem acesso a um módulo específico (Ex: 'financeiro').
    """
    def decorator(f):
        @wraps(f)
        def decorated_function(*args, **kwargs):
            if not current_user.is_authenticated:
                return redirect(url_for('auth.login'))
            
            # 1. Verifica se precisa trocar a senha antes de qualquer coisa
            if current_user.forcar_troca_senha:
                flash("Por favor, altere sua senha para continuar.")
                return redirect(url_for('auth.trocar_senha_obrigatoria'))

            # 2. Verifica a permissão usando o método que criamos no models.py
            # Note que o método tem_permissao já libera Master/Admin automaticamente.
            chaves = (modulo_chave,) if isinstance(modulo_chave, str) else modulo_chave
            if not any(current_user.tem_permissao(chave) for chave in chaves):
                abort(403) # Acesso negado se não tiver o módulo ou perfil

            return f(*args, **kwargs)
        return decorated_function
    return decorator