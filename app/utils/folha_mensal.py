"""Total mensal da folha de pagamento, compartilhado pelo Dashboard e pela Folha de Pagamento.

O card "Folha Mensal" do Dashboard e o "Subtotal do Funcionário" da tela Folha de
Pagamento usam a mesma query (``query_folha``), para que a soma dos subtotais de todos os
funcionários seja sempre igual ao total do Dashboard.

Regras do total mensal:

- **Competência pela quinzena de referência.** O lançamento guarda apenas a data de
  pagamento e o tipo da quinzena. Uma "2ª Quinzena" paga até o dia 15 é a 2ª quinzena do
  mês ANTERIOR (ex.: paga em 05/10, competência 09). Todos os demais lançamentos contam no
  mês da data de pagamento.
- Entram lançamentos **Pagos e Pendentes**.
- Entram funcionários **inativos**: o valor foi gasto no mês. A Folha mostra uma aba para
  o inativo apenas nos períodos em que ele tem lançamento.

Toda a aritmética é feita em ``Decimal`` — as colunas de valor do banco são ``Numeric``.
"""

from sqlalchemy import and_, extract, func, not_, or_

from app.models import FolhaPagamento, Funcionario
from app.utils.financeiro_consolidado import somar

PRIMEIRA_QUINZENA = '1ª Quinzena'
SEGUNDA_QUINZENA = '2ª Quinzena'
QUINZENAS = (PRIMEIRA_QUINZENA, SEGUNDA_QUINZENA)

# Uma 2ª quinzena paga até este dia do mês pertence ao mês anterior ao do pagamento.
ULTIMO_DIA_SEGUNDA_QUINZENA_ATRASADA = 15


