"""Preço de venda do catálogo: acréscimo percentual sobre o custo."""
import re
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP


CENTAVO = Decimal('0.01')
MAX_VALOR = Decimal('99999999.99')
MAX_PERCENTUAL = Decimal('99999.99')


def ler_decimal(valor, nome, limite=MAX_VALOR):
    texto = str(valor if valor is not None else '').replace('R$', '').replace('\u00a0', '').replace(' ', '').strip()
    if ',' in texto:
        # Aceita moeda brasileira com ou sem separador de milhares.
        if not re.fullmatch(r'\d+(?:\.\d{3})*,\d{1,2}', texto):
            raise ValueError(f'{nome}: informe um número válido com até duas casas decimais.')
        texto = texto.replace('.', '').replace(',', '.')
    elif not re.fullmatch(r'\d+(?:\.\d{1,2})?', texto):
        raise ValueError(f'{nome}: informe um número válido, não negativo, com até duas casas decimais.')
    try:
        numero = Decimal(texto)
        if not numero.is_finite() or not 0 <= numero <= limite:
            raise ValueError(f'{nome}: valor fora do limite permitido.')
        return numero.quantize(CENTAVO, rounding=ROUND_HALF_UP)
    except InvalidOperation as exc:
        raise ValueError(f'{nome}: valor inválido.') from exc


def precificar_catalogo(dados, tipo):
    """Retorna custo, percentual e venda; registros sem custo mantêm venda manual."""
    if tipo not in ('peca', 'servico'):
        raise ValueError('Tipo de registro inválido.')
    custo_texto = str(dados.get('valor_custo') or '').strip()
    percentual_texto = str(dados.get('percentual_venda') or '').strip()
    if tipo == 'servico' or not (custo_texto or percentual_texto):
        return None, None, ler_decimal(dados.get('valor_unitario'), 'Valor de venda')
    if not custo_texto or not percentual_texto:
        raise ValueError('Preencha o custo e o percentual de venda juntos (use 0 para vender pelo custo).')
    custo = ler_decimal(custo_texto, 'Valor de custo')
    percentual = ler_decimal(percentual_texto, 'Percentual de venda', MAX_PERCENTUAL)
    venda = (custo * (1 + percentual / Decimal('100'))).quantize(CENTAVO, rounding=ROUND_HALF_UP)
    if venda > MAX_VALOR:
        raise ValueError('O valor de venda calculado excede o limite permitido.')
    return custo, percentual, venda
