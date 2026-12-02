from app.utils.duplicidade import verificar_duplicidade
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from flask_login import login_required, current_user
from app.utils.decorators import permission_required
from datetime import datetime, date
from dateutil.relativedelta import relativedelta
from sqlalchemy import func, or_
from sqlalchemy.orm import contains_eager, joinedload

# Importação consolidada dos modelos
from app.models import (
    ContasPagar, Recebiveis, Cliente, 
    Funcionario, FolhaPagamento, OrdensServico, 
    CartaoCredito, CompraCartao, OSItem, ComissaoFolha, Emprestimo, FolhaEmprestimo, db
)
from app.utils.helpers import registrar_log, limpar_moeda_segura, int_seguro
from app.utils.folha_mensal import (PRIMEIRA_QUINZENA, SEGUNDA_QUINZENA, competencia, funcionarios_da_folha,
                                     query_folha, resumo_lancamentos, subtotal_funcionario)

financeiro_bp = Blueprint('financeiro', __name__)

# --- MÓDULO DE CONTAS A PAGAR ---

@financeiro_bp.route('/contas-pagar')
@permission_required('contas_pagar')
def listar_contas():
    hoje = date.today()
    data_inicio = request.args.get('data_inicio')
    data_fim = request.args.get('data_fim')
    status_sel = request.args.get('status') 
    filial_sel = request.args.get('filial')

    if 'mes' not in request.args and 'ano' not in request.args and not data_inicio:
        mes_sel = hoje.month
        ano_sel = hoje.year
    else:
        mes_sel = request.args.get('mes', type=int)
        ano_sel = request.args.get('ano', type=int)

    query = ContasPagar.query
    
    if data_inicio and data_fim:
        query = query.filter(ContasPagar.data_vencimento.between(data_inicio, data_fim))
    else:
        if mes_sel:
            query = query.filter(func.extract('month', ContasPagar.data_vencimento) == mes_sel)
        if ano_sel:
            query = query.filter(func.extract('year', ContasPagar.data_vencimento) == ano_sel)

    if status_sel == 'pago': query = query.filter(ContasPagar.status == 'Pago')
    elif status_sel == 'vencida': query = query.filter(ContasPagar.status.in_(['Pendente', 'Boleto Pendente']), ContasPagar.data_vencimento < hoje)
    elif status_sel == 'pendente': query = query.filter(ContasPagar.status.in_(['Pendente', 'Boleto Pendente']), ContasPagar.data_vencimento >= hoje)

    if filial_sel: query = query.filter(ContasPagar.filial == filial_sel)

    contas = query.options(joinedload(ContasPagar.ordem_servico)).order_by(ContasPagar.data_vencimento.asc(), ContasPagar.status.desc()).all()
    
    # CÁLCULO DOS TOTAIS SEPARADOS (Física, Jurídica e Geral)
    total_geral = sum(c.valor for c in contas)
    total_fisica = sum(c.valor for c in contas if c.tipo_pessoa == 'Fisica')
    total_juridica = sum(c.valor for c in contas if c.tipo_pessoa == 'Juridica')
    
    return render_template('financeiro/contas_pagar.html', 
                            contas=contas, 
                            valor_total=total_geral, 
                            total_fisica=total_fisica,
                            total_juridica=total_juridica,
                            hoje=hoje, 
                            mes_sel=mes_sel, 
                            ano_sel=ano_sel, 
                            status_sel=status_sel, 
                            filial_sel=filial_sel,
                            data_inicio=data_inicio, 
                            data_fim=data_fim)

@financeiro_bp.route('/contas-pagar/nova', methods=['POST'])
@permission_required('contas_pagar')
@verificar_duplicidade('contas')
def nova_conta():
    try:
        cedente_base = request.form.get('cedente'); tipo_pgto = request.form.get('tipo_pgto')
        venc_orig = datetime.strptime(request.form.get('vencimento'), '%Y-%m-%d').date()
        v_limpo = limpar_moeda_segura(request.form.get('valor'))
        
        os_id_raw = request.form.get('os_id')
        os_id = int_seguro(os_id_raw)
        filial_form = request.form.get('filial', 'toledo')

        is_fisica = request.form.get('is_fisica') == 'on'
        tipo_pessoa = 'Fisica' if is_fisica else 'Juridica'
        observacoes = request.form.get('observacoes', '')

        is_boleto_pendente = request.form.get('is_boleto_pendente') == 'on'
        status_inicial = 'Boleto Pendente' if is_boleto_pendente else 'Pendente'

        is_gasto_fixo = request.form.get('is_gasto_fixo') == 'on'
        is_insumo = request.form.get('is_insumo') == 'on'

        programar = request.form.get('programar_conta'); tipo_rec = request.form.get('tipo_recorrencia')
        iteracoes = 12 if (programar == 'on' and tipo_rec == 'fixa') else int_seguro(request.form.get('quantidade_meses'), default=1) if programar == 'on' else 1
        
        if programar == 'on' and tipo_rec == 'parcelada' and iteracoes > 0:
            valor_inserir = v_limpo / iteracoes
        else:
            valor_inserir = v_limpo
        
        is_datas_manuais = request.form.get('is_datas_manuais') == 'on'
        datas_manuais = request.form.getlist('datas_manuais[]')
        
        import uuid
        grupo_id = uuid.uuid4().hex if iteracoes > 1 else None
        
        for i in range(iteracoes):
            if is_datas_manuais and i < len(datas_manuais) and datas_manuais[i].strip():
                venc_atual = datetime.strptime(datas_manuais[i], '%Y-%m-%d').date()
            else:
                venc_atual = venc_orig + relativedelta(months=i)
                
            ced_f = f"{cedente_base} ({i+1}/{iteracoes})" if (programar == 'on' and tipo_rec == 'parcelada') else cedente_base
            
            db.session.add(ContasPagar(
                cedente=ced_f, 
                data_vencimento=venc_atual, 
                tipo_pgto=tipo_pgto, 
                valor=valor_inserir, 
                status=status_inicial, 
                os_id=os_id,
                filial=filial_form,
                tipo_pessoa=tipo_pessoa, 
                observacoes=observacoes,
                grupo_id=grupo_id,
                is_gasto_fixo=is_gasto_fixo,
                is_insumo=is_insumo
            ))
            
        db.session.commit(); registrar_log('contas_pagar', None, 'INSERT', f"Lançou {iteracoes} conta(s): {cedente_base}"); flash("Sucesso! Conta(s) registrada(s).")
    except Exception as e: 
        db.session.rollback(); flash(f"Erro ao salvar: {e}")
        
    return redirect(url_for('financeiro.listar_contas'))

