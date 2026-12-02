from app.utils.cadastro_cliente import pendencias_cadastro as validar_cadastro_completo
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from app.models import OrdensServico, Cliente, Veiculo, OSItem, FechamentoOS, ProdutoServico, MovimentacaoEstoque, Funcionario, db, get_local_time
from flask_login import current_user
from app.utils.decorators import permission_required, admin_required
from app.utils.os_fluxo import bloquear_os, baixar_estoque, estornar_estoque, log_os, possui_vinculos
from app.utils.helpers import registrar_log, limpar_moeda_segura
from datetime import datetime
from math import isfinite
from sqlalchemy import func
from sqlalchemy.orm import joinedload

os_bp = Blueprint('os', __name__)

LABELS_PAGAMENTO = {
    'pix': 'Pix',
    'cartao_credito': 'Cartão de Crédito',
    'cartao_debito': 'Cartão de Débito',
    'boleto': 'Boleto',
    'cheque': 'Cheque',
    'dinheiro': 'Dinheiro'
}

def limpar_placa(placa):
    """Remove hifens e espaços para padronizar a busca no banco."""
    if not placa: return ""
    return placa.replace('-', '').replace(' ', '').upper().strip()



@os_bp.route('/')
@permission_required('os')
def listar_os():
    # Captura dos filtros da URL (GET)
    filtro_id = request.args.get('os_id')
    data_coluna = request.args.get('data') 
    data_inicio = request.args.get('data_inicio')
    data_fim = request.args.get('data_fim')
    filtro_cliente = request.args.get('cliente')
    filtro_veiculo = request.args.get('veiculo')
    filtro_placa = request.args.get('placa')
    filtro_vendedor = request.args.get('vendedor')
    filtro_status = request.args.get('status')

    # Query base com os Joins necessários
    query = OrdensServico.query.join(Cliente).join(Veiculo)

    # Aplicação dinâmica dos filtros
    if filtro_id and filtro_id.strip():
        query = query.filter(OrdensServico.id == filtro_id)
    
    if data_coluna:
        query = query.filter(func.date(OrdensServico.data_emissao) == data_coluna)
    
    if data_inicio:
        query = query.filter(func.date(OrdensServico.data_emissao) >= data_inicio)
    
    if data_fim:
        query = query.filter(func.date(OrdensServico.data_emissao) <= data_fim)

    if filtro_cliente and filtro_cliente.strip():
        query = query.filter(Cliente.nome.ilike(f"%{filtro_cliente}%"))

    if filtro_veiculo and filtro_veiculo.strip():
        query = query.filter(OrdensServico.veiculo_motor.ilike(f"%{filtro_veiculo}%"))

    if filtro_placa and filtro_placa.strip():
        placa_limpa = limpar_placa(filtro_placa)
        query = query.filter(Veiculo.placa.ilike(f"%{placa_limpa}%"))

    if filtro_vendedor and filtro_vendedor.strip():
        query = query.filter(OrdensServico.vendedor_nome.ilike(f"%{filtro_vendedor}%"))

    if filtro_status and filtro_status.strip():
        query = query.filter(OrdensServico.status == filtro_status)

    # Execução da query com ordenação e otimização N+1
    todas_os = query.options(joinedload(OrdensServico.cliente), joinedload(OrdensServico.veiculo)).order_by(OrdensServico.id.desc()).all()

    return render_template('os/lista.html', 
                           ordens=todas_os, 
                           labels=LABELS_PAGAMENTO,
                           filtros={
                               'os_id': filtro_id,
                               'data': data_coluna,
                               'data_inicio': data_inicio,
                               'data_fim': data_fim,
                               'cliente': filtro_cliente,
                               'veiculo': filtro_veiculo,
                               'placa': filtro_placa,
                               'vendedor': filtro_vendedor,
                               'status': filtro_status
                           })

