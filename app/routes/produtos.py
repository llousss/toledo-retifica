from app.utils.duplicidade import verificar_duplicidade
from flask import Blueprint, render_template, request, redirect, url_for, flash, jsonify
from app.models import ProdutoServico, MovimentacaoEstoque, db
from app.utils.decorators import permission_required 
from app.utils.helpers import registrar_log
from app.utils.precificacao import precificar_catalogo
from flask_login import current_user
from decimal import Decimal
from sqlalchemy import desc, or_, and_ # or_/and_ para buscas e filtros flexíveis

produtos_bp = Blueprint('produtos', __name__)


@produtos_bp.route('/')
@permission_required('produtos')
def listar():
    """Lista unificada do catálogo com suporte a filtros de busca e categoria."""
    # Captura os argumentos da URL enviados pelo botão FILTRAR
    termo = request.args.get('q', '').strip()
    categoria_texto = request.args.get('categoria', '')

    query = ProdutoServico.query

    # Filtro de Busca (ID ou Descrição)
    if termo:
        if termo.startswith('#') and termo[1:].isdigit():
            query = query.filter(ProdutoServico.id == int(termo[1:]))
        elif termo.isdigit():
            query = query.filter(or_(ProdutoServico.id == int(termo), ProdutoServico.descricao.ilike(f'%{termo}%')))
        else:
            query = query.filter(ProdutoServico.descricao.ilike(f'%{termo}%'))

    # Filtro de Categoria (Mapeia o texto do Select para o valor do Banco)
    if categoria_texto:
        mapa_tipos = {'Peça': 'peca', 'Serviço': 'servico'}
        tipo_banco = mapa_tipos.get(categoria_texto)
        if tipo_banco:
            query = query.filter(ProdutoServico.tipo == tipo_banco)

    itens = query.order_by(ProdutoServico.descricao.asc()).all()
    
    return render_template('produtos/lista.html', 
                            itens=itens, 
                            termo_sel=termo, 
                            categoria_sel=categoria_texto)

@produtos_bp.route('/novo', methods=['POST'])
@permission_required('produtos')
@verificar_duplicidade('catalogo')
def novo():
    """Cadastra novo item com configurações iniciais de estoque."""
    try:
        tipo = request.form.get('tipo')
        descricao = request.form.get('descricao').upper().strip()
        custo, percentual, valor_limpo = precificar_catalogo(request.form, tipo)
        
        estoque_min = Decimal(request.form.get('estoque_minimo') or 0)
        unidade = request.form.get('unidade_medida') or 'UN'
        quantidade_ini = Decimal(request.form.get('quantidade_inicial') or 0)

        novo_item = ProdutoServico(
            tipo=tipo,
            descricao=descricao,
            valor_unitario=valor_limpo,
            valor_custo=custo,
            percentual_venda=percentual,
            estoque_minimo=estoque_min,
            unidade_medida=unidade,
            quantidade_atual=quantidade_ini
        )
        db.session.add(novo_item)
        db.session.flush()
        
        if quantidade_ini > 0:
            mov = MovimentacaoEstoque(
                produto_id=novo_item.id,
                usuario_id=current_user.id,
                tipo='ENTRADA',
                quantidade=quantidade_ini,
                motivo='SALDO INICIAL NO CADASTRO'
            )
            db.session.add(mov)

        db.session.commit()

        registrar_log('produtos_servicos', novo_item.id, 'INSERT', f"Cadastrou {tipo}: {descricao}")
        flash(f"Item cadastrado com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao cadastrar: {e}", "danger")
        
    return redirect(url_for('produtos.listar'))

