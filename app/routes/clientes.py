from app.utils.cadastro_cliente import (CAMPOS, pendencias_cadastro, normalizar_cadastro, validar_dados, resumo_cliente)
from app.utils.duplicidade import verificar_duplicidade
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from app.models import Cliente, Veiculo, db
from flask_login import login_required, current_user
from app.utils.decorators import permission_required 
from app.utils.helpers import registrar_log
from sqlalchemy import or_
from datetime import datetime, date

clientes_bp = Blueprint('clientes', __name__) 

def limpar_mascara(valor, apenas_numeros=True):
    """Remove caracteres especiais das máscaras de entrada."""
    if not valor:
        return valor
    if apenas_numeros:
        return "".join(filter(str.isdigit, valor))
    return "".join(filter(str.isalnum, valor))

verificar_pendencias_cadastro = pendencias_cadastro

@clientes_bp.route('/')
@permission_required('clientes')
def listar():
    """Lista todos os clientes cadastrados aplicando filtros via GET."""
    # Captura os parâmetros de busca da URL
    filtro_tipo = request.args.get('tipo', '')
    filtro_status = request.args.get('status', '')
    filtro_id = request.args.get('cliente_id', '')
    
    # Filtros textuais das colunas
    filtro_nome = request.args.get('nome', '')
    filtro_doc = request.args.get('doc', '')
    filtro_tel = request.args.get('tel', '')
    filtro_cidade = request.args.get('cidade', '')

    query = Cliente.query

    # Aplicação dinâmica dos filtros
    if filtro_id and filtro_id.strip():
        id_limpo = filtro_id.replace('#', '').strip()
        if id_limpo.isdigit():
            query = query.filter(Cliente.id == int(id_limpo))
            
    if filtro_tipo:
        query = query.filter(Cliente.tipo_pessoa == filtro_tipo)
        
    if filtro_status == 'Ativo':
        query = query.filter(Cliente.ativo == True)
    elif filtro_status == 'Inativo':
        query = query.filter(Cliente.ativo == False)

    if filtro_nome and filtro_nome.strip():
        termo_nome = f"%{filtro_nome.strip()}%"
        query = query.filter(or_(
            Cliente.nome.ilike(termo_nome),
            Cliente.nome_fantasia.ilike(termo_nome)
        ))
        
    if filtro_doc and filtro_doc.strip():
        query = query.filter(Cliente.rg_cnpj.ilike(f"%{filtro_doc}%"))
        
    if filtro_tel and filtro_tel.strip():
        query = query.filter(Cliente.celular.ilike(f"%{filtro_tel}%"))
        
    if filtro_cidade and filtro_cidade.strip():
        query = query.filter(Cliente.cidade.ilike(f"%{filtro_cidade}%"))

    # Execução da query
    lista_do_banco = query.order_by(Cliente.nome.asc()).all()
    
    # Empacota os filtros para enviar de volta à view (para preencher os campos)
    filtros_ativos = {
        'tipo': filtro_tipo,
        'status': filtro_status,
        'cliente_id': filtro_id,
        'nome': filtro_nome,
        'doc': filtro_doc,
        'tel': filtro_tel,
        'cidade': filtro_cidade
    }

    return render_template('clientes/lista.html', clientes=lista_do_banco, filtros=filtros_ativos)

@clientes_bp.route('/novo', methods=['GET', 'POST'])
@permission_required('clientes')
@verificar_duplicidade('clientes')
def novo():
    if request.method == 'POST':
        dados = normalizar_cadastro(request.form)
        try:
            validar_dados(dados)
        except ValueError as erro:
            flash(str(erro), 'danger')
            return render_template('clientes/formulario.html', cliente=None), 400
        novo_cli = Cliente(**dados, ativo=bool(request.form.get('ativo')))
        try:
            db.session.add(novo_cli)
            db.session.commit()
            registrar_log('clientes', novo_cli.id, 'INSERT', f"Cadastrou cliente: {novo_cli.nome}")
            flash("Cliente cadastrado com sucesso!")
            return redirect(url_for('clientes.listar'))
        except Exception as e:
            db.session.rollback()
            flash(f"Erro ao salvar no banco de dados: {str(e)}")

    return render_template('clientes/formulario.html', cliente=None)