@financeiro_bp.route('/contas-pagar/editar/<int:id>', methods=['POST'])
@permission_required('contas_pagar')
def editar_conta(id):
    conta = ContasPagar.query.get_or_404(id)
    try:
        conta.cedente = request.form.get('cedente'); conta.data_vencimento = datetime.strptime(request.form.get('vencimento'), '%Y-%m-%d').date()
        conta.tipo_pgto = request.form.get('tipo_pgto')
        conta.valor = limpar_moeda_segura(request.form.get('valor'))
        
        is_fisica = request.form.get('is_fisica') == 'on'
        conta.tipo_pessoa = 'Fisica' if is_fisica else 'Juridica'
        conta.observacoes = request.form.get('observacoes', '')
        conta.is_gasto_fixo = request.form.get('is_gasto_fixo') == 'on'
        conta.is_insumo = request.form.get('is_insumo') == 'on'
        if request.form.get('filial'):
            conta.filial = request.form.get('filial')
            
        novo_status = request.form.get('status')
        if novo_status:
            if novo_status == 'Pago' and conta.status != 'Pago':
                conta.data_pagamento = date.today()
            elif novo_status != 'Pago' and conta.status == 'Pago':
                conta.data_pagamento = None
            conta.status = novo_status
        
        db.session.commit(); registrar_log('contas_pagar', id, 'UPDATE', f"Editou conta: {conta.cedente}"); flash("Conta atualizada!")
    except Exception as e: 
        db.session.rollback(); flash(f"Erro ao editar: {e}")
        
    return redirect(url_for('financeiro.listar_contas'))

@financeiro_bp.route('/contas-pagar/pagar/<int:id>', methods=['POST'])
@permission_required('contas_pagar')
def pagar_conta(id):
    conta = ContasPagar.query.get_or_404(id); conta.status = 'Pago'; conta.data_pagamento = date.today()
    db.session.commit(); registrar_log('contas_pagar', id, 'UPDATE', f"Pagou conta"); flash(f"Pago!"); return redirect(url_for('financeiro.listar_contas'))

@financeiro_bp.route('/contas-pagar/boleto-chegou/<int:id>', methods=['POST'])
@permission_required('contas_pagar')
def confirmar_boleto_conta(id):
    conta = ContasPagar.query.get_or_404(id)
    if conta.status == 'Boleto Pendente':
        conta.status = 'Pendente'
        db.session.commit()
        registrar_log('contas_pagar', id, 'UPDATE', "Confirmou recebimento de boleto pendente")
        flash("Status atualizado para Pendente!")
    return redirect(url_for('financeiro.listar_contas'))

@financeiro_bp.route('/contas-pagar/eliminar/<int:id>', methods=['POST'])
@permission_required('contas_pagar')
def eliminar_conta(id):
    conta = ContasPagar.query.get_or_404(id)
    excluir_futuras = request.form.get('excluir_futuras') == 'on'
    
    if excluir_futuras and conta.grupo_id:
        futuras = ContasPagar.query.filter(
            ContasPagar.grupo_id == conta.grupo_id,
            ContasPagar.data_vencimento >= conta.data_vencimento
        ).all()
        qtd = len(futuras)
        for c in futuras:
            db.session.delete(c)
        db.session.commit()
        registrar_log('contas_pagar', None, 'DELETE', f"Excluiu {qtd} parcelas programadas de '{conta.cedente}'")
        flash(f"{qtd} contas programadas eliminadas com sucesso!")
    else:
        db.session.delete(conta)
        db.session.commit()
        registrar_log('contas_pagar', id, 'DELETE', f"Excluiu conta a pagar: {conta.cedente}")
        flash("Conta eliminada!")
        
    return redirect(url_for('financeiro.listar_contas'))

# --- MÓDULO DE RECEBÍVEIS (BOLETOS A RECEBER) ---

@financeiro_bp.route('/recebiveis')
@permission_required('recebiveis')
def listar_recebiveis():
    hoje = date.today()
    data_inicio = request.args.get('data_inicio')
    data_fim = request.args.get('data_fim')
    busca = request.args.get('busca', default='', type=str)
    status_sel = request.args.get('status', '')
    
    if 'mes' not in request.args and 'ano' not in request.args and not data_inicio:
        mes_sel = hoje.month; ano_sel = hoje.year
    else:
        mes_sel = request.args.get('mes', type=int); ano_sel = request.args.get('ano', type=int)
    
    query = Recebiveis.query
    
    if data_inicio and data_fim:
        query = query.filter(Recebiveis.data_vencimento.between(data_inicio, data_fim))
    else:
        if mes_sel:
            query = query.filter(func.extract('month', Recebiveis.data_vencimento) == mes_sel)
        if ano_sel:
            query = query.filter(func.extract('year', Recebiveis.data_vencimento) == ano_sel)

    if busca:
        query = query.filter((Recebiveis.numero_documento.ilike(f'%{busca}%')) | (Recebiveis.descricao.ilike(f'%{busca}%')))
    
    filial_sel = request.args.get('filial')
    if filial_sel:
        query = query.filter(Recebiveis.filial == filial_sel)

    em_aberto = Recebiveis.status.in_(['Pendente', 'Boleto Pendente'])
    if status_sel == 'pago':
        query = query.filter(Recebiveis.status == 'Recebido')
    elif status_sel == 'vencido':
        query = query.filter(em_aberto, Recebiveis.data_vencimento < hoje)
    elif status_sel == 'pendente':
        query = query.filter(em_aberto, or_(Recebiveis.data_vencimento >= hoje, Recebiveis.data_vencimento.is_(None)))
    elif status_sel == 'boleto_pendente':
        query = query.filter(Recebiveis.status == 'Boleto Pendente')
    
    recebiveis = query.options(joinedload(Recebiveis.cliente), joinedload(Recebiveis.ordem_servico)).order_by(Recebiveis.status.desc(), Recebiveis.data_vencimento.asc()).all()
    total_valor = sum(r.valor for r in recebiveis)
    
    return render_template('financeiro/recebiveis.html', 
                            recebiveis=recebiveis, 
                            mes_sel=mes_sel, 
                            ano_sel=ano_sel, 
                            busca_sel=busca,
                            status_sel=status_sel,
                            filial_sel=filial_sel,
                            data_inicio=data_inicio, 
                            data_fim=data_fim, 
                            total_valor=total_valor, 
                            hoje=hoje)