def competencia(data_pagamento, tipo):
    """``(ano, mes)`` de competência de um lançamento — espelho de ``filtro_competencia``."""
    if data_pagamento is None:
        return None
    ano, mes = data_pagamento.year, data_pagamento.month
    if tipo == SEGUNDA_QUINZENA and data_pagamento.day <= ULTIMO_DIA_SEGUNDA_QUINZENA_ATRASADA:
        return (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    return ano, mes


def _segunda_quinzena_atrasada():
    """Lançamentos que pertencem ao mês anterior ao da data de pagamento.

    ``coalesce`` evita que um ``tipo`` nulo torne a condição ``NULL`` e, negada, exclua o
    lançamento do mês da data de pagamento.
    """
    return and_(
        func.coalesce(FolhaPagamento.tipo, '') == SEGUNDA_QUINZENA,
        extract('day', FolhaPagamento.data_pagamento) <= ULTIMO_DIA_SEGUNDA_QUINZENA_ATRASADA,
    )


def filtro_competencia(ano=None, mes=None):
    """Condição SQL dos lançamentos com competência em ``ano``/``mes``.

    Qualquer um dos dois pode ser omitido ("Todos os Meses" / "Todos os Anos"); sem
    nenhum, devolve ``None`` (sem filtro).
    """
    ano = int(ano) if ano else None
    mes = int(mes) if mes else None
    if not ano and not mes:
        return None

    def pago_em(ano_pagamento, mes_pagamento):
        condicoes = []
        if ano_pagamento:
            condicoes.append(extract('year', FolhaPagamento.data_pagamento) == ano_pagamento)
        if mes_pagamento:
            condicoes.append(extract('month', FolhaPagamento.data_pagamento) == mes_pagamento)
        return and_(*condicoes)

    # Onde caem as 2ª quinzenas atrasadas da competência: no mês seguinte a ela.
    if mes:
        mes_seguinte = mes % 12 + 1
        ano_seguinte = (ano + 1 if mes == 12 else ano) if ano else None
        atrasadas_pagas_em = pago_em(ano_seguinte, mes_seguinte)
    else:
        # Ano inteiro: fevereiro a dezembro do próprio ano, ou janeiro do ano seguinte.
        atrasadas_pagas_em = or_(
            and_(extract('year', FolhaPagamento.data_pagamento) == ano,
                 extract('month', FolhaPagamento.data_pagamento) >= 2),
            pago_em(ano + 1, 1),
        )

    atrasada = _segunda_quinzena_atrasada()
    return or_(
        and_(pago_em(ano, mes), not_(atrasada)),
        and_(atrasadas_pagas_em, atrasada),
    )


def query_folha(ano=None, mes=None, quinzena=None, funcionario_id=None):
    """Query base da Folha de Pagamento: lançamentos da competência informada.

    ``quinzena`` vazia ou ``'0'`` considera as duas. Só entram lançamentos de funcionários
    cadastrados, pois o total do mês é a soma dos subtotais por funcionário.
    """
    query = FolhaPagamento.query.join(Funcionario, FolhaPagamento.funcionario_id == Funcionario.id)
    filtro = filtro_competencia(ano, mes)
    if filtro is not None:
        query = query.filter(filtro)
    if quinzena and quinzena != '0':
        query = query.filter(FolhaPagamento.tipo == quinzena)
    if funcionario_id:
        query = query.filter(FolhaPagamento.funcionario_id == funcionario_id)
    return query


def funcionarios_da_folha(ano=None, mes=None):
    """Abas da Folha: funcionários ativos e inativos com lançamento na competência."""
    com_lancamento = query_folha(ano, mes).with_entities(FolhaPagamento.funcionario_id).distinct()
    return Funcionario.query.filter(
        or_(Funcionario.ativo.is_(True), Funcionario.id.in_(com_lancamento))
    ).order_by(Funcionario.ativo.desc(), Funcionario.nome.asc()).all()


def subtotal_funcionario(pagamentos):
    """"Subtotal do Funcionário" da Folha: soma de ``valor_total`` dos lançamentos."""
    return somar(p.valor_total for p in pagamentos)


def resumo_lancamentos(pagamentos):
    """Linha de resumo da Folha e do recibo: soma de cada componente dos lançamentos.

    ``ganhos`` = salário + comissão + extra; ``descontos`` = vale + falta + empréstimo.
    ``liquido`` é a soma do ``valor_total`` gravado (o mesmo "Subtotal do Funcionário").
    """
    pagamentos = list(pagamentos)

    def total(campo):
        return somar(getattr(p, campo) for p in pagamentos)

    resumo = {campo: total(campo) for campo in
              ('salario_quinzena', 'comissao', 'extra', 'vale', 'falta', 'emprestimo_desconto')}
    resumo['ganhos'] = resumo['salario_quinzena'] + resumo['comissao'] + resumo['extra']
    resumo['descontos'] = resumo['vale'] + resumo['falta'] + resumo['emprestimo_desconto']
    resumo['liquido'] = subtotal_funcionario(pagamentos)
    resumo['quantidade'] = len(pagamentos)
    return resumo


def resumo_folha_mes(ano, mes):
    """Custo do mês com funcionários: total, subtotal por funcionário e por quinzena.

    ``total`` é a soma dos subtotais por funcionário, os mesmos exibidos na Folha de
    Pagamento com "Ambas as Quinzenas" na mesma competência.
    """
    pagamentos_por_funcionario = {}
    pagamentos_por_quinzena = {quinzena: [] for quinzena in QUINZENAS}
    for p in query_folha(ano, mes).order_by(FolhaPagamento.id.asc()).all():
        pagamentos_por_funcionario.setdefault(p.funcionario_id, []).append(p)
        chave = p.tipo if p.tipo in QUINZENAS else 'Outros'
        pagamentos_por_quinzena.setdefault(chave, []).append(p)

    por_funcionario = {
        funcionario_id: subtotal_funcionario(pagamentos)
        for funcionario_id, pagamentos in pagamentos_por_funcionario.items()
    }
    return {
        'total': somar(por_funcionario.values()),
        'por_funcionario': por_funcionario,
        'por_quinzena': {
            quinzena: somar(p.valor_total for p in pagamentos)
            for quinzena, pagamentos in pagamentos_por_quinzena.items()
        },
    }


def total_folha_mes(ano, mes):
    """Total mensal da folha (card "Folha Mensal" do Dashboard)."""
    return resumo_folha_mes(ano, mes)['total']
