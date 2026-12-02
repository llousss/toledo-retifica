"""Agregações financeiras compartilhadas pelos relatórios da Central de Relatórios.

As três fontes de números (lucro estimado do Fechamento Financeiro, gastos fixos do
Custo Operacional e compras de insumos) ficam concentradas aqui para que o Fechamento
Financeiro, o Custo Operacional, as Compras de Insumos e a planilha de Faturamento
Líquido nunca divirjam entre si.

Toda a aritmética é feita em ``Decimal`` — as colunas de valor do banco são ``Numeric``
e misturar com ``float`` introduziria erro de arredondamento nos totais.
"""

import calendar
from datetime import date
from decimal import Decimal

from sqlalchemy import extract, or_
from sqlalchemy.orm import joinedload

from app.models import CompraCartao, ContasPagar, FechamentoOS, GastoFixo, OrdensServico, Recebiveis, db

ZERO = Decimal('0')

MESES_PT = [
    'Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho',
    'Julho', 'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'
]


def _dec(valor):
    """Converte qualquer valor vindo do banco (ou ``None``) para ``Decimal``."""
    if valor is None:
        return ZERO
    if isinstance(valor, Decimal):
        return valor
    return Decimal(str(valor))


def somar(valores):
    """Soma em ``Decimal``, devolvendo ``Decimal('0')`` para sequências vazias."""
    total = ZERO
    for valor in valores:
        total += _dec(valor)
    return total


# --- LUCRO ESTIMADO (FECHAMENTO FINANCEIRO) ---

def query_fechamentos_finalizados(ano=None, mes=None):
    """Query base do Fechamento Financeiro: OS finalizadas, competência por
    ``FechamentoOS.data_referencia``."""
    query = FechamentoOS.query.join(OrdensServico).filter(OrdensServico.status == 'Finalizada')
    if ano:
        query = query.filter(extract('year', FechamentoOS.data_referencia) == int(ano))
    if mes:
        query = query.filter(extract('month', FechamentoOS.data_referencia) == int(mes))
    return query


def total_lucro_estimado_mes(ano, mes=None):
    """Soma da property ``FechamentoOS.lucro_estimado`` na competência informada."""
    fechamentos = query_fechamentos_finalizados(ano, mes).options(
        joinedload(FechamentoOS.ordem).joinedload(OrdensServico.os_itens)
    ).all()
    return somar(f.lucro_estimado for f in fechamentos)


# --- GASTOS FIXOS (CUSTO OPERACIONAL) ---

def separar_contas_gasto_fixo(ano=None, mes=None):
    """Contas a pagar marcadas como gasto fixo, na competência do vencimento, separadas
    em ``(contadas, repetidas)``.

    Parcelas do mesmo lançamento recorrente/parcelado (mesmo ``grupo_id``) contam uma
    única vez no período — o gasto fixo é o valor mensal, não a soma das parcelas. As
    parcelas descartadas voltam em ``repetidas`` para a tela de detalhe explicar a
    diferença em relação ao Contas a Pagar.
    """
    query = ContasPagar.query.filter(ContasPagar.is_gasto_fixo.is_(True))
    if ano:
        query = query.filter(extract('year', ContasPagar.data_vencimento) == int(ano))
    if mes:
        query = query.filter(extract('month', ContasPagar.data_vencimento) == int(mes))

    contadas = []
    repetidas = []
    grupos_vistos = set()
    for conta in query.order_by(ContasPagar.data_vencimento.asc(), ContasPagar.id.asc()).all():
        if conta.grupo_id:
            if conta.grupo_id in grupos_vistos:
                repetidas.append(conta)
                continue
            grupos_vistos.add(conta.grupo_id)
        contadas.append(conta)
    return contadas, repetidas


def contas_gasto_fixo(ano=None, mes=None):
    """Contas a pagar marcadas como gasto fixo que contam no período (ver
    ``separar_contas_gasto_fixo``)."""
    return separar_contas_gasto_fixo(ano, mes)[0]


