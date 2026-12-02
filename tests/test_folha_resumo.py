"""Linha de resumo da Folha de Pagamento (tela) e do recibo impresso."""
import re
import unittest
from datetime import date
from decimal import Decimal

import test_duplicidade
import test_folha_mensal
from test_folha_mensal import ANO, MES, Q2
from app.models import FolhaPagamento


def valores(trecho):
    """Todos os valores R$ do trecho, em ordem, como ``Decimal``."""
    return [Decimal(v.replace('.', '').replace(',', '.'))
            for v in re.findall(r'R\$ (-?[\d.]+,\d{2})', trecho)]


class FolhaResumoTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown
    criar_funcionario = test_folha_mensal.FolhaMensalTest.criar_funcionario
    lancar = test_folha_mensal.FolhaMensalTest.lancar
    cenario = test_folha_mensal.FolhaMensalTest.cenario

    def test_resumo_do_periodo_na_tela(self):
        ana, _, _ = self.cenario()
        html = self.client.get('/financeiro/folha-pagamento', query_string={
            'funcionario_id': ana.id, 'mes': MES, 'ano': ANO, 'quinzena': '0'}).text
        trecho = html.split('Resumo do Período', 1)[1].split('Subtotal do Funcionário:', 1)[0]
        self.assertIn('2 lançamentos', trecho)
        # ganhos, descontos, salário, comissão, extra, vale, empréstimo, falta, líquido
        self.assertEqual(valores(trecho), [Decimal(v) for v in (
            '3370.50', '400.00', '3000.00', '250.50', '120.00', '0.00', '300.00', '100.00', '2970.50')])

    def test_sem_lancamento_nao_mostra_resumo(self):
        ana = self.criar_funcionario('ANA SOUZA')
        html = self.client.get('/financeiro/folha-pagamento', query_string={
            'funcionario_id': ana.id, 'mes': MES, 'ano': ANO, 'quinzena': '0'}).text
        self.assertNotIn('Resumo do Período', html)

    def test_recibo_mostra_emprestimo_totais_e_resumo(self):
        self.cenario()
        # 2ª quinzena da ANA: salário 1.500, extra 120 e parcela de empréstimo 300
        mes_pag, ano_pag = (1, ANO + 1) if MES == 12 else (MES + 1, ANO)
        p = FolhaPagamento.query.filter_by(tipo=Q2, data_pagamento=date(ano_pag, mes_pag, 5)).one()
        html = self.client.get(f'/financeiro/folha-pagamento/visualizar/{p.id}').text

        self.assertIn('Desconto de Empréstimo', html)
        totais = html.split('>Totais<', 1)[1].split('Resumo do Pagamento', 1)[0]
        self.assertEqual(valores(totais), [Decimal('1620.00'), Decimal('300.00')])
        resumo = html.split('Resumo do Pagamento', 1)[1].split('Valor Líquido a Receber', 1)[0]
        self.assertEqual(valores(resumo), [Decimal(v) for v in (
            '1500.00', '0.00', '120.00', '0.00', '0.00', '300.00', '1320.00')])
        self.assertEqual(test_folha_mensal.valor_apos(html, 'Valor Líquido a Receber:'), Decimal('1320.00'))

    def test_recibo_mensal_junta_as_duas_quinzenas(self):
        ana, _, _ = self.cenario()
        html = self.client.get(f'/financeiro/folha-pagamento/visualizar-mes/{ana.id}',
                               query_string={'mes': MES, 'ano': ANO}).text

        self.assertIn('Recibo Mensal', html)
        self.assertIn('%02d/%d' % (MES, ANO), html)
        # 1ª quinzena antes da 2ª (a 2ª é paga no dia 5 do mês seguinte)
        self.assertLess(html.index('1ª Quinzena &middot; Recibo'), html.index('2ª Quinzena &middot; Recibo'))
        self.assertIn('Desconto de Empréstimo', html)

        totais = html.split('>Totais<', 1)[1].split('Resumo do Pagamento', 1)[0]
        self.assertEqual(valores(totais), [Decimal('3370.50'), Decimal('400.00')])
        resumo = html.split('Resumo do Pagamento', 1)[1].split('Valor Líquido a Receber', 1)[0]
        # linha da 1ª, linha da 2ª e total do mês
        self.assertEqual(valores(resumo), [Decimal(v) for v in (
            '1500.00', '250.50', '0.00', '0.00', '100.00', '0.00', '1650.50',
            '1500.00', '0.00', '120.00', '0.00', '0.00', '300.00', '1320.00',
            '3000.00', '250.50', '120.00', '0.00', '100.00', '300.00', '2970.50')])
        # mesmo valor do "Subtotal do Funcionário" da Folha com ambas as quinzenas
        self.assertEqual(test_folha_mensal.valor_apos(html, 'Valor Líquido a Receber:'), Decimal('2970.50'))

    def test_recibo_mensal_sem_mes_ou_sem_lancamento_volta_para_folha(self):
        ana = self.criar_funcionario('ANA SOUZA')
        url = f'/financeiro/folha-pagamento/visualizar-mes/{ana.id}'
        self.assertEqual(self.client.get(url).status_code, 302)
        self.assertEqual(self.client.get(url, query_string={'mes': MES, 'ano': ANO}).status_code, 302)

    def test_botao_imprimir_mes_na_folha(self):
        ana, _, _ = self.cenario()
        html = self.client.get('/financeiro/folha-pagamento', query_string={
            'funcionario_id': ana.id, 'mes': MES, 'ano': ANO, 'quinzena': '0'}).text
        self.assertIn(f'/financeiro/folha-pagamento/visualizar-mes/{ana.id}?mes={MES}&amp;ano={ANO}', html)
        sem_mes = self.client.get('/financeiro/folha-pagamento', query_string={
            'funcionario_id': ana.id, 'mes': 0, 'ano': ANO, 'quinzena': '0'}).text
        self.assertNotIn('visualizar-mes', sem_mes)


if __name__ == '__main__':
    unittest.main()
