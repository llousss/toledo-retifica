from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from app.models import (
    LogSistema, OrdensServico, ContasPagar, Recebiveis, 
    CompraCartao, Combustiveis, Usuario, Role, 
    Modulo, ProdutoServico, Funcionario, FechamentoOS, db
)
from app.utils.decorators import admin_required
from app.utils.financeiro_consolidado import somar
from app.utils.folha_mensal import resumo_folha_mes
from datetime import date, timedelta
from sqlalchemy import func, extract, or_
from flask_login import login_required, current_user
from app.utils.helpers import registrar_log
from werkzeug.security import generate_password_hash

admin_bp = Blueprint('admin', __name__)

@admin_bp.route('/dashboard')
@admin_required
def dashboard():
    hoje = date.today()
    
    # --- PARÂMETROS DE PAGINAÇÃO E BUSCA ---
    page = request.args.get('page', 1, type=int)
    per_page = request.args.get('per_page', 10, type=int)
    search_query = request.args.get('q', '').strip()
    data_inicio_log = request.args.get('data_inicio_log')
    data_fim_log = request.args.get('data_fim_log')

    # --- LÓGICA DA AUDITORIA (LOGS) COM FILTRO E PAGINAÇÃO ---
    query_logs = LogSistema.query.join(Usuario, LogSistema.usuario_id == Usuario.id, isouter=True)

    if search_query:
        query_logs = query_logs.filter(
            or_(
                LogSistema.descricao.ilike(f'%{search_query}%'),
                LogSistema.tabela_afetada.ilike(f'%{search_query}%'),
                Usuario.nome.ilike(f'%{search_query}%')
            )
        )

    from datetime import datetime
    if data_inicio_log:
        try:
            dt_inicio = datetime.strptime(data_inicio_log, '%Y-%m-%d')
            query_logs = query_logs.filter(LogSistema.data_hora >= dt_inicio)
        except ValueError:
            pass

    if data_fim_log:
        try:
            dt_fim = datetime.strptime(data_fim_log, '%Y-%m-%d')
            dt_fim = dt_fim.replace(hour=23, minute=59, second=59)
            query_logs = query_logs.filter(LogSistema.data_hora <= dt_fim)
        except ValueError:
            pass

    logs_paginados = query_logs.order_by(LogSistema.data_hora.desc()).paginate(
        page=page, per_page=per_page, max_per_page=100, error_out=False
    )

    labels_acao = { 
        'INSERT': 'Inseriu', 
        'UPDATE': 'Editou', 
        'DELETE': 'Excluiu', 
        'CANCEL': 'Cancelou', 
        'STATUS': 'Finalizou' 
    }
    
    labels_modulo = {
        'ordens_servico': 'Ordem de Serviço', 
        'contas_pagar': 'Contas a Pagar',
        'recebiveis': 'Recebíveis', 
        'compras_cartao': 'Cartão de Crédito',
        'combustiveis': 'Combustíveis', 
        'usuarios': 'Usuários/Permissões',
        'clientes': 'Cliente', 
        'veiculos': 'Veículo', 
        'produtos_servicos': 'Catálogo (Peças/Serviços)',
        'movimentacoes_estoque': 'Movimentação de Estoque',
        'funcionarios': 'RH (Funcionários)',
        'folha_pagamento': 'RH (Folha/Pagamentos)',
        'relatorios': 'Relatórios Internos',
        'fechamento_os': 'Documentação (OS/NF/Boleto)'
    }

    # --- PARÂMETROS DO FLUXO DE CAIXA ---
    fluxo_periodo = request.args.get('fluxo_periodo', 'mensal')
    if fluxo_periodo not in ('mensal', 'anual'):
        fluxo_periodo = 'mensal'

    # --- MÉTRICAS DO DASHBOARD ---
    os_hoje_count = OrdensServico.query.filter(func.date(OrdensServico.data_emissao) == hoje).count()
    faturamento_fechamentos_hoje = db.session.query(func.sum(OrdensServico.valor_geral)).join(FechamentoOS).filter(
        OrdensServico.status == 'Finalizada',
        FechamentoOS.data_referencia == hoje
    ).scalar() or 0
    
    import calendar
    
    query_contas = ContasPagar.query.filter(ContasPagar.status.in_(['Pendente', 'Boleto Pendente']))
    query_contas_valor = db.session.query(func.sum(ContasPagar.valor)).filter(ContasPagar.status.in_(['Pendente', 'Boleto Pendente']))
    
    query_rec = Recebiveis.query.filter(Recebiveis.status.in_(['Pendente', 'Boleto Pendente']))
    query_rec_valor = db.session.query(func.sum(Recebiveis.valor)).filter(Recebiveis.status.in_(['Pendente', 'Boleto Pendente']))

    if fluxo_periodo == 'mensal':
        primeiro_dia_mes_fluxo = hoje.replace(day=1)
        ultimo_dia_mes_fluxo = hoje.replace(day=calendar.monthrange(hoje.year, hoje.month)[1])
        
        query_contas = query_contas.filter(ContasPagar.data_vencimento >= primeiro_dia_mes_fluxo, ContasPagar.data_vencimento <= ultimo_dia_mes_fluxo)
        query_contas_valor = query_contas_valor.filter(ContasPagar.data_vencimento >= primeiro_dia_mes_fluxo, ContasPagar.data_vencimento <= ultimo_dia_mes_fluxo)
        
        query_rec = query_rec.filter(Recebiveis.data_vencimento >= primeiro_dia_mes_fluxo, Recebiveis.data_vencimento <= ultimo_dia_mes_fluxo)
        query_rec_valor = query_rec_valor.filter(Recebiveis.data_vencimento >= primeiro_dia_mes_fluxo, Recebiveis.data_vencimento <= ultimo_dia_mes_fluxo)
        
    elif fluxo_periodo == 'anual':
        primeiro_dia_ano = hoje.replace(month=1, day=1)
        ultimo_dia_ano = hoje.replace(month=12, day=31)
        
        query_contas = query_contas.filter(ContasPagar.data_vencimento >= primeiro_dia_ano, ContasPagar.data_vencimento <= ultimo_dia_ano)
        query_contas_valor = query_contas_valor.filter(ContasPagar.data_vencimento >= primeiro_dia_ano, ContasPagar.data_vencimento <= ultimo_dia_ano)
        
        query_rec = query_rec.filter(Recebiveis.data_vencimento >= primeiro_dia_ano, Recebiveis.data_vencimento <= ultimo_dia_ano)
        query_rec_valor = query_rec_valor.filter(Recebiveis.data_vencimento >= primeiro_dia_ano, Recebiveis.data_vencimento <= ultimo_dia_ano)

    contas_pendentes = query_contas.count()
    valor_a_pagar = query_contas_valor.scalar() or 0
    
    # --- CONTAS DA SEMANA (Sábado a Sexta) ---
    days_since_saturday = (hoje.weekday() - 5) % 7
    data_inicio_semana = hoje - timedelta(days=days_since_saturday)
    data_fim_semana = data_inicio_semana + timedelta(days=6)
    
    contas_urgentes = ContasPagar.query.filter(
        ContasPagar.status.in_(['Pendente', 'Boleto Pendente']),
        ContasPagar.data_vencimento >= data_inicio_semana,
        ContasPagar.data_vencimento <= data_fim_semana
    ).order_by(ContasPagar.data_vencimento.asc()).all()
    
    receber_pendente_count = query_rec.count()
    valor_a_receber = query_rec_valor.scalar() or 0
    
    # Cada parcela é uma linha com a data do seu mês: soma o valor da parcela, não o da compra inteira
    total_cartao_hoje = somar(c.valor_parcela for c in CompraCartao.query.filter(func.date(CompraCartao.data_compra) == hoje).all())
    
    estoque_alerta_count = ProdutoServico.query.filter(
        ProdutoServico.tipo == 'peca', 
        ProdutoServico.quantidade_atual <= ProdutoServico.estoque_minimo
    ).count()
    
    valor_total_estoque = db.session.query(
        func.sum(ProdutoServico.valor_unitario * ProdutoServico.quantidade_atual)
    ).filter(ProdutoServico.tipo == 'peca').scalar() or 0

    primeiro_dia_mes = hoje.replace(day=1)
    gastos_combustivel_mes = db.session.query(
        func.sum(Combustiveis.valor_total + Combustiveis.pedagio)
    ).filter(Combustiveis.data >= primeiro_dia_mes).scalar() or 0

    funcionarios_ativos = Funcionario.query.filter_by(ativo=True).count()
    # Soma dos "Subtotais do Funcionário" da Folha de Pagamento na competência do mês
    folha_mes = resumo_folha_mes(hoje.year, hoje.month)

    return render_template(
        'admin/dashboard.html', 
        logs=logs_paginados,
        os_hoje_count=os_hoje_count, 
        faturamento_fechamentos_hoje=faturamento_fechamentos_hoje,
        contas_pendentes=contas_pendentes, 
        valor_a_pagar=valor_a_pagar, 
        contas_urgentes=contas_urgentes,
        total_urgente=len(contas_urgentes), 
        receber_pendente_count=receber_pendente_count,
        valor_a_receber=valor_a_receber, 
        total_cartao_hoje=total_cartao_hoje, 
        estoque_alerta_count=estoque_alerta_count,
        valor_total_estoque=valor_total_estoque,
        gastos_combustivel_mes=gastos_combustivel_mes,
        funcionarios_ativos=funcionarios_ativos,
        valor_folha_mensal=folha_mes['total'],
        folha_por_quinzena=folha_mes['por_quinzena'],
        labels_acao=labels_acao, 
        labels_modulo=labels_modulo, 
        hoje=hoje,
        data_inicio_semana=data_inicio_semana,
        data_fim_semana=data_fim_semana,
        search_query=search_query,
        per_page=per_page,
        fluxo_periodo=fluxo_periodo,
        data_inicio_log=data_inicio_log or '',
        data_fim_log=data_fim_log or ''
    )