def gastos_fixos_manuais(ano=None, mes=None):
    """Gastos fixos cadastrados à mão, aplicáveis à competência informada.

    Um ``GastoFixo`` é um valor mensal recorrente e não tem competência própria: vale
    para todos os meses a partir do seu cadastro. Por isso ele **não** é aplicado a meses
    anteriores ao ``criado_em`` — do contrário, cadastrar um gasto hoje mudaria
    retroativamente o resultado de meses já fechados. Sem competência informada
    (visão "todos os períodos"), todos os cadastros entram.
    """
    gastos = GastoFixo.query.order_by(GastoFixo.descricao.asc()).all()
    if not (ano and mes):
        return gastos
    competencia = (int(ano), int(mes))
    return [
        g for g in gastos
        if not g.criado_em or (g.criado_em.year, g.criado_em.month) <= competencia
    ]


def total_gastos_fixos_mes(ano, mes=None):
    """Gastos fixos do período: cadastros manuais vigentes + contas a pagar marcadas."""
    return (
        somar(g.valor for g in gastos_fixos_manuais(ano, mes))
        + somar(c.valor for c in contas_gasto_fixo(ano, mes))
    )


# --- COMPRAS DE INSUMOS ---

def contas_insumo(ano=None, mes=None, excluir_gasto_fixo=False):
    """Contas a pagar marcadas como insumo, na competência do vencimento.

    Diferente dos gastos fixos, aqui **não** se deduplica por ``grupo_id``: cada parcela
    de uma compra parcelada é um desembolso real do seu próprio mês.

    ``excluir_gasto_fixo`` aplica a regra de precedência da dupla marcação (ver
    ``total_insumos_mes``).
    """
    query = ContasPagar.query.filter(ContasPagar.is_insumo.is_(True))
    if excluir_gasto_fixo:
        # Precedência da dupla marcação: uma conta marcada como gasto fixo E insumo é
        # contada uma única vez, na coluna de gastos fixos, para não ser subtraída duas
        # vezes do resultado consolidado.
        query = query.filter(ContasPagar.is_gasto_fixo.is_(False))
    if ano:
        query = query.filter(extract('year', ContasPagar.data_vencimento) == int(ano))
    if mes:
        query = query.filter(extract('month', ContasPagar.data_vencimento) == int(mes))
    return query.order_by(ContasPagar.data_vencimento.asc(), ContasPagar.id.asc()).all()


def competencia_compra_cartao(compra):
    """``(ano, mes)`` da fatura em que a parcela do cartão é cobrada.

    Mesmo ciclo do filtro da tela de Cartões: com ``dia_vencimento`` definido, a fatura
    do mês M reúne as compras do dia seguinte ao vencimento de M-1 até o vencimento de M
    — uma compra feita depois do vencimento cai na fatura do mês seguinte. Sem dia de
    vencimento, vale o mês corrido da ``data_compra``.
    """
    data = compra.data_compra
    dia_vencimento = compra.cartao.dia_vencimento if compra.cartao else None
    if not dia_vencimento:
        return data.year, data.month
    ultimo_dia = calendar.monthrange(data.year, data.month)[1]
    if data <= date(data.year, data.month, min(dia_vencimento, ultimo_dia)):
        return data.year, data.month
    if data.month == 12:
        return data.year + 1, 1
    return data.year, data.month + 1


def compras_cartao_fatura(ano=None, mes=None, apenas_insumo=False):
    """Parcelas de cartão na competência da fatura (todas, ou só as marcadas como insumo).

    Cada ``CompraCartao`` já é uma parcela própria (a compra parcelada gera uma linha por
    mês), então entra com ``valor_parcela`` na fatura em que é cobrada — o mesmo critério
    do Contas a Pagar, em que cada parcela conta no mês do seu vencimento. O cartão não
    gera conta a pagar nem entra no Custo Operacional, por isso não há dupla contagem.
    """
    query = CompraCartao.query.options(joinedload(CompraCartao.cartao))
    if apenas_insumo:
        query = query.filter(CompraCartao.is_insumo.is_(True))
    if ano:
        # A fatura de janeiro pode conter compras feitas no fim de dezembro anterior.
        query = query.filter(CompraCartao.data_compra >= date(int(ano) - 1, 12, 1),
                             CompraCartao.data_compra <= date(int(ano), 12, 31))
    compras = []
    for compra in query.order_by(CompraCartao.data_compra.asc(), CompraCartao.id.asc()).all():
        ano_comp, mes_comp = competencia_compra_cartao(compra)
        if ano and ano_comp != int(ano):
            continue
        if mes and mes_comp != int(mes):
            continue
        compras.append(compra)
    return compras