@os_bp.route('/nova', methods=['GET', 'POST'])
@permission_required('os')
def nova_os():
    if request.method == 'POST':
        try:
            cliente_id = request.form.get('cliente_id')
            cliente = Cliente.query.get(cliente_id) if cliente_id else None

            if not cliente:
                flash("Erro: É necessário selecionar um cliente já cadastrado no sistema.")
                return redirect(url_for('os.nova_os'))

            placa_input = request.form.get('placa', '')
            placa_limpa = limpar_placa(placa_input)
            veiculo_motor_input = request.form.get('veiculo_motor')

            if not veiculo_motor_input or not veiculo_motor_input.strip():
                flash("Erro: O campo 'Veículo / Motor' é obrigatório.")
                return redirect(url_for('os.nova_os'))
            
            veiculo = Veiculo.query.filter_by(placa=placa_limpa, cliente_id=cliente.id).first()
            if not veiculo:
                veiculo = Veiculo(
                    placa=placa_limpa, 
                    cliente_id=cliente.id, 
                    modelo=veiculo_motor_input.upper() 
                )
                db.session.add(veiculo)
            else:
                if not veiculo.modelo:
                    veiculo.modelo = veiculo_motor_input.upper()
            
            db.session.flush()

            data_entrega_str = request.form.get('data_entrega')
            data_saida_str = request.form.get('data_saida')
            
            dt_entrega = datetime.strptime(data_entrega_str, '%Y-%m-%d').date() if data_entrega_str else None
            dt_saida = datetime.strptime(data_saida_str, '%Y-%m-%d').date() if data_saida_str else None

            forma_pgto = request.form.get('forma_pagamento')
            chave_pix_val = request.form.get('chave_pix')
            filial_val = request.form.get('filial', 'toledo')
            
            v_func_id = request.form.get('vendedor_funcionario_id')
            nome_vendedor = ''
            if v_func_id:
                func = Funcionario.query.get(v_func_id)
                nome_vendedor = func.nome if func else ''
            else:
                v_func_id = None
            
            nova_os = OrdensServico(
                cliente_id=cliente.id,
                veiculo_id=veiculo.id,
                veiculo_motor=veiculo_motor_input.upper(),
                km_atual=request.form.get('km'),
                data_entrega_prevista=dt_entrega,
                data_saida_veiculo=dt_saida,
                vendedor_id=current_user.id,
                vendedor_funcionario_id=v_func_id,
                vendedor_nome=nome_vendedor,
                forma_pagamento=forma_pgto,
                chave_pix=chave_pix_val,
                filial=filial_val,
                observacoes_pagamento=request.form.get('observacoes_pagamento'),
                observacoes_gerais=request.form.get('observacoes'),
                status='Aberta'
            )
            db.session.add(nova_os)
            
            # Resetar contatos de feedback
            if cliente:
                cliente.quantidade_contatos_sem_os = 0

            db.session.flush()

            descricoes = request.form.getlist('item_descricao[]')
            quantidades = request.form.getlist('item_quantidade[]')
            valores_un = request.form.getlist('item_valor[]')
            tipos = request.form.getlist('item_tipo[]')

            total_pecas = 0.0
            total_mo = 0.0

            for i in range(len(descricoes)):
                if descricoes[i].strip():
                    qtd = float(quantidades[i]) if quantidades[i] else 1.0
                    
                    v_unit = limpar_moeda_segura(valores_un[i])
                    v_total_item = qtd * v_unit

                    item = OSItem(
                        os_id=nova_os.id,
                        tipo=tipos[i],
                        descricao=descricoes[i].upper().strip(),
                        quantidade=qtd,
                        valor_unitario=v_unit,
                        valor_total=v_total_item
                    )
                    db.session.add(item)
                    if tipos[i] == 'peca': total_pecas += v_total_item
                    else: total_mo += v_total_item

            desc_mo = limpar_moeda_segura(request.form.get('desconto_mao_de_obra')) or 0.0
            desc_pecas = limpar_moeda_segura(request.form.get('desconto_pecas')) or 0.0

            nova_os.valor_total_pecas = total_pecas
            nova_os.desconto_pecas = desc_pecas
            nova_os.valor_total_mao_de_obra = total_mo
            nova_os.desconto_mao_de_obra = desc_mo
            nova_os.valor_geral = (total_pecas - desc_pecas) + (total_mo - desc_mo)

            fechamento = FechamentoOS(
                os_id=nova_os.id,
                pagamento_metodo=LABELS_PAGAMENTO.get(forma_pgto, forma_pgto),
                obs_pagamento=chave_pix_val
            )
            db.session.add(fechamento)

            db.session.commit()
            registrar_log('ordens_servico', nova_os.id, 'INSERT', f"OS #{nova_os.id} criada")
            flash(f"Ordem de Serviço #{nova_os.id} salva com sucesso!")
            return redirect(url_for('os.listar_os'))

        except Exception as e:
            db.session.rollback()
            print(f"Erro ao salvar OS: {e}")
            flash("Ocorreu um erro interno ao processar a requisição. Contate o suporte.", "danger")
            return redirect(url_for('os.nova_os'))

    data_hoje = datetime.now().strftime('%Y-%m-%d')
    funcionarios_lista = Funcionario.query.filter_by(ativo=True).order_by(Funcionario.nome).all()
    return render_template('os/formulario.html', os=None, data_padrao=data_hoje, funcionarios=funcionarios_lista)

