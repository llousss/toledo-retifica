from flask import Blueprint, render_template, request, redirect, url_for, flash
from app.models import Funcionario, db
from flask_login import login_required
from app.utils.decorators import permission_required
from app.utils.helpers import registrar_log, limpar_moeda_segura
from datetime import datetime, date

rh_bp = Blueprint('rh', __name__)



@rh_bp.route('/')
@login_required
@permission_required('rh')
def listar():
    """Lista todos os funcionários cadastrados"""
    funcionarios = Funcionario.query.order_by(Funcionario.nome.asc()).all()
    # Captura a data atual para preenchimento automático no formulário de novo cadastro
    hoje = date.today() 
    return render_template('rh/funcionarios.html', funcionarios=funcionarios, hoje=hoje)

@rh_bp.route('/novo', methods=['POST'])
@login_required
@permission_required('rh')
def novo():
    """Cadastra um novo funcionário com validação de campos obrigatórios"""
    try:
        # Captura de dados
        nome = request.form.get('nome')
        pix = request.form.get('pix')
        data_adm_raw = request.form.get('data_admissao')
        cargo = request.form.get('cargo')
        salario_raw = request.form.get('salario_base')

        # VALIDAÇÃO DE CAMPOS OBRIGATÓRIOS (BACKEND)
        salario = limpar_moeda_segura(salario_raw)
        if not all([nome, pix, data_adm_raw, cargo, salario_raw]) or salario <= 0:
            flash("Erro: Nome, Pix, Data de Admissão, Cargo e Salário são obrigatórios!", "danger")
            return redirect(url_for('rh.listar'))

        data_adm = datetime.strptime(data_adm_raw, '%Y-%m-%d').date()

        novo_f = Funcionario(
            nome=nome.upper(),
            cpf_cnpj=request.form.get('cpf_cnpj'),
            pix=pix,
            cep=request.form.get('cep'),
            endereco=request.form.get('endereco', '').upper(),
            numero=request.form.get('numero'),
            contato_urgencia=request.form.get('contato_urgencia', '').upper(),
            contato_urgencia_2=request.form.get('contato_urgencia_2', '').upper(),
            data_admissao=data_adm,
            cargo=cargo.upper(),
            salario_base=salario,
            ativo=True
        )
        
        db.session.add(novo_f)
        db.session.commit()
        
        registrar_log('funcionarios', novo_f.id, 'INSERT', f"Cadastrou funcionário: {novo_f.nome}")
        flash(f"Funcionário {novo_f.nome} cadastrado com sucesso!")
        
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao cadastrar funcionário: {str(e)}", "danger")
    
    return redirect(url_for('rh.listar'))

@rh_bp.route('/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('rh')
def editar(id):
    """Atualiza os dados de um funcionário com validação de campos obrigatórios"""
    f = Funcionario.query.get_or_404(id)
    try:
        nome = request.form.get('nome')
        pix = request.form.get('pix')
        data_adm_raw = request.form.get('data_admissao')
        cargo = request.form.get('cargo')
        salario_raw = request.form.get('salario_base')

        # VALIDAÇÃO DE CAMPOS OBRIGATÓRIOS (BACKEND)
        salario = limpar_moeda_segura(salario_raw)
        if not all([nome, pix, data_adm_raw, cargo, salario_raw]) or salario <= 0:
            flash("Erro: Nome, Pix, Data de Admissão, Cargo e Salário são obrigatórios!", "danger")
            return redirect(url_for('rh.listar'))

        # Atualização dos campos principais
        f.nome = nome.upper()
        f.pix = pix
        f.data_admissao = datetime.strptime(data_adm_raw, '%Y-%m-%d').date()
        f.cargo = cargo.upper()
        f.salario_base = salario

        # Atualização dos campos complementares
        f.cpf_cnpj = request.form.get('cpf_cnpj')
        f.cep = request.form.get('cep')
        f.endereco = request.form.get('endereco', '').upper()
        f.numero = request.form.get('numero')
        f.contato_urgencia = request.form.get('contato_urgencia', '').upper()
        f.contato_urgencia_2 = request.form.get('contato_urgencia_2', '').upper()
        
        db.session.commit()
        registrar_log('funcionarios', f.id, 'UPDATE', f"Atualizou dados de: {f.nome}")
        flash("Dados atualizados com sucesso!")
        
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao atualizar: {str(e)}", "danger")
        
    return redirect(url_for('rh.listar'))

@rh_bp.route('/alternar_status/<int:id>', methods=['POST'])
@login_required
@permission_required('rh')
def alternar_status(id):
    """Ativa ou desativa um funcionário"""
    f = Funcionario.query.get_or_404(id)
    f.ativo = not f.ativo
    status_nome = "ATIVADO" if f.ativo else "DESATIVADO"
    db.session.commit()
    registrar_log('funcionarios', id, 'UPDATE', f"Alterou status para {status_nome}: {f.nome}")
    flash(f"Funcionário {f.nome} foi {status_nome} com sucesso!")
    return redirect(url_for('rh.listar'))

@rh_bp.route('/excluir/<int:id>', methods=['POST'])
@login_required
@permission_required('rh')
def excluir(id):
    """Remove um funcionário (verificando restrições de banco)"""
    f = Funcionario.query.get_or_404(id)
    nome_aux = f.nome
    try:
        db.session.delete(f)
        db.session.commit()
        registrar_log('funcionarios', id, 'DELETE', f"Removeu funcionário: {nome_aux}")
        flash("Funcionário removido do sistema.")
    except Exception:
        db.session.rollback()
        # Caso haja registros na folha de pagamento ou OS, desativamos em vez de excluir por integridade referencial
        f.ativo = False
        db.session.commit()
        flash("O funcionário possui históricos vinculados e foi apenas DESATIVADO.", "warning")
        
    return redirect(url_for('rh.listar'))