def compras_cartao_insumo(ano=None, mes=None):
    """Parcelas de cartão marcadas como insumo, na competência da fatura."""
    return compras_cartao_fatura(ano, mes, apenas_insumo=True)


def total_fatura_cartao_mes(ano, mes=None):
    """Fatura inteira do cartão no período: soma de todas as parcelas cobradas, de
    todos os cartões — o mesmo "Total parcelas" da tela de Cartões de Crédito."""
    return somar(c.valor_parcela for c in compras_cartao_fatura(ano, mes))


def lancamentos_insumo(ano=None, mes=None, excluir_gasto_fixo=False):
    """Todas as compras de insumo da competência, das duas origens, em linhas uniformes.

    Contas a pagar entram pelo vencimento; parcelas de cartão, pela fatura. Cada linha
    traz ``origem`` (``'conta'`` ou ``'cartao'``) para a tela distinguir a fonte.
    """
    linhas = []
    for conta in contas_insumo(ano, mes, excluir_gasto_fixo):
        linhas.append({
            'origem': 'conta',
            'id': conta.id,
            'descricao': conta.cedente,
            'data': conta.data_vencimento,
            'ano': conta.data_vencimento.year,
            'mes': conta.data_vencimento.month,
            'valor': _dec(conta.valor),
            'tipo_pgto': conta.tipo_pgto,
            'status': conta.status,
            'cartao_id': None,
            'cartao_nome': None,
            'parcela': None,
        })
    for compra in compras_cartao_insumo(ano, mes):
        ano_comp, mes_comp = competencia_compra_cartao(compra)
        linhas.append({
            'origem': 'cartao',
            'id': compra.id,
            'descricao': compra.local_compra,
            'data': compra.data_compra,
            'ano': ano_comp,
            'mes': mes_comp,
            'valor': _dec(compra.valor_parcela),
            'tipo_pgto': 'Cartão de Crédito',
            'status': None,
            'cartao_id': compra.cartao_id,
            'cartao_nome': compra.cartao.nome if compra.cartao else None,
            'parcela': f"{compra.parcela_atual}/{compra.total_parcelas}",
        })
    linhas.sort(key=lambda l: (l['ano'], l['mes'], l['data'], l['origem'], l['id']))
    return linhas


def total_insumos_mes(ano, mes=None, excluir_gasto_fixo=False):
    """Soma das compras de insumo da competência informada (contas a pagar + cartão)."""
    return somar(l['valor'] for l in lancamentos_insumo(ano, mes, excluir_gasto_fixo))


# --- ENTRADAS E SAÍDAS (FATURAMENTO LÍQUIDO) ---

def recebiveis_recebidos(ano=None, mes=None):
    """Recebíveis (boleto, pix, cheque e cartão) já marcados como ``Recebido``.

    O sistema não guarda a data em que o valor entrou, só o vencimento, então a
    competência é o mês do vencimento — o mesmo filtro da tela Recebíveis.
    """
    query = Recebiveis.query.filter(Recebiveis.status == 'Recebido')
    if ano:
        query = query.filter(extract('year', Recebiveis.data_vencimento) == int(ano))
    if mes:
        query = query.filter(extract('month', Recebiveis.data_vencimento) == int(mes))
    return query.order_by(Recebiveis.data_vencimento.asc(), Recebiveis.id.asc()).all()


def entradas_mes(ano, mes=None):
    """Entradas do período: total, subtotal por tipo de recebível e os recebíveis que
    formam esses valores (``itens``)."""
    itens = recebiveis_recebidos(ano, mes)
    por_tipo = {}
    for r in itens:
        tipo = (r.tipo or '').lower()
        por_tipo[tipo] = por_tipo.get(tipo, ZERO) + _dec(r.valor)
    return {'total': somar(por_tipo.values()), 'por_tipo': por_tipo, 'itens': itens}


def contas_pagas(ano=None, mes=None):
    """Contas a pagar com status ``Pago``, na competência do vencimento — o mesmo filtro
    da tela Contas a Pagar com status Pago.

    Não se deduplica por ``grupo_id``: cada parcela paga é um desembolso real do seu mês.
    """
    query = ContasPagar.query.filter(ContasPagar.status == 'Pago')
    if ano:
        query = query.filter(extract('year', ContasPagar.data_vencimento) == int(ano))
    if mes:
        query = query.filter(extract('month', ContasPagar.data_vencimento) == int(mes))
    return query.order_by(ContasPagar.data_vencimento.asc(), ContasPagar.id.asc()).all()