@os_bp.route('/editar/<int:id>', methods=['GET', 'POST'])
@permission_required('os')
def editar_os(id):
    os_data = OrdensServico.query.get_or_404(id)
    
    if request.method == 'POST':
        
        if os_data.status in ['Finalizada', 'Cancelada']:
            flash(f"Acesso negado: A OS #{id} já está {os_data.status.upper()} e não pode ser alterada.", "danger")
            return redirect(url_for('os.listar_os'))

        try:
            os_data = bloquear_os(id, 'Aberta')
            novo_cliente_id = request.form.get('cliente_id')
            cliente = db.session.get(Cliente, int(novo_cliente_id)) if novo_cliente_id else None
            if not cliente:
                raise ValueError('Selecione um cliente válido.')
            os_data.cliente_id = cliente.id

            veiculo_motor_input = request.form.get('veiculo_motor')
            if not veiculo_motor_input or not veiculo_motor_input.strip():
                raise ValueError("O campo 'Veículo / Motor' é obrigatório.")

            placa_input = request.form.get('placa', '')
            placa_limpa = limpar_placa(placa_input)
            
            veiculo = Veiculo.query.filter_by(placa=placa_limpa, cliente_id=os_data.cliente_id).first()
            if not veiculo:
                veiculo = Veiculo(
                    placa=placa_limpa, 
                    cliente_id=os_data.cliente_id, 
                    modelo=veiculo_motor_input.upper()
                )
                db.session.add(veiculo)
            else:
                veiculo.modelo = veiculo_motor_input.upper()
            
            db.session.flush()
            os_data.veiculo_id = veiculo.id
            os_data.veiculo_motor = veiculo_motor_input.upper()
            
            os_data.km_atual = request.form.get('km')
            
            v_func_id = request.form.get('vendedor_funcionario_id')
            if v_func_id:
                func_obj = Funcionario.query.get(v_func_id)
                os_data.vendedor_funcionario_id = v_func_id
                os_data.vendedor_nome = func_obj.nome if func_obj else ''
            else:
                os_data.vendedor_funcionario_id = None
                os_data.vendedor_nome = ''

            data_entrega_str = request.form.get('data_entrega')
            data_saida_str = request.form.get('data_saida')
            
            if data_entrega_str:
                os_data.data_entrega_prevista = datetime.strptime(data_entrega_str, '%Y-%m-%d').date()
            
            os_data.data_saida_veiculo = datetime.strptime(data_saida_str, '%Y-%m-%d').date() if data_saida_str else None

            os_data.forma_pagamento = request.form.get('forma_pagamento')
            os_data.chave_pix = request.form.get('chave_pix')
            os_data.observacoes_gerais = request.form.get('observacoes')
            os_data.filial = request.form.get('filial', 'toledo')

            if os_data.fechamento:
                os_data.fechamento.pagamento_metodo = LABELS_PAGAMENTO.get(os_data.forma_pagamento, os_data.forma_pagamento)
                os_data.fechamento.obs_pagamento = os_data.chave_pix

            existentes = {item.id: item for item in os_data.os_itens}
            ids_enviados = request.form.getlist('item_id[]')
            
            descricoes = request.form.getlist('item_descricao[]')
            quantidades = request.form.getlist('item_quantidade[]')
            valores_un = request.form.getlist('item_valor[]')
            tipos = request.form.getlist('item_tipo[]')

            if not (len(ids_enviados) == len(descricoes) == len(quantidades) == len(valores_un) == len(tipos)):
                raise ValueError('Formulário de itens desatualizado. Recarregue a página antes de editar.')
            preservados = set()
            total_pecas = 0.0
            total_mo = 0.0
            for i in range(len(descricoes)):
                if descricoes[i].strip():
                    qtd = float(quantidades[i]) if quantidades[i] else 1.0
                    
                    v_unit = limpar_moeda_segura(valores_un[i])
                    v_total_item = qtd * v_unit
                    
                    item_id = int(ids_enviados[i]) if ids_enviados[i] else None
                    if item_id and (item_id not in existentes or item_id in preservados):
                        raise ValueError('Item inválido ou repetido. Recarregue a página.')
                    if not isfinite(qtd) or qtd <= 0 or not isfinite(v_unit) or tipos[i] not in ('peca', 'servico'):
                        raise ValueError('Informe um tipo válido e quantidade maior que zero.')
                    item = existentes[item_id] if item_id else OSItem(os_id=id)
                    if item_id:
                        preservados.add(item_id)
                    item.tipo = tipos[i]
                    item.descricao = descricoes[i].upper().strip()
                    item.quantidade = qtd
                    item.valor_unitario = v_unit
                    item.valor_total = v_total_item
                    db.session.add(item)
                    if tipos[i] == 'peca': total_pecas += v_total_item
                    else: total_mo += v_total_item

            for item_id, item in existentes.items():
                if item_id not in preservados:
                    db.session.delete(item)

            desc_mo = limpar_moeda_segura(request.form.get('desconto_mao_de_obra')) or 0.0
            desc_pecas = limpar_moeda_segura(request.form.get('desconto_pecas')) or 0.0

            os_data.valor_total_pecas = total_pecas
            os_data.desconto_pecas = desc_pecas
            os_data.valor_total_mao_de_obra = total_mo
            os_data.desconto_mao_de_obra = desc_mo
            os_data.valor_geral = (total_pecas - desc_pecas) + (total_mo - desc_mo)

            db.session.commit()
            registrar_log('ordens_servico', id, 'UPDATE', f"OS #{id} editada")
            flash(f"OS #{id} atualizada com sucesso!")
            return redirect(url_for('os.listar_os'))

        except ValueError as e:
            db.session.rollback()
            flash(str(e), 'danger')
            return redirect(url_for('os.editar_os', id=id))
        except Exception as e:
            db.session.rollback()
            print(f"Erro ao editar OS: {e}")
            flash("Ocorreu um erro interno ao processar a requisição. Contate o suporte.", "danger")
            return redirect(url_for('os.editar_os', id=id))

    funcionarios_lista = Funcionario.query.filter_by(ativo=True).order_by(Funcionario.nome).all()
    return render_template('os/formulario.html', os=os_data, labels=LABELS_PAGAMENTO,
                           funcionarios=funcionarios_lista, possui_vinculos=possui_vinculos(os_data))