# --- GERENCIAMENTO DE MÓDULOS E PERMISSÕES ---

@admin_bp.route('/config/permissoes')
@admin_required
def gerenciar_permissoes():
    modulos = Modulo.query.order_by(Modulo.nome).all()
    return render_template('admin/permissoes.html', modulos=modulos)

@admin_bp.route('/config/modulo/novo', methods=['POST'])
@admin_required
def novo_modulo():
    nome = (request.form.get('nome') or '').strip()
    chave = (request.form.get('chave') or '').lower().strip()
    if not nome or not chave:
        flash("Nome e chave do modulo sao obrigatorios.", "warning")
        return redirect(url_for('admin.gerenciar_permissoes'))
    try:
        if not Modulo.query.filter_by(chave=chave).first():
            db.session.add(Modulo(nome=nome, chave=chave))
            db.session.commit()
            flash(f"Módulo '{nome}' cadastrado!")
        else:
            flash(f"Erro: A chave '{chave}' já existe.", "warning")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao salvar módulo: {e}")
    return redirect(url_for('admin.gerenciar_permissoes'))

# --- GESTÃO DE USUÁRIOS E ACESSOS DIRETOS ---

@admin_bp.route('/usuarios')
@admin_required
def listar_usuarios():
    # Captura o parâmetro de busca enviado pelo formulário (GET)
    busca = request.args.get('busca', '').strip()
    
    query = Usuario.query
    
    if busca:
        # Permite buscar por Nome, Email ou ID de forma simultânea e inteligente
        filtros = [Usuario.nome.ilike(f'%{busca}%'), Usuario.email.ilike(f'%{busca}%')]
        if busca.isdigit():
            filtros.append(Usuario.id == int(busca))
        
        query = query.filter(or_(*filtros))
        
    usuarios = query.order_by(Usuario.id.desc()).all()
    roles = Role.query.all()
    modulos = Modulo.query.order_by(Modulo.nome).all()
    
    # Enviamos também o 'busca_sel' para o formulário HTML lembrar o que foi digitado
    return render_template('admin/usuarios.html', usuarios=usuarios, roles=roles, modulos=modulos, busca_sel=busca)