@financeiro_bp.route('/recebiveis/novo', methods=['POST'])
@permission_required('recebiveis')
@verificar_duplicidade('recebiveis')
def novo_recebivel():
    try:
        cliente_input = request.form.get('cliente_id')
        if cliente_input and cliente_input.isdigit(): 
            cliente_final_id = int(cliente_input)
        else:
            nome_cliente = (cliente_input or '').strip()
            existente = Cliente.query.filter(Cliente.nome.ilike(nome_cliente)).first()
            if not existente:
                flash("Cliente nao encontrado. Cadastre o cliente completo antes de lancar recebiveis.", "danger")
                return redirect(url_for('financeiro.listar_recebiveis'))
            cliente_final_id = existente.id

        os_id_raw = request.form.get('os_id')
        os_id_vinc = int_seguro(os_id_raw)

        v_total = limpar_moeda_segura(request.form.get('valor'))
        parcelas = int_seguro(request.form.get('total_parcelas'), default=1)
        if parcelas < 1: parcelas = 1
        data_ini = datetime.strptime(request.form.get('data_vencimento'), '%Y-%m-%d').date()
        filial_form = request.form.get('filial', 'toledo')
        
        is_boleto_pendente = request.form.get('is_boleto_pendente') == 'on'
        status_inicial = 'Boleto Pendente' if is_boleto_pendente else 'Pendente'
        
        is_datas_manuais = request.form.get('is_datas_manuais') == 'on'
        datas_manuais = request.form.getlist('datas_manuais[]')
        
        for i in range(1, parcelas + 1):
            if is_datas_manuais and (i - 1) < len(datas_manuais) and datas_manuais[i - 1].strip():
                venc_atual = datetime.strptime(datas_manuais[i - 1], '%Y-%m-%d').date()
            else:
                venc_atual = data_ini + relativedelta(months=i-1)
                
            db.session.add(Recebiveis(
                cliente_id=cliente_final_id, 
                os_id=os_id_vinc, 
                valor=v_total/parcelas, 
                valor_total=v_total, 
                tipo=request.form.get('tipo'), 
                forma_pagamento_texto=request.form.get('passado_para'), 
                parcela_atual=i, 
                total_parcelas=parcelas, 
                numero_documento=request.form.get('numero_documento'), 
                data_vencimento=venc_atual, 
                status=status_inicial,
                filial=filial_form,
                descricao=request.form.get('descricao', '')
            ))
        db.session.commit(); registrar_log('recebiveis', None, 'INSERT', f"Lançou {parcelas} recebível(is): {request.form.get('descricao', '')}"); flash(f"Sucesso! {parcelas} parcelas geradas.")
    except Exception as e: 
        db.session.rollback()
        print(f"Erro novo_recebivel: {e}")
        flash("Erro interno ao tentar salvar recebível.", "danger")
    return redirect(url_for('financeiro.listar_recebiveis'))

@financeiro_bp.route('/recebiveis/editar/<int:id>', methods=['POST'])
@permission_required('recebiveis')
def editar_recebivel(id):
    item = Recebiveis.query.get_or_404(id)

    try:
        novo_status = request.form.get('status')
        vencimento = datetime.strptime(request.form.get('data_vencimento'), '%Y-%m-%d').date()
        if novo_status is not None:
            if novo_status not in ['Recebido', 'Pendente', 'Boleto Pendente', 'Vencido']:
                raise ValueError('Selecione um status válido.')
            if novo_status == 'Vencido':
                if vencimento >= date.today():
                    raise ValueError('Para marcar como vencido, informe uma data de vencimento anterior a hoje.')
                # O vencimento continua calculado pela data, inclusive no dashboard.
                novo_status = 'Pendente'
        cliente_input = request.form.get('cliente_id')
        if cliente_input and cliente_input.isdigit(): 
            item.cliente_id = int(cliente_input)
        
        os_id_raw = request.form.get('os_id')
        item.os_id = int_seguro(os_id_raw)

        item.valor = limpar_moeda_segura(request.form.get('valor'))
        item.forma_pagamento_texto = request.form.get('passado_para')
        item.tipo = request.form.get('tipo')
        item.data_vencimento = vencimento
        item.descricao = request.form.get('descricao')
        if request.form.get('filial'):
            item.filial = request.form.get('filial')
            
        if novo_status is not None:
            item.status = novo_status
        elif item.status in ['Pendente', 'Boleto Pendente']:
            is_boleto_pendente = request.form.get('is_boleto_pendente') == 'on'
            item.status = 'Boleto Pendente' if is_boleto_pendente else 'Pendente'

        db.session.commit(); registrar_log('recebiveis', id, 'UPDATE', f"Editou recebível"); flash("Lançamento atualizado com sucesso!")
    except Exception as e: 
        db.session.rollback(); flash(f"Erro ao atualizar: {e}", "danger")
    
    return redirect(url_for('financeiro.listar_recebiveis'))