@os_bp.route('/finalizar/<int:id>', methods=['POST'])
@permission_required('os')
def finalizar_os(id):
    os_data = OrdensServico.query.get_or_404(id)
    
    if os_data.status == 'Cancelada':
        flash("Não é possível finalizar uma OS cancelada.", "danger")
        return redirect(url_for('os.listar_os'))
        
    if os_data.status == 'Finalizada':
        flash("Esta OS já se encontra finalizada.", "info")
        return redirect(url_for('os.listar_os'))

    if not os_data.data_saida_veiculo:
        flash("Erro: Não é possível finalizar a OS sem a Data de Saída preenchida.", "danger")
        return redirect(url_for('os.editar_os', id=id))

    try:
        os_data = bloquear_os(id, 'Aberta', 'Finalizada')
        if not os_data.data_saida_veiculo:
            raise ValueError('Preencha a Data de Saída antes de finalizar a OS.')
        cliente = (Cliente.query.filter_by(id=os_data.cliente_id)
                   .populate_existing().with_for_update().first())
        pendencias = validar_cadastro_completo(cliente)
        if pendencias:
            raise ValueError('Cadastro pendente. Complete o cadastro antes de finalizar: '
                             + ', '.join(pendencias) + '.')
        baixar_estoque(os_data)
        data_ref_str = request.form.get('data_referencia')
        data_referencia_val = (
            datetime.strptime(data_ref_str, '%Y-%m-%d').date() if data_ref_str else
            (os_data.data_finalizacao_anterior or get_local_time().date())
        )
        if os_data.fechamento:
            os_data.fechamento.data_referencia = data_referencia_val
        else:
            db.session.add(FechamentoOS(
                os_id=os_data.id, data_referencia=data_referencia_val,
                pagamento_metodo=LABELS_PAGAMENTO.get(os_data.forma_pagamento, os_data.forma_pagamento),
                obs_pagamento=os_data.chave_pix))
        log_os(os_data, 'STATUS', f"OS #{id} FINALIZADA")
        db.session.commit()
        flash(f"OS #{id} finalizada! Estoque atualizado automaticamente.", "success")
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')
        return redirect(url_for('os.editar_os', id=id))
    except Exception:
        db.session.rollback()
        flash("Ocorreu um erro interno ao finalizar a requisição. Nenhuma alteração foi salva.", "danger")
    return redirect(url_for('os.listar_os'))