@clientes_bp.route('/editar/<int:id>', methods=['GET', 'POST'])
@permission_required('clientes')
def editar(id):
    cliente = Cliente.query.get_or_404(id)
    if request.method == 'POST':
        dados = normalizar_cadastro(request.form)
        try:
            validar_dados(dados)
        except ValueError as erro:
            flash(str(erro), 'danger')
            return render_template('clientes/formulario.html', cliente=cliente), 400
        for campo, valor in dados.items():
            setattr(cliente, campo, valor)
        cliente.ativo = bool(request.form.get('ativo'))
        try:
            db.session.commit()
            registrar_log('clientes', id, 'UPDATE', f"Editou cliente: {cliente.nome}")
            flash("Dados do cliente atualizados!")
            return redirect(url_for('clientes.listar'))
        except Exception as e:
            db.session.rollback()
            flash(f"Erro ao atualizar: {str(e)}")
    
    return render_template('clientes/formulario.html', cliente=cliente)

@clientes_bp.route('/excluir/<int:id>', methods=['POST'])
@permission_required('clientes')
def excluir(id):
    cliente = Cliente.query.get_or_404(id)
    nome_removido = cliente.nome
    try:
        db.session.delete(cliente)
        db.session.commit()
        registrar_log('clientes', id, 'DELETE', f"Excluiu cliente: {nome_removido}")
        flash(f"Cliente {nome_removido} removido com sucesso.")
    except Exception:
        db.session.rollback()
        flash(f"Erro: O cliente {nome_removido} possui movimentações e não pode ser excluído.")
        
    return redirect(url_for('clientes.listar'))

# --- APIs DE BUSCA ---

@clientes_bp.route('/api/buscar')
@permission_required(('clientes', 'os'))
def buscar_api():
    """Busca dinâmica. Aceita 'id' para código exato ou 'q' para nome/documento."""
    id_busca = request.args.get('id', '').strip()
    termo = request.args.get('q', '').strip()
    incluir_inativos = request.args.get('incluir_inativos', 'false').lower() == 'true'
    
    query = Cliente.query
    if id_busca and id_busca.isdigit():
        query = query.filter(Cliente.id == int(id_busca))
    elif termo:
        query = query.filter(or_(
            Cliente.nome.ilike(f'%{termo}%'),
            Cliente.nome_fantasia.ilike(f'%{termo}%'),
            Cliente.rg_cnpj.ilike(f'%{termo}%')
        ))
    else:
        return jsonify([])

    if not incluir_inativos:
        query = query.filter(Cliente.ativo == True)
    
    clientes = query.order_by(Cliente.nome.asc()).limit(15).all()
    
    return jsonify([resumo_cliente(c) for c in clientes])

@clientes_bp.route('/api/get/<int:id>')
@permission_required(('clientes', 'os'))
def get_cliente_by_id(id):
    cliente = db.session.get(Cliente, id)
    if not cliente:
        return jsonify(erro='Cliente não encontrado'), 404
    veiculo = Veiculo.query.filter_by(cliente_id=id).order_by(Veiculo.id.desc()).first()
    return jsonify(**resumo_cliente(cliente), veiculo_modelo='',
                   veiculo_placa=veiculo.placa if veiculo else '')

@clientes_bp.route('/api/completar/<int:id>', methods=['GET', 'POST'])
@permission_required('clientes')
def completar_cadastro(id):
    cliente = Cliente.query.get_or_404(id)
    if request.method == 'GET':
        return jsonify({campo: getattr(cliente, campo) for campo in CAMPOS})
    try:
        dados = normalizar_cadastro(request.get_json() or {})
        validar_dados(dados)
        for campo, valor in dados.items():
            setattr(cliente, campo, valor)
        db.session.commit()
        registrar_log('clientes', id, 'UPDATE', f'Completou cadastro: {cliente.nome}')
        return jsonify(success=True, **resumo_cliente(cliente))
    except ValueError as erro:
        db.session.rollback()
        return jsonify(success=False, message=str(erro)), 400
    except Exception:
        db.session.rollback()
        return jsonify(success=False, message='Não foi possível salvar o cadastro.'), 400