@financeiro_bp.route('/recebiveis/dar-baixa/<int:id>', methods=['POST'])
@permission_required('recebiveis')
def receber_pagamento(id):
    r = Recebiveis.query.get_or_404(id); r.status = 'Recebido'; db.session.commit(); registrar_log('recebiveis', id, 'UPDATE', "Recebeu pagamento"); flash("Recebido!"); return redirect(url_for('financeiro.listar_recebiveis'))

@financeiro_bp.route('/recebiveis/boleto-chegou/<int:id>', methods=['POST'])
@permission_required('recebiveis')
def confirmar_boleto_recebivel(id):
    r = Recebiveis.query.get_or_404(id)
    if r.status == 'Boleto Pendente':
        r.status = 'Pendente'
        db.session.commit()
        registrar_log('recebiveis', id, 'UPDATE', "Confirmou chegada de boleto físico")
        flash("Status atualizado para Pendente!")
    return redirect(url_for('financeiro.listar_recebiveis'))

@financeiro_bp.route('/recebiveis/excluir/<int:id>', methods=['POST'])
@permission_required('recebiveis')
def excluir_recebivel(id):
    item = Recebiveis.query.get_or_404(id); db.session.delete(item); db.session.commit(); registrar_log('recebiveis', id, 'DELETE', "Excluiu recebível"); flash("Removido!"); return redirect(url_for('financeiro.listar_recebiveis'))

# --- MÓDULO DE CARTÃO DE CRÉDITO ---

@financeiro_bp.route('/cartoes')
@permission_required('cartoes')
def listar_cartoes():
    active_cartao_id = request.args.get('cartao_id', type=int)
    hoje = date.today()
    if 'mes' not in request.args and 'ano' not in request.args:
        mes_sel = hoje.month; ano_sel = hoje.year
    else:
        mes_sel = request.args.get('mes', type=int); ano_sel = request.args.get('ano', type=int)

    todos_cartoes_lista = CartaoCredito.query.order_by(CartaoCredito.nome.asc()).all()
    dados_cartoes = []
    import calendar
    from datetime import timedelta
    for cartao in todos_cartoes_lista:
        query = CompraCartao.query.filter_by(cartao_id=cartao.id)
        if mes_sel and ano_sel and cartao.dia_vencimento:
            dia_v = cartao.dia_vencimento
            ultimo_dia_mes = calendar.monthrange(ano_sel, mes_sel)[1]
            dia_fim_real = min(dia_v, ultimo_dia_mes)
            data_fim = date(ano_sel, mes_sel, dia_fim_real)
            
            if mes_sel == 1:
                mes_ant = 12
                ano_ant = ano_sel - 1
            else:
                mes_ant = mes_sel - 1
                ano_ant = ano_sel
            
            ultimo_dia_ant = calendar.monthrange(ano_ant, mes_ant)[1]
            data_venc_anterior = date(ano_ant, mes_ant, min(dia_v, ultimo_dia_ant))
            data_inicio = data_venc_anterior + timedelta(days=1)
            
            query = query.filter(CompraCartao.data_compra >= data_inicio, CompraCartao.data_compra <= data_fim)
        else:
            if mes_sel: query = query.filter(func.extract('month', CompraCartao.data_compra) == mes_sel)
            if ano_sel: query = query.filter(func.extract('year', CompraCartao.data_compra) == ano_sel)
            
        compras = query.order_by(CompraCartao.data_compra.desc()).all()
        dados_cartoes.append({'info': cartao, 'compras': compras, 'total_parcelas': sum(c.valor_parcela for c in compras), 'total_devedor': sum(c.saldo_devedor for c in compras)})

    return render_template('financeiro/cartoes.html', 
                            dados_cartoes=dados_cartoes, 
                            todos_cartoes=todos_cartoes_lista,
                            active_cartao_id=active_cartao_id,
                            mes_sel=mes_sel, 
                            ano_sel=ano_sel, 
                            hoje=hoje)

@financeiro_bp.route('/cartoes/novo-cartao', methods=['POST'])
@permission_required('cartoes')
@verificar_duplicidade('cartoes')
def novo_cartao():
    nome = request.form.get('nome')
    dia_vencimento = request.form.get('dia_vencimento', type=int)
    if nome:
        novo = CartaoCredito(nome=nome.upper(), dia_vencimento=dia_vencimento)
        try:
            db.session.add(novo)
            db.session.commit()
            registrar_log('compras_cartao', novo.id, 'INSERT', f"Cadastrou cartão: {nome.upper()} Venc: {dia_vencimento or '-'}")
            flash("Cartão cadastrado com sucesso!")
        except Exception as e:
            db.session.rollback()
            flash(f"Erro ao cadastrar cartão: {str(e)}", "error")
        return redirect(url_for('financeiro.listar_cartoes', cartao_id=novo.id))
    return redirect(url_for('financeiro.listar_cartoes'))

@financeiro_bp.route('/cartoes/editar/<int:id>', methods=['POST'])
@permission_required('cartoes')
def editar_cartao(id):
    cartao = CartaoCredito.query.get_or_404(id)
    nome = request.form.get('nome')
    dia_vencimento = request.form.get('dia_vencimento', type=int)
    if nome:
        cartao.nome = nome.upper()
        cartao.dia_vencimento = dia_vencimento
        try:
            db.session.commit()
            registrar_log('compras_cartao', cartao.id, 'UPDATE', f"Editou cartão para: {nome.upper()} Venc: {dia_vencimento or '-'}")
            flash("Cartão atualizado com sucesso!")
        except Exception as e:
            db.session.rollback()
            flash(f"Erro ao atualizar cartão: {str(e)}", "error")
    return redirect(url_for('financeiro.listar_cartoes', cartao_id=cartao.id))