@admin_bp.route('/usuarios/novo', methods=['POST'])
@admin_required
def novo_usuario():
    nome = request.form.get('nome')
    email = (request.form.get('email') or '').strip().lower()
    senha = request.form.get('senha')
    
    # Conversão segura para inteiro
    role_id_raw = request.form.get('role_id')
    role_id = int(role_id_raw) if role_id_raw and role_id_raw.isdigit() else None
    
    modulos_selecionados = request.form.getlist('modulos[]')

    try:
        if Usuario.query.filter_by(email=email).first():
            flash("Erro: Este e-mail já está em uso!", "danger")
            return redirect(url_for('admin.listar_usuarios'))

        novo = Usuario(
            nome=nome, email=email, role_id=role_id, ativo=True, forcar_troca_senha=True,
            senha_hash=generate_password_hash(senha)
        )
        
        if modulos_selecionados:
            novo.modulos_diretos = Modulo.query.filter(Modulo.id.in_(modulos_selecionados)).all()

        db.session.add(novo)
        db.session.commit()
        
        registrar_log('usuarios', novo.id, 'INSERT', f"Cadastrou usuário: {nome}")
        flash(f"Usuário {nome} criado com sucesso! Senha temporária definida.")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro inesperado ao criar usuário: {e}", "danger")
        
    return redirect(url_for('admin.listar_usuarios'))

