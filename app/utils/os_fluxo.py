"""Operações de OS; o chamador confirma ou reverte a transação inteira."""
from decimal import Decimal
from flask import request
from flask_login import current_user
from sqlalchemy import select, update
from app.models import (db, OrdensServico, ProdutoServico, MovimentacaoEstoque,
                        LogSistema, ComissaoFolha, get_local_time)


def bloquear_os(os_id, esperado, destino=None):
    # UPDATE condicional também serializa escritores no SQLite. No MySQL,
    # a trava da linha permanece até commit/rollback (inclusive edição).
    resultado = db.session.execute(
        update(OrdensServico).where(OrdensServico.id == os_id,
                                   OrdensServico.status == esperado)
        .values(status=destino or esperado),
        execution_options={'synchronize_session': False})
    if resultado.rowcount != 1:
        raise ValueError('O status desta OS mudou. Atualize a página e tente novamente.')
    ordem = db.session.get(OrdensServico, os_id)
    db.session.refresh(ordem)
    return ordem


def log_os(ordem, acao, descricao):
    # Não usar registrar_log aqui: ele realiza um commit independente.
    db.session.add(LogSistema(usuario_id=current_user.id, tabela_afetada='ordens_servico',
                             registro_id=ordem.id, acao=acao, descricao=descricao,
                             ip_address=request.remote_addr, data_hora=get_local_time()))


def possui_vinculos(ordem):
    return bool(ordem.recebiveis_vinculados or ordem.despesas_vinculadas or
                ComissaoFolha.query.filter_by(os_id=ordem.id).first())


def baixar_estoque(ordem):
    totais = {}
    for item in ordem.os_itens:
        if item.tipo != 'peca':
            continue
        quantidade = Decimal(item.quantidade)
        if not quantidade.is_finite() or quantidade <= 0:
            raise ValueError('As quantidades das peças devem ser maiores que zero.')
        # cancelado significa apenas desconsiderado no relatório.
        produtos = ProdutoServico.query.filter(
            ProdutoServico.descricao.ilike(item.descricao.strip()),
            ProdutoServico.tipo == 'peca').all()
        if len(produtos) > 1:
            raise ValueError(f'Cadastro ambíguo da peça {item.descricao}. Revise o catálogo.')
        if produtos:
            pid = produtos[0].id
            totais[pid] = totais.get(pid, Decimal('0')) + quantidade

    for pid, quantidade in sorted(totais.items()):
        resultado = db.session.execute(update(ProdutoServico).where(
            ProdutoServico.id == pid, ProdutoServico.quantidade_atual >= quantidade
        ).values(quantidade_atual=ProdutoServico.quantidade_atual - quantidade),
            execution_options={'synchronize_session': False})
        if resultado.rowcount != 1:
            raise ValueError('Estoque insuficiente para as quantidades totais da OS. Revise as peças.')
        db.session.add(MovimentacaoEstoque(
            os_id=ordem.id, produto_id=pid, usuario_id=current_user.id,
            tipo='SAIDA', quantidade=quantidade,
            motivo=f'VENDA AUTOMÁTICA NA OS #{ordem.id}'))
    ordem.estoque_controlado = True


def estornar_estoque(ordem):
    motivo = f'VENDA AUTOMÁTICA NA OS #{ordem.id}'
    legadas = MovimentacaoEstoque.query.filter_by(os_id=None, motivo=motivo).all()
    if not ordem.estoque_controlado:
        finais = LogSistema.query.filter_by(tabela_afetada='ordens_servico',
            registro_id=ordem.id, acao='STATUS', descricao=f'OS #{ordem.id} FINALIZADA').count()
        # Não inventar saldo para OS antiga com histórico ausente ou ambíguo.
        if finais != 1 or (not legadas and any(i.tipo == 'peca' for i in ordem.os_itens)):
            raise ValueError('OS antiga sem histórico de estoque suficiente para reabertura automática. '
                             'Solicite a conferência das movimentações ao suporte; nenhum saldo foi alterado.')
    elif legadas:
        raise ValueError('Há movimentações antigas sem vínculo nesta OS. Solicite conferência ao suporte.')
    for movimento in legadas:
        if (movimento.motivo != motivo or movimento.tipo != 'SAIDA'
                or movimento.quantidade <= 0 or movimento.estorno_de_id):
            raise ValueError('Histórico de estoque inconsistente. Solicite conferência ao suporte.')
        movimento.os_id = ordem.id
    db.session.flush()
    estornadas = select(MovimentacaoEstoque.estorno_de_id).where(
        MovimentacaoEstoque.estorno_de_id.isnot(None))
    saidas = MovimentacaoEstoque.query.filter(
        MovimentacaoEstoque.os_id == ordem.id,
        MovimentacaoEstoque.tipo == 'SAIDA',
        MovimentacaoEstoque.estorno_de_id.is_(None),
        ~MovimentacaoEstoque.id.in_(estornadas)).order_by(
            MovimentacaoEstoque.produto_id, MovimentacaoEstoque.id).all()
    for movimento in saidas:
        if movimento.quantidade <= 0:
            raise ValueError('Quantidade inválida no histórico de estoque.')
        resultado = db.session.execute(update(ProdutoServico).where(
            ProdutoServico.id == movimento.produto_id,
            ProdutoServico.quantidade_atual.isnot(None)
        ).values(quantidade_atual=ProdutoServico.quantidade_atual + movimento.quantidade),
            execution_options={'synchronize_session': False})
        if resultado.rowcount != 1:
            raise ValueError('Produto do histórico indisponível. Solicite conferência ao suporte.')
        db.session.add(MovimentacaoEstoque(
            os_id=ordem.id, estorno_de_id=movimento.id, produto_id=movimento.produto_id,
            usuario_id=current_user.id, tipo='ENTRADA', quantidade=movimento.quantidade,
            motivo=f'ESTORNO POR REABERTURA DA OS #{ordem.id}'))
    ordem.estoque_controlado = True
