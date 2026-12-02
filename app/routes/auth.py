from flask import Blueprint, render_template, redirect, url_for, request, flash
from flask_login import login_user, logout_user, login_required, current_user
from app.models import Usuario, db
from werkzeug.security import generate_password_hash # Necessário para salvar a nova senha
from app import limiter

auth_bp = Blueprint('auth', __name__)

@auth_bp.route('/login', methods=['GET', 'POST'])
@limiter.limit("10 per minute")
def login():
    if request.method == 'POST':
        email = (request.form.get('email') or '').strip().lower()
        senha = request.form.get('senha')
        user = Usuario.query.filter_by(email=email).first()

        if user and user.checar_senha(senha):
            if not user.ativo:
                flash("Usuário desativado. Contate o administrador.")
                return redirect(url_for('auth.login'))
            
            login_user(user)

            # 1. VERIFICAÇÃO DE PRIMEIRO ACESSO
            if user.forcar_troca_senha:
                flash("Por segurança, você deve alterar sua senha inicial.")
                return redirect(url_for('auth.trocar_senha_obrigatoria'))
            
            # 2. REDIRECIONAMENTO INTELIGENTE (DINÂMICO PARA QUALQUER COLABORADOR)
            # Utiliza a lógica de prioridade de permissões definida no Usuario.get_home_url()
            return redirect(url_for(user.get_home_url()))
        
        flash("E-mail ou senha invalidos.")
    return render_template('auth/login.html')

@auth_bp.route('/trocar-senha-obrigatoria', methods=['GET', 'POST'])
@login_required
@limiter.limit("5 per minute")
def trocar_senha_obrigatoria():
    """Rota para forçar a troca de senha no primeiro login"""
    # Se o usuário já resolveu a pendência, redireciona para sua página inicial permitida
    if not current_user.forcar_troca_senha:
        return redirect(url_for(current_user.get_home_url()))

    if request.method == 'POST':
        nova_senha = request.form.get('nova_senha')
        confirmacao = request.form.get('confirmacao')

        if not nova_senha or len(nova_senha) < 8:
            flash("A nova senha deve ter no minimo 8 caracteres.")
            return redirect(url_for('auth.trocar_senha_obrigatoria'))

        if nova_senha != confirmacao:
            flash("As senhas digitadas não coincidem!")
            return redirect(url_for('auth.trocar_senha_obrigatoria'))

        # Atualiza a senha e remove a flag de bloqueio
        current_user.senha_hash = generate_password_hash(nova_senha)
        current_user.forcar_troca_senha = False
        db.session.commit()

        flash("Senha atualizada com sucesso! Bem-vindo ao sistema.")
        
        # Redireciona após a troca bem-sucedida para a página inicial permitida conforme permissões
        return redirect(url_for(current_user.get_home_url()))

    return render_template('auth/alterar_senha.html')

@auth_bp.route('/logout')
@login_required
def logout():
    """Finaliza a sessão do usuário"""
    logout_user()
    return redirect(url_for('auth.login'))