@os_bp.route('/reabrir/<int:id>', methods=['POST'])
@admin_required
@permission_required('os')
def reabrir_os(id):
    OrdensServico.query.get_or_404(id)
    motivo = (request.form.get('motivo_reabertura') or '').strip()
    if not motivo or len(motivo) > 1000:
        flash('Informe o motivo da reabertura (até 1000 caracteres).', 'danger')
        return redirect(url_for('os.listar_os'))
    try:
        ordem = bloquear_os(id, 'Finalizada', 'Aberta')
        estornar_estoque(ordem)
        ordem.data_finalizacao_anterior = ordem.fechamento.data_referencia if ordem.fechamento else None
        ordem.reaberta_em = get_local_time()
        data_anterior = (ordem.data_finalizacao_anterior.strftime('%d/%m/%Y')
                         if ordem.data_finalizacao_anterior else 'não registrada')
        log_os(ordem, 'REABERTURA', f'OS #{id} reaberta. Data de fechamento anterior: '
               f'{data_anterior}. Motivo: {motivo}')
        vinculos = possui_vinculos(ordem)
        db.session.commit()
        flash(f'OS #{id} reaberta para edição. Fechamento anterior: {data_anterior}.', 'success')
        if vinculos:
            flash('Esta OS possui recebíveis, despesas ou comissões em folha. '
                  'Confira esses lançamentos após editar: seus valores não são atualizados automaticamente.', 'warning')
        return redirect(url_for('os.editar_os', id=id))
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')
    except Exception:
        db.session.rollback()
        flash('Não foi possível reabrir a OS. Nenhuma alteração foi salva.', 'danger')
    return redirect(url_for('os.listar_os'))

@os_bp.route('/visualizar/<int:id>')
@permission_required('os')
def visualizar_os(id):
    os_data = OrdensServico.query.get_or_404(id)
    return render_template('os/visualizar.html', os=os_data, labels=LABELS_PAGAMENTO)

@os_bp.route('/excluir/<int:id>', methods=['POST'])
@permission_required('os')
def excluir_os(id):
    os_data = OrdensServico.query.get_or_404(id)
    try:
        os_data = bloquear_os(id, os_data.status)
        if (os_data.status == 'Finalizada' or os_data.reaberta_em or possui_vinculos(os_data)
                or MovimentacaoEstoque.query.filter_by(os_id=id).first()):
            raise ValueError('OS com histórico de fechamento ou vínculos não pode ser excluída.')
        db.session.delete(os_data)
        db.session.commit()
        registrar_log('ordens_servico', id, 'DELETE', f"OS #{id} excluída")
        flash(f"Ordem de Serviço #{id} excluída!")
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao excluir: {e}")
        flash("Ocorreu um erro interno ao excluir a OS.", "danger")
    
    return redirect(url_for('os.listar_os'))