@produtos_bp.route('/editar/<int:id>', methods=['POST'])
@permission_required('produtos')
def editar(id):
    """Edita dados básicos e alertas de estoque."""
    item = ProdutoServico.query.get_or_404(id)
    try:
        custo, percentual, venda = precificar_catalogo(request.form, item.tipo)
        item.descricao = request.form.get('descricao').upper().strip()
        item.valor_unitario = venda
        item.valor_custo = custo
        item.percentual_venda = percentual
        item.estoque_minimo = Decimal(request.form.get('estoque_minimo') or 0)
        item.unidade_medida = request.form.get('unidade_medida') or 'UN'
        
        db.session.commit()
        registrar_log('produtos_servicos', id, 'UPDATE', f"Editou item #{id}: {item.descricao}")
        flash("Item atualizado com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro ao editar: {e}", "danger")
        
    return redirect(url_for('produtos.listar'))

@produtos_bp.route('/estoque')
@permission_required('produtos')
def listar_estoque():
    """Visualização focada apenas em PEÇAS, com busca por peça e filtro por status."""
    termo = request.args.get('q', '').strip()
    status = request.args.get('status', '')

    base = ProdutoServico.query.filter_by(tipo='peca')
    # Os cards de resumo continuam mostrando o estoque inteiro, independente do filtro.
    todos = base.all()

    query = base
    if termo:
        if termo.startswith('#') and termo[1:].isdigit():
            query = query.filter(ProdutoServico.id == int(termo[1:]))
        elif termo.isdigit():
            query = query.filter(or_(ProdutoServico.id == int(termo), ProdutoServico.descricao.ilike(f'%{termo}%')))
        else:
            query = query.filter(ProdutoServico.descricao.ilike(f'%{termo}%'))

    # Mesmas regras do badge de status da tabela.
    qtd, minimo = ProdutoServico.quantidade_atual, ProdutoServico.estoque_minimo
    filtros_status = {
        'esgotado': qtd <= 0,
        'abaixo': and_(qtd > 0, qtd < minimo),
        'normal': and_(qtd > 0, qtd >= minimo),
    }
    if status in filtros_status:
        query = query.filter(filtros_status[status])
    else:
        status = ''

    itens = query.order_by(ProdutoServico.descricao.asc()).all()
    return render_template('produtos/estoque.html', itens=itens, todos=todos,
                           termo_sel=termo, status_sel=status)

def _voltar_estoque():
    """Volta para o estoque mantendo a busca/filtro que estava aplicado."""
    return redirect(url_for('produtos.listar_estoque',
                            q=request.form.get('filtro_q') or None,
                            status=request.form.get('filtro_status') or None))

@produtos_bp.route('/estoque/movimentar/<int:id>', methods=['POST'])
@permission_required('produtos')
def movimentar_estoque(id):
    """Realiza entrada ou saída manual de peças."""
    produto = ProdutoServico.query.get_or_404(id)
    try:
        tipo_mov = request.form.get('tipo_movimento') 
        qtd = Decimal(request.form.get('quantidade') or 0)
        motivo = request.form.get('motivo').upper().strip()

        if tipo_mov not in ('ENTRADA', 'SAIDA') or not qtd.is_finite() or qtd <= 0:
            raise ValueError('Informe entrada/saída e quantidade maior que zero.')
        query = ProdutoServico.query.filter_by(id=id)
        if tipo_mov == 'SAIDA':
            query = query.filter(ProdutoServico.quantidade_atual >= qtd)
        delta = qtd if tipo_mov == 'ENTRADA' else -qtd
        # Soma no banco evita sobrescrever um estorno/finalização concorrente.
        if query.update({ProdutoServico.quantidade_atual: ProdutoServico.quantidade_atual + delta},
                        synchronize_session=False) != 1:
            db.session.rollback()
            flash('Estoque insuficiente ou produto indisponível.', 'warning')
            return _voltar_estoque()

        nova_mov = MovimentacaoEstoque(
            produto_id=produto.id,
            usuario_id=current_user.id,
            tipo=tipo_mov,
            quantidade=qtd,
            motivo=motivo
        )
        db.session.add(nova_mov)
        db.session.commit()

        registrar_log('movimentacoes_estoque', nova_mov.id, 'INSERT', f"{tipo_mov} de {qtd} em {produto.descricao}")
        flash("Movimentação de estoque realizada!", "success")
    except Exception as e:
        db.session.rollback()
        flash(f"Erro na movimentação: {e}", "danger")

    return _voltar_estoque()