# --- NOVA ROTA: CADASTRO RÁPIDO VIA AJAX ---
@clientes_bp.route('/api/cadastrar_rapido', methods=['POST'])
@permission_required('clientes')
@verificar_duplicidade('clientes')
def cadastrar_rapido():
    try:
        entrada = request.get_json() or {}
        dados = normalizar_cadastro(entrada)
        validar_dados(dados, completo=False)
        ativo = entrada.get('ativo')
        novo_cli = Cliente(**dados, ativo=True if ativo is None else bool(ativo))
        db.session.add(novo_cli)
        db.session.commit()
        
        registrar_log('clientes', novo_cli.id, 'INSERT', f"Cadastro Rápido (AJAX): {novo_cli.nome}")
        
        return jsonify(success=True, **resumo_cliente(novo_cli))
    except Exception as e:
        db.session.rollback()
        return jsonify({'success': False, 'message': str(e)}), 400

# --- MÓDULO DE FEEDBACK DE CLIENTES ---

@clientes_bp.route('/feedback')
@permission_required('feedback_clientes')
def feedback():
    hoje = datetime.now().date()
    # Pega todos os clientes ativos com suas OS
    clientes = Cliente.query.filter_by(ativo=True).options(db.joinedload(Cliente.lista_ordens)).all()
    
    pos_venda = []
    inativos = []
    contatados = []
    
    for c in clientes:
        if not c.lista_ordens:
            continue
            
        # Pega a OS mais recente
        ultima_os = max(c.lista_ordens, key=lambda os: os.data_emissao.date() if os.data_emissao else date.min)
        data_base = ultima_os.data_saida_veiculo or (ultima_os.data_emissao.date() if ultima_os.data_emissao else date.today())
        
        dias_desde_os = (hoje - data_base).days
        
        # 1. Primeira vez na lista: Pós-venda (+15 dias)
        if c.quantidade_contatos_sem_os == 0:
            if ultima_os.status == 'Finalizada' and dias_desde_os >= 15:
                pos_venda.append({'cliente': c, 'ultima_os': ultima_os, 'dias': dias_desde_os, 'tentativa': 1})
                
        # 2. Já contatado 1 vez. Reaparece após 30 dias do último contato.
        elif c.quantidade_contatos_sem_os == 1:
            if c.data_ultimo_contato:
                dias_desde_contato = (hoje - c.data_ultimo_contato).days
                if dias_desde_contato >= 30:
                    pos_venda.append({'cliente': c, 'ultima_os': ultima_os, 'dias': dias_desde_contato, 'tentativa': 2})
                else:
                    contatados.append({'cliente': c, 'ultima_os': ultima_os, 'dias_restantes': 30 - dias_desde_contato, 'tentativa': 1})
                    
        # 3. Já contatado 2 ou mais vezes. Aguarda 60 dias do último contato para inativação.
        else:
            if c.data_ultimo_contato:
                dias_desde_contato = (hoje - c.data_ultimo_contato).days
                if dias_desde_contato >= 60:
                    inativos.append({'cliente': c, 'ultima_os': ultima_os, 'dias': dias_desde_contato})
                else:
                    contatados.append({'cliente': c, 'ultima_os': ultima_os, 'dias_restantes': 60 - dias_desde_contato, 'tentativa': 2})
                    
    return render_template('clientes/feedback.html', pos_venda=pos_venda, inativos=inativos, contatados=contatados)

@clientes_bp.route('/feedback/contatar/<int:id>', methods=['POST'])
@permission_required('feedback_clientes')
def registrar_contato(id):
    c = Cliente.query.get_or_404(id)
    c.data_ultimo_contato = datetime.now().date()
    c.quantidade_contatos_sem_os += 1
    db.session.commit()
    registrar_log('clientes', id, 'UPDATE', f"Feedback registrado. Tentativa: {c.quantidade_contatos_sem_os}")
    flash(f"Contato registrado para o cliente {c.nome}. O cliente saiu da lista atual.", "success")
    return redirect(url_for('clientes.feedback'))

@clientes_bp.route('/feedback/inativar/<int:id>', methods=['POST'])
@permission_required('feedback_clientes')
def inativar_feedback(id):
    c = Cliente.query.get_or_404(id)
    c.ativo = False
    db.session.commit()
    registrar_log('clientes', id, 'UPDATE', "Cliente inativado por falta de retorno após duas tentativas de feedback.")
    flash(f"O cliente {c.nome} foi inativado com sucesso.", "success")
    return redirect(url_for('clientes.feedback'))