@os_bp.route('/cancelar/<int:id>', methods=['POST'])
@permission_required('os')
def cancelar_os(id):
    os_data = OrdensServico.query.get_or_404(id)
    
    if os_data.status == 'Finalizada':
        flash("Erro: Não é possível cancelar uma OS que já foi Finalizada.", "danger")
        return redirect(url_for('os.listar_os'))
        
    motivo = request.form.get('motivo_cancelamento')
    if not motivo:
        flash("O motivo do cancelamento é obrigatório!")
        return redirect(url_for('os.editar_os', id=id))
        
    try:
        os_data = bloquear_os(id, 'Aberta', 'Cancelada')
        os_data.motivo_cancelamento = motivo
        os_data.cancelado_por_id = current_user.id
        log_os(os_data, 'CANCEL', f"OS #{id} CANCELADA")
        db.session.commit()
        flash(f"Ordem de Serviço #{id} cancelada com sucesso.")
    except ValueError as e:
        db.session.rollback()
        flash(str(e), 'danger')
    except Exception:
        db.session.rollback()
        flash('Não foi possível cancelar a OS.', 'danger')
    return redirect(url_for('os.listar_os'))

@os_bp.route('/alterar_data_fechamento/<int:id>', methods=['POST'])
@permission_required('os')
def alterar_data_fechamento(id):
    os_data = OrdensServico.query.get_or_404(id)
    
    if os_data.status != 'Finalizada':
        flash("Apenas OS finalizadas podem ter suas datas alteradas.", "danger")
        return redirect(url_for('os.listar_os'))

    try:
        os_data = bloquear_os(id, 'Finalizada')
        nova_data_ref_str = request.form.get('nova_data_referencia')
        nova_data_saida_str = request.form.get('nova_data_saida')
        
        if nova_data_ref_str:
            nova_data_ref = datetime.strptime(nova_data_ref_str, '%Y-%m-%d').date()
            if os_data.fechamento:
                os_data.fechamento.data_referencia = nova_data_ref
            else:
                # Caso a OS tenha sido finalizada sem fechamento criado (improvável no fluxo normal)
                fechamento = FechamentoOS(
                    os_id=os_data.id,
                    data_referencia=nova_data_ref,
                    pagamento_metodo=LABELS_PAGAMENTO.get(os_data.forma_pagamento, os_data.forma_pagamento),
                    obs_pagamento=os_data.chave_pix
                )
                db.session.add(fechamento)

        if nova_data_saida_str:
            nova_data_saida = datetime.strptime(nova_data_saida_str, '%Y-%m-%d').date()
            os_data.data_saida_veiculo = nova_data_saida

        db.session.commit()
        registrar_log('ordens_servico', id, 'UPDATE', f"Data de fechamento/saída da OS #{id} alterada")
        flash(f"Datas da OS #{id} atualizadas com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao alterar data de fechamento da OS: {e}")
        flash("Ocorreu um erro interno ao alterar as datas.", "danger")
        
    return redirect(url_for('os.listar_os'))

@os_bp.route('/api/buscar')
@permission_required('os')
def buscar_api():
    termo = request.args.get('q', '')
    if not termo: return jsonify([])
    query = OrdensServico.query.join(Cliente).filter(OrdensServico.status != 'Cancelada')
    if termo.isdigit():
        query = query.filter((OrdensServico.id == int(termo)) | (Cliente.rg_cnpj.ilike(f'%{termo}%')))
    else:
        query = query.filter(Cliente.nome.ilike(f'%{termo}%'))
    resultados = query.order_by(OrdensServico.id.desc()).limit(10).all()
    return jsonify([{
        'id': o.id, 
        'cliente': o.cliente.nome, 
        'data': o.data_emissao.strftime('%d/%m/%Y'), 
        'valor': float(o.valor_geral)
    } for o in resultados])
