"""Validação ponta a ponta da planilha de Faturamento Líquido e do detalhe do mês.

Colunas: Mês | Entradas (Boletos + Cheques + Pix + Cartão recebidos) |
Saídas (Contas a Pagar pagas: Contas Fixas + Insumo + Outras) | Total (Entradas − Saídas).
As colunas de composição (``col-comp``) abrem cada parte das Entradas e Saídas.
"""
import re
import unittest
from datetime import date, datetime
from decimal import Decimal

import test_duplicidade
from app import db
from app.models import CartaoCredito, CompraCartao, ContasPagar, GastoFixo, Recebiveis
from app.utils.financeiro_consolidado import composicao_mes, entradas_mes, saidas_mes, somar

ANO = 2026
MES = 9


def _valores(trecho):
    """Valores monetários visíveis do trecho (ignora atributos como title)."""
    texto = re.sub(r'<[^>]*>', ' ', trecho)
    return re.findall(r'R\$ (-?[\d.,]+)', texto)


def _linha(html, rotulo):
    return html.split(rotulo, 1)[1].split('</tr>', 1)[0]


CELULA_COMPOSICAO = re.compile(r'<td class="[^"]*\bcol-comp\b[^"]*">.*?</td>', re.S)


def valor_da_linha(html, rotulo):
    """Valores das colunas principais (Entradas, Saídas, Total) da linha do rótulo."""
    return _valores(CELULA_COMPOSICAO.sub('', _linha(html, rotulo)))


def composicao_da_linha(html, rotulo):
    """Valores das colunas de composição da linha do rótulo, na ordem da tabela."""
    return _valores(''.join(CELULA_COMPOSICAO.findall(_linha(html, rotulo))))


def bloco(html, ancora):
    """HTML do bloco do detalhe identificado pelo id, até o fim da sua tabela."""
    return html.split(f'id="{ancora}"', 1)[1].split('</table>', 1)[0]


class FaturamentoLiquidoTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def criar_recebivel(self, tipo, valor, status='Recebido', dia=10, mes=MES, ano=ANO):
        item = Recebiveis(cliente_id=self.cliente.id, tipo=tipo, valor=valor,
                          data_vencimento=date(ano, mes, dia), status=status)
        db.session.add(item)
        db.session.commit()
        return item

    def criar_conta(self, cedente, valor, dia=5, mes=MES, ano=ANO,
                    gasto_fixo=False, insumo=False, grupo_id=None, status='Pago'):
        conta = ContasPagar(cedente=cedente, valor=valor, data_vencimento=date(ano, mes, dia),
                            is_gasto_fixo=gasto_fixo, is_insumo=insumo, grupo_id=grupo_id,
                            status=status)
        db.session.add(conta)
        db.session.commit()
        return conta

    def criar_compra_cartao(self, local, valor_total, dia=5, mes=MES, ano=ANO, insumo=False,
                            parcela_atual=1, total_parcelas=1):
        cartao = CartaoCredito.query.first()
        if not cartao:
            cartao = CartaoCredito(nome='CARTAO TESTE')
            db.session.add(cartao)
            db.session.commit()
        compra = CompraCartao(cartao_id=cartao.id, data_compra=date(ano, mes, dia), local_compra=local,
                              valor_total=valor_total, parcela_atual=parcela_atual,
                              total_parcelas=total_parcelas, is_insumo=insumo)
        db.session.add(compra)
        db.session.commit()
        return compra

    def cenario_real(self):
        """Um mês com movimento em todas as fontes de entrada e de saída."""
        self.criar_recebivel('boleto', Decimal('1000.00'))
        self.criar_recebivel('cheque', Decimal('200.00'))
        self.criar_recebivel('pix', Decimal('300.00'))
        self.criar_recebivel('cartao', Decimal('500.00'))
        self.criar_conta('ALUGUEL', Decimal('800.00'), gasto_fixo=True)
        self.criar_conta('INTERNET (1/3)', Decimal('150.00'), gasto_fixo=True, grupo_id='g1')
        self.criar_conta('INTERNET (2/3)', Decimal('150.00'), dia=25, gasto_fixo=True, grupo_id='g1')
        self.criar_conta('OLEO', Decimal('200.00'), insumo=True)
        self.criar_conta('FILTROS (1/2)', Decimal('120.00'), dia=15, insumo=True, grupo_id='g2')
        self.criar_conta('FILTROS (2/2)', Decimal('120.00'), dia=25, insumo=True, grupo_id='g2')
        self.criar_conta('CONTADOR', Decimal('250.00'))
        # Fora das saídas: conta ainda não paga, cartão e gasto fixo manual
        self.criar_conta('MATERIAL ESCRITORIO', Decimal('999.00'), status='Pendente')
        self.criar_compra_cartao('AUTO PECAS', Decimal('300.00'), insumo=True)
        self.criar_compra_cartao('RESTAURANTE', Decimal('100.00'))
        db.session.add(GastoFixo(descricao='SEGURO', valor=Decimal('90.00'), criado_em=datetime(ANO, 1, 1)))
        db.session.commit()

    # --- CÁLCULO ---

    def test_entradas_somam_os_quatro_tipos_recebidos(self):
        self.cenario_real()
        entradas = entradas_mes(ANO, MES)
        self.assertEqual(entradas['total'], Decimal('2000.00'))
        self.assertEqual(entradas['por_tipo'], {
            'boleto': Decimal('1000.00'), 'cheque': Decimal('200.00'),
            'pix': Decimal('300.00'), 'cartao': Decimal('500.00'),
        })

    def test_saidas_somam_so_contas_a_pagar_pagas(self):
        self.cenario_real()
        saidas = saidas_mes(ANO, MES)
        # 800 do aluguel + as duas parcelas pagas da internet
        self.assertEqual(saidas['contas_fixas'], Decimal('1100.00'))
        # 200 do óleo + as duas parcelas de filtros
        self.assertEqual(saidas['insumo'], Decimal('440.00'))
        # contador, sem marcação
        self.assertEqual(saidas['outras'], Decimal('250.00'))
        # sem a conta pendente, o cartão e o gasto fixo manual
        self.assertEqual(saidas['total'], Decimal('1790.00'))

    def test_total_do_mes_e_entradas_menos_saidas(self):
        self.cenario_real()
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')

        self.assertEqual(resposta.status_code, 200)
        # 2000 - 1790 = 210
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'),
                         ['2.000,00', '1.790,00', '210,00'])
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO ANO'),
                         ['2.000,00', '1.790,00', '210,00'])

    def test_colunas_de_composicao_do_mes_e_do_ano(self):
        self.cenario_real()
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        # Boletos, Cheques, Pix, Cartão | Contas Fixas, Insumo, Outras
        esperado = ['1.000,00', '200,00', '300,00', '500,00', '1.100,00', '440,00', '250,00']
        self.assertEqual(composicao_da_linha(resposta.text, '>Setembro<'), esperado)
        self.assertEqual(composicao_da_linha(resposta.text, 'TOTAL DO ANO'), esperado)
        self.assertIn('Mostrar composição', resposta.text)
        self.assertNotIn('>Outros<', resposta.text)

    def test_recebivel_de_tipo_desconhecido_ganha_coluna_outros(self):
        self.criar_recebivel('dinheiro', Decimal('70.00'))
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertIn('>Outros<', resposta.text)
        self.assertEqual(composicao_da_linha(resposta.text, '>Setembro<'),
                         ['0,00', '0,00', '0,00', '0,00', '70,00', '0,00', '0,00', '0,00'])
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'), ['70,00', '0,00', '70,00'])

    # --- REGRAS EXPLÍCITAS ---

    def test_so_recebiveis_recebidos_entram(self):
        self.criar_recebivel('boleto', Decimal('100.00'))
        self.criar_recebivel('boleto', Decimal('999.00'), status='Pendente')
        self.criar_recebivel('boleto', Decimal('888.00'), status='Boleto Pendente')
        self.criar_recebivel('pix', Decimal('777.00'), status='Vencido')

        self.assertEqual(entradas_mes(ANO, MES)['total'], Decimal('100.00'))

    def test_recebivel_entra_no_mes_do_vencimento(self):
        self.criar_recebivel('cheque', Decimal('100.00'), mes=8)
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertEqual(valor_da_linha(resposta.text, '>Agosto<'), ['100,00', '0,00', '100,00'])
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'), ['0,00', '0,00', '0,00'])

    def test_so_contas_pagas_entram(self):
        self.criar_conta('PAGA', Decimal('100.00'))
        self.criar_conta('PENDENTE', Decimal('999.00'), status='Pendente')
        self.criar_conta('BOLETO PENDENTE', Decimal('888.00'), status='Boleto Pendente')
        self.criar_conta('SEM STATUS', Decimal('777.00'), status=None)

        self.assertEqual(saidas_mes(ANO, MES)['total'], Decimal('100.00'))

    def test_conta_paga_entra_no_mes_do_vencimento(self):
        conta = self.criar_conta('ALUGUEL', Decimal('100.00'), mes=8)
        conta.data_pagamento = date(ANO, MES, 3)
        db.session.commit()
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertEqual(valor_da_linha(resposta.text, '>Agosto<'), ['0,00', '100,00', '-100,00'])
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'), ['0,00', '0,00', '0,00'])

    def test_cartao_e_gasto_fixo_manual_nao_entram(self):
        self.criar_compra_cartao('AUTO PECAS', Decimal('300.00'), insumo=True)
        self.criar_compra_cartao('RESTAURANTE', Decimal('100.00'))
        db.session.add(GastoFixo(descricao='ALUGUEL', valor=Decimal('1000.00'), criado_em=datetime(ANO, 1, 1)))
        db.session.commit()

        self.assertEqual(saidas_mes(ANO, MES)['total'], Decimal('0'))

    def test_parcelas_pagas_do_mesmo_grupo_contam_todas(self):
        self.criar_conta('INTERNET (1/3)', Decimal('150.00'), gasto_fixo=True, grupo_id='g1')
        self.criar_conta('INTERNET (2/3)', Decimal('150.00'), dia=25, gasto_fixo=True, grupo_id='g1')
        self.assertEqual(saidas_mes(ANO, MES)['contas_fixas'], Decimal('300.00'))

    def test_dupla_marcacao_conta_apenas_em_contas_fixas(self):
        self.criar_conta('ENERGIA', Decimal('500.00'), gasto_fixo=True, insumo=True)

        saidas = saidas_mes(ANO, MES)
        self.assertEqual(saidas['contas_fixas'], Decimal('500.00'))
        self.assertEqual(saidas['insumo'], Decimal('0'))

        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        # subtraída uma única vez: total -500, não -1000
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'),
                         ['0,00', '500,00', '-500,00'])

    # --- COMPORTAMENTO DA TELA ---

    def test_todos_os_doze_meses_aparecem_mesmo_zerados(self):
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertEqual(resposta.status_code, 200)
        for nome in ('Janeiro', 'Fevereiro', 'Março', 'Abril', 'Maio', 'Junho', 'Julho',
                     'Agosto', 'Setembro', 'Outubro', 'Novembro', 'Dezembro'):
            self.assertIn(f'>{nome}<', resposta.text)
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO ANO'), ['0,00', '0,00', '0,00'])

    def test_cabecalho_tem_as_quatro_colunas(self):
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertIn('Boletos + Cheques + Pix + Cartão', resposta.text)
        self.assertIn('Contas a Pagar pagas', resposta.text)
        self.assertNotIn('Lucro Estimado', resposta.text)

    def test_ano_padrao_e_o_corrente_e_anos_vem_das_fontes(self):
        self.criar_recebivel('boleto', Decimal('100.00'), ano=2024)
        self.criar_conta('ALUGUEL', Decimal('50.00'), ano=2023, gasto_fixo=True)
        self.criar_compra_cartao('POSTO', Decimal('80.00'), ano=2022)

        resposta = self.client.get('/relatorios/faturamento-liquido')
        self.assertEqual(resposta.status_code, 200)
        self.assertIn(f'<option value="{date.today().year}" selected>', resposta.text)
        for ano in (2024, 2023, 2022):
            self.assertIn(f'<option value="{ano}"', resposta.text)

    def test_valores_da_planilha_linkam_para_o_detalhe_do_mes(self):
        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        for ancora in ('entradas', 'entradas-boleto', 'entradas-pix', 'saidas', 'contas-fixas',
                       'insumo', 'outras'):
            self.assertIn(f'/relatorios/faturamento-liquido/{ANO}/9#{ancora}"', resposta.text)
        self.assertIn(f'href="/relatorios/faturamento-liquido/{ANO}/9"', resposta.text)

    def test_atalho_na_central_de_relatorios(self):
        resposta = self.client.get('/relatorios/')
        self.assertIn('/relatorios/faturamento-liquido', resposta.text)
        self.assertIn('Faturamento Líquido', resposta.text)

    def test_ano_invalido_nao_derruba_a_tela(self):
        resposta = self.client.get('/relatorios/faturamento-liquido?ano=abc')
        self.assertEqual(resposta.status_code, 200)

    # --- DETALHE DO MÊS ---

    def detalhe(self, mes=MES, ano=ANO):
        resposta = self.client.get(f'/relatorios/faturamento-liquido/{ano}/{mes}')
        self.assertEqual(resposta.status_code, 200)
        return resposta.text

    def test_itens_da_composicao_somam_os_totais_da_planilha(self):
        self.cenario_real()
        c = composicao_mes(ANO, MES)
        itens = c['saidas']['itens']
        self.assertEqual(somar(r.valor for r in c['entradas']['itens']), c['entradas']['total'])
        for chave in ('contas_fixas', 'insumo', 'outras'):
            self.assertEqual(somar(x.valor for x in itens[chave]), c['saidas'][chave])
        self.assertEqual(c['total'], Decimal('210.00'))

    def test_detalhe_mostra_a_mesma_conta_da_linha_da_planilha(self):
        self.cenario_real()
        html = self.detalhe()
        self.assertIn('Composição de Setembro/2026', html)
        self.assertEqual(_valores(html.split('Total do mês', 1)[1].split('</div>', 2)[1]), ['210,00'])
        self.assertEqual(_valores(_linha(html, 'Total de Entradas')), ['2.000,00'])
        self.assertEqual(_valores(_linha(html, 'Total de Saídas')), ['1.790,00'])
        saidas = bloco(html, 'saidas')
        self.assertEqual(_valores(_linha(saidas, 'Contas Fixas (gasto fixo)')), ['1.100,00'])
        self.assertEqual(_valores(_linha(saidas, '>Insumo <')), ['440,00'])
        self.assertEqual(_valores(_linha(saidas, 'Outras (sem marcação)')), ['250,00'])

    def test_detalhe_lista_cada_lancamento_com_valor_e_origem(self):
        self.cenario_real()
        html = self.detalhe()
        entradas = bloco(html, 'entradas')
        self.assertEqual(_valores(_linha(bloco(html, 'entradas-boleto'), 'CLIENTE TESTE')), ['1.000,00'])
        self.assertEqual(entradas.count('CLIENTE TESTE'), 4)
        self.assertIn('Abrir em Recebíveis', entradas)

        saidas = bloco(html, 'saidas')
        self.assertIn('Abrir em Contas a Pagar', saidas)
        self.assertIn('status=pago', saidas)
        fixas = saidas.split('id="contas-fixas"', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(_valores(_linha(fixas, 'ALUGUEL')), ['800,00'])
        self.assertEqual(_valores(_linha(fixas, 'INTERNET (2/3)')), ['150,00'])
        insumo = saidas.split('id="insumo"', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(_valores(_linha(insumo, 'OLEO')), ['200,00'])
        self.assertEqual(_valores(_linha(insumo, 'FILTROS (2/2)')), ['120,00'])
        outras = saidas.split('id="outras"', 1)[1].split('</tbody>', 1)[0]
        self.assertEqual(_valores(_linha(outras, 'CONTADOR')), ['250,00'])
        for fora in ('AUTO PECAS', 'RESTAURANTE', 'SEGURO'):
            self.assertNotIn(fora, html)

    def test_detalhe_explica_o_que_ficou_fora_da_soma(self):
        self.cenario_real()
        self.criar_conta('ENERGIA', Decimal('500.00'), gasto_fixo=True, insumo=True)
        self.criar_recebivel('boleto', Decimal('999.00'), status='Pendente')
        html = self.detalhe()

        saidas = bloco(html, 'saidas')
        # ENERGIA conta em Contas Fixas, uma única vez
        self.assertIn('também insumo', _linha(saidas, 'ENERGIA'))
        self.assertEqual(_valores(_linha(html, 'Total de Saídas')), ['2.290,00'])
        fora = saidas.split('Não entram na soma', 1)[1]
        self.assertIn('ainda não paga', _linha(fora, 'MATERIAL ESCRITORIO'))

        self.assertIn('ainda não marcado(s) como', html)
        self.assertIn('R$ 999,00', html.split('Fora da soma:', 1)[1])

    def test_detalhe_de_mes_vazio_abre_sem_erro(self):
        html = self.detalhe(mes=2)
        self.assertIn('Composição de Fevereiro/2026', html)
        self.assertIn('Nenhuma outra conta paga no mês.', html)
        self.assertNotIn('Não entram na soma</td>', html)

    def test_detalhe_navega_entre_meses_atravessando_o_ano(self):
        html = self.detalhe(mes=1)
        self.assertIn(f'href="/relatorios/faturamento-liquido/{ANO - 1}/12"', html)
        self.assertIn(f'href="/relatorios/faturamento-liquido/{ANO}/2"', html)
        html = self.detalhe(mes=12)
        self.assertIn(f'href="/relatorios/faturamento-liquido/{ANO + 1}/1"', html)

    def test_detalhe_com_mes_invalido_da_404(self):
        self.assertEqual(self.client.get(f'/relatorios/faturamento-liquido/{ANO}/13').status_code, 404)
        self.assertEqual(self.client.get(f'/relatorios/faturamento-liquido/{ANO}/0').status_code, 404)

    # --- TIPOS NO CADASTRO DE RECEBÍVEIS ---

    def test_formulario_de_recebiveis_tem_pix_e_cartao(self):
        self.criar_recebivel('cartao', Decimal('50.00'), mes=date.today().month, ano=date.today().year)
        resposta = self.client.get('/financeiro/recebiveis')
        self.assertEqual(resposta.status_code, 200)
        opcoes = r'<option value="boleto">Boleto</option>\s*<option value="pix">Pix</option>\s*' \
                 r'<option value="cheque">Cheque</option>\s*<option value="cartao">Cartão</option>'
        self.assertEqual(len(re.findall(opcoes, resposta.text)), 2)  # cadastro e edição
        self.assertIn('CARTÃO</span>', resposta.text)


if __name__ == '__main__':
    unittest.main()