@financeiro_bp.route('/cartoes/remover/<int:id>', methods=['POST'])
@permission_required('cartoes')
def remover_cartao(id):
    cartao = CartaoCredito.query.get_or_404(id); db.session.delete(cartao); db.session.commit(); registrar_log('compras_cartao', id, 'DELETE', "Excluiu cartão de crédito"); flash("Removido!"); return redirect(url_for('financeiro.listar_cartoes'))

@financeiro_bp.route('/cartoes/nova-compra', methods=['POST'])
@permission_required('cartoes')
@verificar_duplicidade('compras')
def nova_compra_cartao():
    cartao_id = request.form.get('cartao_id')
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')

    try:
        data_c_str = request.form.get('data')
        data_origem = datetime.strptime(data_c_str, '%Y-%m-%d').date()
        local = request.form.get('local')
        colab = request.form.get('colaborador')
        valor_total = limpar_moeda_segura(request.form.get('valor'))
        parcelas = int_seguro(request.form.get('parcelas'), default=1)
        if parcelas < 1: parcelas = 1
        is_insumo = request.form.get('is_insumo') == 'on'

        for i in range(1, parcelas + 1):
            data_parcela = data_origem + relativedelta(months=i-1)
            
            db.session.add(CompraCartao(
                cartao_id=cartao_id, 
                data_compra=data_parcela, 
                local_compra=local, 
                colaborador=colab, 
                valor_total=valor_total, 
                total_parcelas=parcelas,
                parcela_atual=i,
                is_insumo=is_insumo
            ))

        db.session.commit()
        registrar_log('compras_cartao', None, 'INSERT', f"Lançou compra em cartão de crédito: {local}")
        flash(f"Compra registrada com sucesso! {parcelas} parcela(s) gerada(s).", "success")
    except Exception as e: 
        db.session.rollback()
        flash(f"Erro ao salvar: {e}", "danger")
    
    return redirect(url_for('financeiro.listar_cartoes', cartao_id=cartao_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/cartoes/editar-compra/<int:id>', methods=['POST'])
@permission_required('cartoes')
def editar_compra_cartao(id):
    compra = CompraCartao.query.get_or_404(id)
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')

    try:
        compra.data_compra = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        compra.local_compra = request.form.get('local')
        compra.colaborador = request.form.get('colaborador')
        compra.valor_total = limpar_moeda_segura(request.form.get('valor'))
        compra.total_parcelas = int_seguro(request.form.get('parcelas'), default=1)
        compra.is_insumo = request.form.get('is_insumo') == 'on'

        db.session.commit(); registrar_log('compras_cartao', id, 'UPDATE', "Editou compra no cartão de crédito"); flash("Lançamento atualizado com sucesso!")
    except Exception as e: 
        db.session.rollback()
        print(f"Erro editar_fatura: {e}")
        flash("Erro interno ao atualizar fatura.", "danger")
    return redirect(url_for('financeiro.listar_cartoes', cartao_id=compra.cartao_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/cartoes/excluir-compra/<int:id>', methods=['POST'])
@permission_required('cartoes')
def excluir_compra_cartao(id):
    compra = CompraCartao.query.get_or_404(id)
    c_id = compra.cartao_id
    f_mes = request.form.get('mes')
    f_ano = request.form.get('ano')

    db.session.delete(compra)
    db.session.commit(); registrar_log('compras_cartao', id, 'DELETE', "Excluiu parcela de compra no cartão"); flash("Parcela removida!", "info")
    
    return redirect(url_for('financeiro.listar_cartoes', cartao_id=c_id, mes=f_mes, ano=f_ano))

# --- MÓDULO DE RECURSOS HUMANOS (FOLHA/QUINZENAS) ---

@financeiro_bp.route('/folha-pagamento')
@permission_required('rh')
def listar_folha():
    hoje = date.today()
    
    if 'mes' not in request.args and 'ano' not in request.args and 'quinzena' not in request.args:
        hoje = date.today()
        mes_sel = hoje.month; ano_sel = hoje.year
        quinzena_sel = '1ª Quinzena' if hoje.day <= 15 else '2ª Quinzena'
    else:
        mes_sel = request.args.get('mes', type=int)
        ano_sel = request.args.get('ano', type=int)
        quinzena_sel = request.args.get('quinzena')
    
    # Abas: ativos + inativos que tiveram lançamento na competência (entram no total do mês)
    funcionarios = funcionarios_da_folha(ano_sel, mes_sel)
    funcionarios_ativos = [f for f in funcionarios if f.ativo]
    
    active_funcionario_id = request.args.get('funcionario_id', type=int)
    if not active_funcionario_id and funcionarios:
        active_funcionario_id = funcionarios[0].id

    # Mesma query do card "Folha Mensal" do Dashboard (competência pela quinzena de referência)
    query = query_folha(ano_sel, mes_sel, quinzena_sel, active_funcionario_id).options(
        contains_eager(FolhaPagamento.funcionario)
    )
    pagamentos = query.order_by(FolhaPagamento.status.desc(), FolhaPagamento.id.desc()).all()
    
    return render_template('financeiro/folha_pagamento.html', 
                            pagamentos=pagamentos, 
                            funcionarios=funcionarios, 
                            funcionarios_ativos=funcionarios_ativos,
                            mes_sel=mes_sel, 
                            ano_sel=ano_sel,
                            quinzena_sel=quinzena_sel,
                            active_funcionario_id=active_funcionario_id,
                            total_gasto=subtotal_funcionario(pagamentos),
                            resumo=resumo_lancamentos(pagamentos),
                            competencia=competencia,
                            emprestimos_ativos=Emprestimo.query.filter_by(funcionario_id=active_funcionario_id, status='Ativo').all() if active_funcionario_id else [],
                            hoje=hoje)

@financeiro_bp.route('/folha-pagamento/novo', methods=['POST'])
@permission_required('rh')
def novo_pagamento():
    f_id = request.form.get('funcionario_id')
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')

    try:
        data_p = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        tipo = request.form.get('tipo')
        salario = limpar_moeda_segura(request.form.get('salario_quinzena'))
        
        # --- PROCESSAMENTO DE MÚLTIPLAS COMISSÕES ---
        os_ids = request.form.getlist('os_ids[]')
        porcentagens = request.form.getlist('porcentagens[]')
        valores_base = request.form.getlist('valores_base[]')
        valores_calculados = request.form.getlist('valores_calculados[]')
        
        total_comissoes_vinc = sum(float(v) for v in valores_calculados if v)
        comissao_obs = request.form.get('comissao_obs')

        extra = limpar_moeda_segura(request.form.get('extra')); extra_obs = request.form.get('extra_obs')
        vale = limpar_moeda_segura(request.form.get('vale')); vale_obs = request.form.get('vale_obs')
        falta = limpar_moeda_segura(request.form.get('falta')); falta_obs = request.form.get('falta_obs')

        if total_comissoes_vinc > 0 and not comissao_obs:
            flash("Observação da COMISSÃO obrigatória!", "danger")
            return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))
        
        # --- MÚLTIPLOS EMPRÉSTIMOS ---
        emprestimos_selecionados = request.form.getlist('emprestimos_selecionados[]')
        emprestimo_desconto_total = 0

        # Primeiro validaremos tudo antes de salvar
        emps_para_descontar = []
        for emp_id in emprestimos_selecionados:
            emp = Emprestimo.query.get(emp_id)
            if emp and emp.status == 'Ativo':
                emps_para_descontar.append(emp)
                emprestimo_desconto_total += float(emp.valor_parcela)

        total = (salario + total_comissoes_vinc + extra) - (vale + falta + emprestimo_desconto_total)
        
        novo_p = FolhaPagamento(
            funcionario_id=f_id, data_pagamento=data_p, tipo=tipo, 
            salario_quinzena=salario, comissao=total_comissoes_vinc, 
            comissao_obs=comissao_obs, extra=extra, extra_obs=extra_obs, 
            vale=vale, vale_obs=vale_obs, falta=falta, falta_obs=falta_obs, 
            emprestimo_desconto=emprestimo_desconto_total,
            valor_total=total, status='Pendente'
        )
        db.session.add(novo_p)
        db.session.flush()

        # Adicionar os empréstimos na tabela intermediária e atualizar status
        for emp in emps_para_descontar:
            novo_folha_emp = FolhaEmprestimo(
                folha_id=novo_p.id,
                emprestimo_id=emp.id,
                valor_descontado=emp.valor_parcela
            )
            db.session.add(novo_folha_emp)
            emp.parcelas_pagas += 1
            if emp.parcelas_pagas >= emp.parcelas:
                emp.status = 'Quitado'

        for i in range(len(os_ids)):
            if os_ids[i]:
                db.session.add(ComissaoFolha(
                    folha_id=novo_p.id,
                    os_id=int_seguro(os_ids[i]),
                    porcentagem=float(porcentagens[i]),
                    valor_base=float(valores_base[i]),
                    valor_comissao=float(valores_calculados[i])
                ))

        db.session.commit(); registrar_log('folha_pagamento', novo_p.id, 'INSERT', "Lançou folha de pagamento")
        # Uma 2ª quinzena paga no início do mês seguinte aparece no mês de referência
        f_ano, f_mes = competencia(data_p, tipo)
        flash(f"Lançamento com múltiplas OS salvo na competência {f_mes:02d}/{f_ano}!")
    except Exception as e: 
        db.session.rollback()
        print(f"Erro em nova_conta: {e}")
        flash("Erro interno ao tentar salvar a conta.", "danger")
    
    return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/folha-pagamento/editar/<int:id>', methods=['POST'])
@permission_required('rh')
def editar_folha(id):
    pagamento = FolhaPagamento.query.get_or_404(id)
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')

    try:
        pagamento.funcionario_id = request.form.get('funcionario_id')
        pagamento.data_pagamento = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        pagamento.tipo = request.form.get('tipo')
        pagamento.salario_quinzena = limpar_moeda_segura(request.form.get('salario_quinzena'))
        
        ComissaoFolha.query.filter_by(folha_id=id).delete()
        
        os_ids = request.form.getlist('os_ids[]')
        porcentagens = request.form.getlist('porcentagens[]')
        valores_base = request.form.getlist('valores_base[]')
        valores_calculados = request.form.getlist('valores_calculados[]')
        
        total_comissoes_vinc = sum(float(v) for v in valores_calculados if v)
        
        for i in range(len(os_ids)):
            if os_ids[i]:
                db.session.add(ComissaoFolha(
                    folha_id=id, os_id=int_seguro(os_ids[i]),
                    porcentagem=float(porcentagens[i]),
                    valor_base=float(valores_base[i]),
                    valor_comissao=float(valores_calculados[i])
                ))

        pagamento.comissao = total_comissoes_vinc
        pagamento.comissao_obs = request.form.get('comissao_obs')
        pagamento.extra = limpar_moeda_segura(request.form.get('extra'))
        pagamento.extra_obs = request.form.get('extra_obs')
        pagamento.vale = limpar_moeda_segura(request.form.get('vale'))
        pagamento.vale_obs = request.form.get('vale_obs')
        pagamento.falta = limpar_moeda_segura(request.form.get('falta'))
        pagamento.falta_obs = request.form.get('falta_obs')
        
        # --- MÚLTIPLOS EMPRÉSTIMOS (Edição) ---
        emprestimos_selecionados = request.form.getlist('emprestimos_selecionados[]')
        
        # 1. Reverter TODOS os empréstimos que já estavam descontados nessa folha
        for folha_emp in pagamento.emprestimos_detalhados:
            emp = folha_emp.emprestimo
            if emp:
                emp.parcelas_pagas -= 1
                emp.status = 'Ativo'
        
        # 2. Deletar as associações antigas
        FolhaEmprestimo.query.filter_by(folha_id=id).delete()
        
        # 3. Adicionar os novos empréstimos selecionados
        novo_desconto_total = 0
        for emp_id in emprestimos_selecionados:
            emp = Emprestimo.query.get(emp_id)
            if emp and emp.status == 'Ativo':
                novo_folha_emp = FolhaEmprestimo(
                    folha_id=id,
                    emprestimo_id=emp.id,
                    valor_descontado=emp.valor_parcela
                )
                db.session.add(novo_folha_emp)
                emp.parcelas_pagas += 1
                if emp.parcelas_pagas >= emp.parcelas:
                    emp.status = 'Quitado'
                novo_desconto_total += float(emp.valor_parcela)
                
        pagamento.emprestimo_desconto = novo_desconto_total
        pagamento.valor_total = (pagamento.salario_quinzena + pagamento.comissao + pagamento.extra) - (pagamento.vale + pagamento.falta + novo_desconto_total)
        
        db.session.commit(); registrar_log('folha_pagamento', id, 'UPDATE', "Editou folha de pagamento")
        f_ano, f_mes = competencia(pagamento.data_pagamento, pagamento.tipo)
        flash(f"Atualizado com sucesso! Competência {f_mes:02d}/{f_ano}.")
    except Exception as e: 
        db.session.rollback()
        print(f"Erro editar_folha: {e}")
        flash("Erro interno ao atualizar folha.", "danger")
    
    return redirect(url_for('financeiro.listar_folha', funcionario_id=pagamento.funcionario_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/folha-pagamento/pagar/<int:id>', methods=['POST'])
@permission_required('rh')
def pagar_folha(id):
    p = FolhaPagamento.query.get_or_404(id); p.status = 'Pago'; db.session.commit(); registrar_log('folha_pagamento', id, 'STATUS', "Confirmou pagamento da folha"); flash("Pagamento Confirmado!")
    f_mes = request.form.get('mes')
    f_ano = request.form.get('ano')
    return redirect(url_for('financeiro.listar_folha', funcionario_id=p.funcionario_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/folha-pagamento/excluir/<int:id>', methods=['POST'])
@permission_required('rh')
def excluir_folha(id):
    p = FolhaPagamento.query.get_or_404(id)
    f_id = p.funcionario_id
    
    # Reverter todos os empréstimos atrelados
    for folha_emp in p.emprestimos_detalhados:
        emp = folha_emp.emprestimo
        if emp:
            emp.parcelas_pagas -= 1
            emp.status = 'Ativo'
            
    db.session.delete(p)
    db.session.commit(); registrar_log('folha_pagamento', id, 'DELETE', "Excluiu folha de pagamento"); flash("Removido.")
    f_mes = request.form.get('mes')
    f_ano = request.form.get('ano')
    return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))

# --- ROTA DE VISUALIZAÇÃO/IMPRESSÃO ---
@financeiro_bp.route('/folha-pagamento/visualizar/<int:id>')
@permission_required('rh')
def visualizar_folha(id):
    p = FolhaPagamento.query.get_or_404(id)
    hoje = datetime.now() 
    return render_template('financeiro/visualizar_folha.html', pagamentos=[p], funcionario=p.funcionario,
                           mensal=False, hoje=hoje, resumo=resumo_lancamentos([p]))


@financeiro_bp.route('/folha-pagamento/visualizar-mes/<int:funcionario_id>')
@permission_required('rh')
def visualizar_folha_mes(funcionario_id):
    """Recibo único com as duas quinzenas da competência (mesma regra da Folha e do Dashboard)."""
    funcionario = Funcionario.query.get_or_404(funcionario_id)
    mes = request.args.get('mes', type=int)
    ano = request.args.get('ano', type=int)
    if not mes or not ano or not 1 <= mes <= 12:
        flash("Selecione o mês e o ano para imprimir as duas quinzenas.", "warning")
        return redirect(url_for('financeiro.listar_folha', funcionario_id=funcionario_id))

    pagamentos = query_folha(ano, mes, None, funcionario_id).all()
    if not pagamentos:
        flash("Nenhum lançamento deste funcionário na competência selecionada.", "warning")
        return redirect(url_for('financeiro.listar_folha', funcionario_id=funcionario_id, mes=mes, ano=ano, quinzena='0'))
    # 1ª quinzena antes da 2ª; outros tipos por último, pela data de pagamento.
    ordem = {PRIMEIRA_QUINZENA: 0, SEGUNDA_QUINZENA: 1}
    pagamentos.sort(key=lambda p: (ordem.get(p.tipo, 2), p.data_pagamento or date.min, p.id))

    return render_template('financeiro/visualizar_folha.html', pagamentos=pagamentos, funcionario=funcionario,
                           mensal=True, mes_ref=mes, ano_ref=ano, hoje=datetime.now(),
                           resumo=resumo_lancamentos(pagamentos))

# --- ROTA DE FECHAMENTO ---
@financeiro_bp.route('/fechamento/alternar-item/<int:item_id>', methods=['POST'])
@permission_required('relatorios')
def alternar_item_cancelado(item_id):
    item = OSItem.query.get_or_404(item_id)
    destino = url_for('relatorios.fechamento_financeiro', **{
        chave: request.form.get('filtro_' + chave, '')
        for chave in ('mes', 'ano', 'cliente', 'os_id')
    })
    if item.ordem.status != 'Finalizada':
        flash('Apenas itens de OS finalizadas podem ser desconsiderados no relatório.', 'danger')
        return redirect(destino)
    try:
        # Campo legado: exclusão somente do cálculo do relatório.
        item.cancelado = not item.cancelado
        db.session.commit()
        registrar_log('os_itens', item_id, 'STATUS',
                      'Desconsiderou item no relatório' if item.cancelado else 'Reincluiu item no relatório')
        flash('Consideração do item no relatório atualizada.', 'success')
    except Exception:
        db.session.rollback()
        flash('Não foi possível atualizar o item no relatório.', 'danger')
    return redirect(destino)


# --- ROTAS DE EMPRÉSTIMO ---
@financeiro_bp.route('/folha-pagamento/emprestimo/novo', methods=['POST'])
@permission_required('rh')
def novo_emprestimo():
    f_id = request.form.get('funcionario_id')
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    
    try:
        data_emp = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        valor_total = limpar_moeda_segura(request.form.get('valor_total'))
        parcelas = int_seguro(request.form.get('parcelas'))
        descricao = request.form.get('descricao')
        
        if parcelas <= 0 or valor_total <= 0:
            flash("Valor total e parcelas devem ser maiores que zero.", "danger")
            return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))
            
        valor_parcela = valor_total / parcelas
        
        emp = Emprestimo(
            funcionario_id=f_id,
            data=data_emp,
            valor_total=valor_total,
            parcelas=parcelas,
            valor_parcela=valor_parcela,
            descricao=descricao,
            parcelas_pagas=0,
            status='Ativo'
        )
        db.session.add(emp)
        db.session.commit()
        registrar_log('emprestimos', emp.id, 'INSERT', "Lançou novo empréstimo/vale")
        flash("Empréstimo registrado com sucesso!")
        
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao salvar emprestimo: {e}")
        flash("Erro ao registrar empréstimo.", "danger")
        
    return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/folha-pagamento/emprestimo/editar/<int:id>', methods=['POST'])
@permission_required('rh')
def editar_emprestimo(id):
    emp = Emprestimo.query.get_or_404(id)
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    
    try:
        novo_valor_total = limpar_moeda_segura(request.form.get('valor_total'))
        novas_parcelas = int_seguro(request.form.get('parcelas'))
        nova_descricao = request.form.get('descricao')
        nova_data = datetime.strptime(request.form.get('data'), '%Y-%m-%d').date()
        
        if novas_parcelas < emp.parcelas_pagas:
            flash("O número de parcelas não pode ser menor que o número de parcelas já pagas.", "danger")
            return redirect(url_for('financeiro.listar_folha', funcionario_id=emp.funcionario_id, mes=f_mes, ano=f_ano))
            
        emp.data = nova_data
        emp.valor_total = novo_valor_total
        emp.parcelas = novas_parcelas
        emp.descricao = nova_descricao
        emp.valor_parcela = novo_valor_total / novas_parcelas
        
        if emp.parcelas_pagas >= emp.parcelas:
            emp.status = 'Quitado'
        else:
            emp.status = 'Ativo'
            
        db.session.commit()
        registrar_log('emprestimos', id, 'UPDATE', "Editou empréstimo/vale")
        flash("Empréstimo atualizado com sucesso!")
        
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao editar emprestimo: {e}")
        flash("Erro ao atualizar empréstimo.", "danger")
        
    return redirect(url_for('financeiro.listar_folha', funcionario_id=emp.funcionario_id, mes=f_mes, ano=f_ano))

@financeiro_bp.route('/folha-pagamento/emprestimo/excluir/<int:id>', methods=['POST'])
@permission_required('rh')
def excluir_emprestimo(id):
    emp = Emprestimo.query.get_or_404(id)
    f_id = emp.funcionario_id
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    
    if emp.parcelas_pagas > 0:
        flash("Não é possível excluir um empréstimo que já possui parcelas descontadas na folha. Para corrigir, estorne/edite as folhas primeiro.", "danger")
        return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))
        
    try:
        db.session.delete(emp)
        db.session.commit()
        registrar_log('emprestimos', id, 'DELETE', "Excluiu empréstimo/vale")
        flash("Empréstimo removido com sucesso.")
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao excluir emprestimo: {e}")
        flash("Erro ao remover empréstimo.", "danger")
        
    return redirect(url_for('financeiro.listar_folha', funcionario_id=f_id, mes=f_mes, ano=f_ano))

