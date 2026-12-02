from flask import Blueprint, render_template, request, redirect, url_for, flash
from app.models import Combustiveis, Veiculo, db
from flask_login import login_required, current_user
from app.utils.decorators import permission_required
from app.utils.helpers import registrar_log, limpar_moeda_segura
from datetime import datetime
from sqlalchemy import extract

combustiveis_bp = Blueprint('combustiveis', __name__)



@combustiveis_bp.route('/')
@login_required
@permission_required('combustiveis')
def listar():
    # CORREÇÃO: Filtra apenas veículos da frota interna (onde cliente_id é NULL)
    # Isso impede que placas de clientes vindas da OS apareçam como abas
    veiculos = Veiculo.query.filter(Veiculo.cliente_id == None).order_by(Veiculo.placa.asc()).all()
    
    # Captura o ID da aba que deve ficar ativa (se houver uma atualização)
    aba_id = request.args.get('aba_id', type=int)
    
    # Lógica de Filtros (Mês/Ano)
    hoje = datetime.now()
    mes_sel = request.args.get('mes', hoje.month, type=int)
    ano_sel = request.args.get('ano', hoje.year, type=int)

    query = Combustiveis.query

    if mes_sel > 0:
        query = query.filter(extract('month', Combustiveis.data) == mes_sel)
    if ano_sel > 0:
        query = query.filter(extract('year', Combustiveis.data) == ano_sel)

    registros = query.order_by(Combustiveis.data.desc()).all()
    
    # Cálculos de Totais Mensais/Período
    total_combustivel = sum(r.valor_total or 0 for r in registros)
    total_pedagio = sum(r.pedagio or 0 for r in registros)

    hoje_iso = hoje.date().isoformat()
    
    return render_template('combustiveis/lista.html', 
                           veiculos=veiculos, 
                           registros=registros, 
                           hoje_iso=hoje_iso,
                           mes_sel=mes_sel,
                           ano_sel=ano_sel,
                           total_combustivel=total_combustivel,
                           total_pedagio=total_pedagio,
                           hoje=hoje,
                           aba_id=aba_id)

@combustiveis_bp.route('/novo', methods=['POST'])
@login_required
@permission_required('combustiveis')
def novo():
    v_id = request.form.get('veiculo_id')
    
    # --- INÍCIO DA CORREÇÃO DE FILTROS ---
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    # --- FIM DA CORREÇÃO ---

    try:
        novo_reg = Combustiveis(
            data=datetime.strptime(request.form.get('data'), '%Y-%m-%d').date(),
            veiculo_id=v_id,
            valor_total=limpar_moeda_segura(request.form.get('valor_total')),
            pedagio=limpar_moeda_segura(request.form.get('pedagio'))
        )
        db.session.add(novo_reg)
        db.session.commit()
        
        registrar_log('combustiveis', novo_reg.id, 'INSERT', f"Registrou gasto para veículo ID: {v_id}")
        flash("Registro salvo com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao salvar: {str(e)}", "danger")
    
    # Repassa os filtros de volta na URL
    return redirect(url_for('combustiveis.listar', aba_id=v_id, mes=f_mes, ano=f_ano))

@combustiveis_bp.route('/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('combustiveis')
def editar(id):
    reg = Combustiveis.query.get_or_404(id)
    v_id = request.form.get('veiculo_id')
    
    # --- INÍCIO DA CORREÇÃO DE FILTROS ---
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    # --- FIM DA CORREÇÃO ---

    try:
        reg.data = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        reg.veiculo_id = v_id
        reg.valor_total = limpar_moeda_segura(request.form.get('valor_total'))
        reg.pedagio = limpar_moeda_segura(request.form.get('pedagio'))
        
        db.session.commit()
        registrar_log('combustiveis', reg.id, 'UPDATE', f"Alterou registro de combustível/pedágio")
        flash("Registro atualizado com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao atualizar: {str(e)}", "danger")
    
    # Repassa os filtros de volta na URL
    return redirect(url_for('combustiveis.listar', aba_id=v_id, mes=f_mes, ano=f_ano))

@combustiveis_bp.route('/excluir/<int:id>', methods=['POST'])
@login_required
@permission_required('combustiveis')
def excluir(id):
    reg = Combustiveis.query.get_or_404(id)
    v_id = reg.veiculo_id
    
    # --- INÍCIO DA CORREÇÃO DE FILTROS (Vem via GET do botão HTML) ---
    f_mes = request.form.get('mes')
    f_ano = request.form.get('ano')
    # --- FIM DA CORREÇÃO ---

    try:
        db.session.delete(reg)
        db.session.commit()
        registrar_log('combustiveis', id, 'DELETE', "Removeu registro de combustível/pedágio")
        flash("Registro removido.", "success")
    except Exception as e:
        db.session.rollback()
        flash("Erro ao excluir registro.", "danger")
        
    # Repassa os filtros de volta na URL
    return redirect(url_for('combustiveis.listar', aba_id=v_id, mes=f_mes, ano=f_ano))

# --- ROTAS DE GESTÃO DE VEÍCULOS (FROTA INTERNA) ---

@combustiveis_bp.route('/veiculo/novo', methods=['POST'])
@login_required
@permission_required('combustiveis')
def novo_veiculo():
    try:
        placa = (request.form.get('placa') or '').upper().strip()
        modelo = (request.form.get('modelo') or '').upper().strip()
        if not placa or not modelo:
            flash("Placa e modelo sao obrigatorios.", "danger")
            return redirect(url_for('combustiveis.listar'))
        # cliente_id não é definido, permanecendo nulo (frota própria)
        novo_v = Veiculo(placa=placa, modelo=modelo)
        db.session.add(novo_v)
        db.session.commit()
        flash("Veículo da frota cadastrado!", "success")
    except Exception as e:
        db.session.rollback()
        flash("Erro ao cadastrar veiculo.", "danger")
    return redirect(url_for('combustiveis.listar'))

@combustiveis_bp.route('/veiculo/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('combustiveis')
def editar_veiculo(id):
    v = Veiculo.query.get_or_404(id)
    try:
        placa = (request.form.get('placa') or '').upper().strip()
        modelo = (request.form.get('modelo') or '').upper().strip()
        if not placa or not modelo:
            flash("Placa e modelo sao obrigatorios.", "danger")
            return redirect(url_for('combustiveis.listar'))
        
        v.placa = placa
        v.modelo = modelo
        db.session.commit()
        flash("Veículo da frota atualizado!", "success")
    except Exception as e:
        db.session.rollback()
        flash("Erro ao atualizar veiculo.", "danger")
    return redirect(url_for('combustiveis.listar'))

@combustiveis_bp.route('/veiculo/excluir/<int:id>', methods=['POST'])
@login_required
@permission_required('combustiveis')
def excluir_veiculo(id):
    v = Veiculo.query.get_or_404(id)
    try:
        db.session.delete(v)
        db.session.commit()
        flash("Veículo removido da frota!", "success")
    except Exception:
        db.session.rollback()
        flash("Erro ao remover (pode haver registros de gastos vinculados).", "danger")
    return redirect(url_for('combustiveis.listar'))