@produtos_bp.route('/estoque/historico')
@permission_required('produtos')
def historico_estoque():
    """Relatório detalhado de todas as entradas e saídas de estoque."""
    query = MovimentacaoEstoque.query.join(ProdutoServico)
    
    produto_id = request.args.get('produto_id', type=int)
    tipo = request.args.get('tipo')
    
    if produto_id:
        query = query.filter(MovimentacaoEstoque.produto_id == produto_id)
    if tipo in ['ENTRADA', 'SAIDA']:
        query = query.filter(MovimentacaoEstoque.tipo == tipo)
        
    movimentacoes = query.order_by(desc(MovimentacaoEstoque.data_hora)).all()
    produtos = ProdutoServico.query.filter_by(tipo='peca').order_by(ProdutoServico.descricao.asc()).all()
    
    return render_template('produtos/historico_estoque.html', 
                            movimentacoes=movimentacoes, 
                            produtos=produtos,
                            produto_id_sel=produto_id,
                            tipo_sel=tipo)

@produtos_bp.route('/excluir/<int:id>', methods=['POST'])
@permission_required('produtos')
def excluir(id):
    item = ProdutoServico.query.filter_by(id=id).populate_existing().with_for_update().first_or_404()
    descricao_log = item.descricao
    try:
        historico_os = MovimentacaoEstoque.query.filter(
            MovimentacaoEstoque.produto_id == id,
            db.or_(MovimentacaoEstoque.os_id.isnot(None),
                   MovimentacaoEstoque.motivo.like('VENDA AUTOMÁTICA NA OS #%'))
        ).with_for_update().first()
        if historico_os:
            db.session.rollback()
            flash('Este produto possui histórico de estoque de OS e não pode ser excluído.', 'warning')
            return redirect(url_for('produtos.listar'))
        db.session.delete(item)
        db.session.commit()
        registrar_log('produtos_servicos', id, 'DELETE', f"Excluiu item #{id}: {descricao_log}")
        flash("Item removido do catálogo.")
    except Exception:
        db.session.rollback()
        flash("Erro ao excluir: Este item pode estar vinculado a uma OS ou movimentação de estoque.")
        
    return redirect(url_for('produtos.listar'))

@produtos_bp.route('/api/buscar')
@permission_required('produtos')
def buscar_api():
    termo = request.args.get('q', '')
    tipo = request.args.get('tipo', '') 
    
    query = ProdutoServico.query
    if tipo:
        query = query.filter_by(tipo=tipo)
    
    if termo:
        if termo.isdigit():
            query = query.filter((ProdutoServico.id == int(termo)) | (ProdutoServico.descricao.ilike(f'%{termo}%')))
        else:
            query = query.filter(ProdutoServico.descricao.ilike(f'%{termo}%'))
    
    resultados = query.order_by(ProdutoServico.descricao.asc()).limit(15).all()
    
    return jsonify([{
        'id': i.id,
        'descricao': i.descricao,
        'tipo': i.tipo,
        'valor': float(i.valor_unitario),
        'saldo': float(i.quantidade_atual or 0),
        'unidade': i.unidade_medida
    } for i in resultados])

@produtos_bp.route('/api/get/<int:id>')
@permission_required('produtos')
def get_item_by_id(id):
    item = ProdutoServico.query.get(id)
    if not item:
        return jsonify({'erro': 'Item não encontrado'}), 404
        
    return jsonify({
        'id': item.id,
        'descricao': item.descricao,
        'valor': float(item.valor_unitario),
        'tipo': item.tipo,
        'saldo': float(item.quantidade_atual or 0)
    })