# --- API DE BUSCA DE OS PARA COMISSÃO ---
@financeiro_bp.route('/api/buscar-os-comissao')
@permission_required('rh')
def buscar_os_comissao():
    termo = request.args.get('q', '').strip()
    if not termo: return jsonify([])

    query = OrdensServico.query.outerjoin(Cliente)
    
    termo_limpo_id = termo.replace('#', '').upper().replace('OS', '').strip()
    
    filtros = [
        Cliente.nome.ilike(f'%{termo}%'),
        OrdensServico.vendedor_nome.ilike(f'%{termo}%')
    ]
    
    if termo_limpo_id.isdigit():
        filtros.append(func.cast(OrdensServico.id, db.String).ilike(f'%{termo_limpo_id}%'))
        
    query = query.filter(or_(*filtros))

    resultados = query.filter(OrdensServico.status == 'Finalizada').limit(10).all()
    return jsonify([{
        'id': o.id, 
        'cliente': o.cliente.nome if o.cliente else 'Cliente Não Informado', 
        'vendedor': o.vendedor_nome or 'N/I', 
        'valor_total': float(o.valor_total_mao_de_obra or 0)
    } for o in resultados])

@financeiro_bp.route('/api/buscar-os-vendedor/<int:funcionario_id>')
@permission_required('rh')
def buscar_os_vendedor(funcionario_id):
    data_inicio = request.args.get('inicio')
    data_fim = request.args.get('fim')

    query = OrdensServico.query.filter_by(
        vendedor_funcionario_id=funcionario_id, 
        status='Finalizada'
    )

    if data_inicio:
        try:
            inicio_dt = datetime.strptime(data_inicio, '%Y-%m-%d').replace(hour=0, minute=0, second=0)
            query = query.filter(OrdensServico.data_emissao >= inicio_dt)
        except ValueError:
            pass

    if data_fim:
        try:
            fim_dt = datetime.strptime(data_fim, '%Y-%m-%d').replace(hour=23, minute=59, second=59)
            query = query.filter(OrdensServico.data_emissao <= fim_dt)
        except ValueError:
            pass

    resultados = query.order_by(OrdensServico.id.desc()).all()
    
    return jsonify([{
        'id': o.id, 
        'cliente': o.cliente.nome if o.cliente else 'Cliente Não Informado', 
        'vendedor': o.vendedor_nome or 'N/I', 
        'valor_total': float(o.valor_total_mao_de_obra or 0)
    } for o in resultados])