def saidas_mes(ano, mes=None):
    """Saídas do período: somente as contas a pagar pagas (ver ``contas_pagas``).

    A composição separa as contas pela marcação: gasto fixo, insumo e outras. Uma conta
    marcada como gasto fixo e insumo entra só em ``contas_fixas``. Gastos fixos
    cadastrados à mão e a fatura do cartão **não** entram — não são contas a pagar.

    Cada subtotal é a soma exata das linhas devolvidas em ``itens``, para que a tela de
    detalhe do mês nunca divirja da planilha.
    """
    contas_fixas_itens, insumo_itens, outras_itens = [], [], []
    for conta in contas_pagas(ano, mes):
        if conta.is_gasto_fixo:
            contas_fixas_itens.append(conta)
        elif conta.is_insumo:
            insumo_itens.append(conta)
        else:
            outras_itens.append(conta)

    contas_fixas = somar(c.valor for c in contas_fixas_itens)
    insumo = somar(c.valor for c in insumo_itens)
    outras = somar(c.valor for c in outras_itens)
    return {
        'contas_fixas': contas_fixas,
        'insumo': insumo,
        'outras': outras,
        'total': contas_fixas + insumo + outras,
        'itens': {
            'contas_fixas': contas_fixas_itens,
            'insumo': insumo_itens,
            'outras': outras_itens,
        },
    }


def composicao_mes(ano, mes):
    """Tudo o que forma a linha do mês na planilha de Faturamento Líquido.

    Além das entradas e saídas com seus lançamentos, devolve em ``fora_da_soma`` os
    registros do mês que aparecem nas telas de origem mas **não** entram no cálculo, cada
    um pela sua regra — é o que costuma explicar a diferença numa conferência manual.
    """
    entradas = entradas_mes(ano, mes)
    saidas = saidas_mes(ano, mes)

    nao_recebidos = Recebiveis.query.filter(
        or_(Recebiveis.status != 'Recebido', Recebiveis.status.is_(None)),
        extract('year', Recebiveis.data_vencimento) == int(ano),
        extract('month', Recebiveis.data_vencimento) == int(mes),
    ).all()
    nao_pagas = ContasPagar.query.filter(
        or_(ContasPagar.status != 'Pago', ContasPagar.status.is_(None)),
        extract('year', ContasPagar.data_vencimento) == int(ano),
        extract('month', ContasPagar.data_vencimento) == int(mes),
    ).order_by(ContasPagar.data_vencimento.asc(), ContasPagar.id.asc()).all()

    return {
        'entradas': entradas,
        'saidas': saidas,
        'total': entradas['total'] - saidas['total'],
        'fora_da_soma': {
            # Recebíveis do mês ainda não marcados como Recebido.
            'nao_recebidos': nao_recebidos,
            'nao_recebidos_total': somar(r.valor for r in nao_recebidos),
            # Contas a pagar do mês ainda não marcadas como Pago.
            'nao_pagas': nao_pagas,
            'nao_pagas_total': somar(c.valor for c in nao_pagas),
        },
    }


# --- ANOS DISPONÍVEIS ---

def anos_disponiveis_financeiro(ano_atual=None):
    """Anos com movimento: fechamentos de OS, contas a pagar, cartão e recebíveis recebidos."""
    anos = set()
    for (ano,) in db.session.query(extract('year', FechamentoOS.data_referencia)).distinct().all():
        if ano:
            anos.add(int(ano))
    for (ano,) in db.session.query(extract('year', ContasPagar.data_vencimento)).distinct().all():
        if ano:
            anos.add(int(ano))
    for (ano,) in db.session.query(extract('year', CompraCartao.data_compra)).distinct().all():
        if ano:
            anos.add(int(ano))
    for (ano,) in db.session.query(extract('year', Recebiveis.data_vencimento)).filter(
            Recebiveis.status == 'Recebido').distinct().all():
        if ano:
            anos.add(int(ano))
    if ano_atual:
        anos.add(int(ano_atual))
    return sorted(anos, reverse=True)