@admin_bp.route('/usuarios/editar/<int:id>', methods=['POST'])
@admin_required
def editar_usuario(id):
    user = Usuario.query.get_or_404(id)
    novo_email = (request.form.get('email') or '').strip().lower()
    
    try:
        existente = Usuario.query.filter(Usuario.email == novo_email, Usuario.id != id).first()
        if existente:
            flash(f"Erro: O e-mail '{novo_email}' já está sendo usado por outro colaborador.", "danger")
            return redirect(url_for('admin.listar_usuarios'))

        user.nome = request.form.get('nome')
        user.email = novo_email
        
        # Conversão segura para inteiro
        role_id_raw = request.form.get('role_id')
        if role_id_raw and role_id_raw.isdigit():
            user.role_id = int(role_id_raw)
            
        user.ativo = True if request.form.get('ativo') == 'on' else False
        
        # Correção da varredura: Previne erro no banco se o usuário for editado e todos os módulos desmarcados
        modulos_selecionados = request.form.getlist('modulos[]')
        if modulos_selecionados:
            user.modulos_diretos = Modulo.query.filter(Modulo.id.in_(modulos_selecionados)).all()
        else:
            user.modulos_diretos = []
        
        nova_senha = request.form.get('senha')
        if nova_senha and nova_senha.strip():
            user.senha_hash = generate_password_hash(nova_senha)
            user.forcar_troca_senha = True if request.form.get('forcar_troca') else False
            if user.forcar_troca_senha:
                flash("Senha resetada! O usuário deverá trocá-la no próximo acesso.")
            else:
                flash("Senha resetada! A nova senha é definitiva.")

        db.session.commit()
        registrar_log('usuarios', id, 'UPDATE', f"Atualizou usuário: {user.nome}")
        flash("Dados e permissões atualizados com sucesso!")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao atualizar usuário: {e}", "danger")
        
    return redirect(url_for('admin.listar_usuarios'))
