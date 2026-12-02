"""Compras de cartão marcadas como insumo no relatório de Insumos e na planilha consolidada."""
import unittest
from sqlalchemy import inspect, text
from datetime import date
from decimal import Decimal

import test_duplicidade
from test_faturamento_liquido import valor_da_linha
from app import db
from app.models import CartaoCredito, CompraCartao, ContasPagar
from app.utils.financeiro_consolidado import (
    competencia_compra_cartao,
    compras_cartao_insumo,
    lancamentos_insumo,
    total_insumos_mes,
)
from cartao_insumo_migration import run_migration

ANO = 2026
MES = 9


class CartaoInsumoTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def criar_cartao(self, nome='CARTAO TESTE', dia_vencimento=None):
        cartao = CartaoCredito(nome=nome, dia_vencimento=dia_vencimento)
        db.session.add(cartao)
        db.session.commit()
        return cartao

    def criar_compra(self, cartao, local, valor_total, data_compra, insumo=True,
                     parcela_atual=1, total_parcelas=1):
        compra = CompraCartao(cartao_id=cartao.id, data_compra=data_compra, local_compra=local,
                              valor_total=valor_total, parcela_atual=parcela_atual,
                              total_parcelas=total_parcelas, is_insumo=insumo)
        db.session.add(compra)
        db.session.commit()
        return compra

    def criar_conta(self, cedente, valor, dia=5, insumo=True, gasto_fixo=False):
        conta = ContasPagar(cedente=cedente, valor=valor, data_vencimento=date(ANO, MES, dia),
                            is_insumo=insumo, is_gasto_fixo=gasto_fixo)
        db.session.add(conta)
        db.session.commit()
        return conta

    # --- CADASTRO / EDIÇÃO ---

    def test_nova_compra_parcelada_marca_todas_as_parcelas(self):
        cartao = self.criar_cartao()
        self.client.post('/financeiro/cartoes/nova-compra', data={
            'cartao_id': cartao.id, 'data': f'{ANO}-{MES:02d}-05', 'local': 'AUTO PECAS',
            'valor': 'R$ 300,00', 'parcelas': '3', 'is_insumo': 'on',
        })
        compras = CompraCartao.query.order_by(CompraCartao.parcela_atual).all()
        self.assertEqual(len(compras), 3)
        self.assertTrue(all(c.is_insumo for c in compras))
        # uma parcela de 100 em cada mês: setembro, outubro e novembro
        for mes in (9, 10, 11):
            self.assertEqual(total_insumos_mes(ANO, mes), Decimal('100.00'))
        self.assertEqual(total_insumos_mes(ANO, 12), Decimal('0'))

    def test_nova_compra_sem_marcacao_nao_e_insumo(self):
        cartao = self.criar_cartao()
        self.client.post('/financeiro/cartoes/nova-compra', data={
            'cartao_id': cartao.id, 'data': f'{ANO}-{MES:02d}-05', 'local': 'RESTAURANTE',
            'valor': 'R$ 80,00', 'parcelas': '1',
        })
        self.assertFalse(CompraCartao.query.one().is_insumo)
        self.assertEqual(total_insumos_mes(ANO, MES), Decimal('0'))

    def test_edicao_marca_e_desmarca_insumo(self):
        cartao = self.criar_cartao()
        compra = self.criar_compra(cartao, 'AUTO PECAS', Decimal('50.00'), date(ANO, MES, 5), insumo=False)
        dados = {'data': f'{ANO}-{MES:02d}-05', 'local': 'AUTO PECAS', 'valor': 'R$ 50,00', 'parcelas': '1'}
        self.client.post(f'/financeiro/cartoes/editar-compra/{compra.id}', data={**dados, 'is_insumo': 'on'})
        db.session.refresh(compra)
        self.assertTrue(compra.is_insumo)
        self.client.post(f'/financeiro/cartoes/editar-compra/{compra.id}', data=dados)
        db.session.refresh(compra)
        self.assertFalse(compra.is_insumo)

    def test_listagem_do_cartao_mostra_badge_de_insumo(self):
        cartao = self.criar_cartao()
        self.criar_compra(cartao, 'AUTO PECAS', Decimal('50.00'), date(ANO, MES, 5))
        self.criar_compra(cartao, 'RESTAURANTE', Decimal('30.00'), date(ANO, MES, 6), insumo=False)
        resposta = self.client.get(f'/financeiro/cartoes?mes={MES}&ano={ANO}')
        self.assertEqual(resposta.status_code, 200)
        self.assertEqual(resposta.text.count('>Insumo</span>'), 1)
        self.assertIn('name="is_insumo"', resposta.text)

    # --- RELATÓRIO DE INSUMOS ---

    def test_compra_marcada_aparece_no_relatorio_com_origem(self):
        cartao = self.criar_cartao('ITAU FINAL 1234')
        self.criar_compra(cartao, 'AUTO PECAS', Decimal('250.00'), date(ANO, MES, 5))
        self.criar_compra(cartao, 'RESTAURANTE', Decimal('999.00'), date(ANO, MES, 6), insumo=False)
        self.criar_conta('OLEO', Decimal('200.00'))

        resposta = self.client.get(f'/relatorios/insumos?ano={ANO}&mes={MES}')
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('AUTO PECAS', resposta.text)
        self.assertNotIn('RESTAURANTE', resposta.text)
        self.assertIn('Cartão: ITAU FINAL 1234', resposta.text)
        self.assertIn('Conta a Pagar</span>', resposta.text)
        # 250 do cartão + 200 da conta, no mês e no ano
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO PERÍODO'), ['450,00'])
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO ANO</td>'), ['450,00'])
        self.assertIn('2 lançamento(s) no detalhamento', resposta.text)

    def test_parcelada_entra_pelo_valor_da_parcela_em_cada_mes(self):
        cartao = self.criar_cartao()
        for i in (1, 2):
            self.criar_compra(cartao, 'FILTROS', Decimal('240.00'), date(ANO, MES + i - 1, 10),
                              parcela_atual=i, total_parcelas=2)
        self.assertEqual(total_insumos_mes(ANO, MES), Decimal('120.00'))
        self.assertEqual(total_insumos_mes(ANO, MES + 1), Decimal('120.00'))
        resposta = self.client.get(f'/relatorios/insumos?ano={ANO}&mes={MES}')
        self.assertIn('Cartão de Crédito (1/2)', resposta.text)
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO PERÍODO'), ['120,00'])
        self.assertEqual(valor_da_linha(resposta.text, 'TOTAL DO ANO</td>'), ['240,00'])

    def test_competencia_segue_o_ciclo_da_fatura(self):
        cartao = self.criar_cartao(dia_vencimento=10)
        no_vencimento = self.criar_compra(cartao, 'A', Decimal('10.00'), date(ANO, MES, 10))
        apos_vencimento = self.criar_compra(cartao, 'B', Decimal('20.00'), date(ANO, MES, 11))
        dezembro = self.criar_compra(cartao, 'C', Decimal('40.00'), date(ANO - 1, 12, 20))
        self.assertEqual(competencia_compra_cartao(no_vencimento), (ANO, MES))
        self.assertEqual(competencia_compra_cartao(apos_vencimento), (ANO, MES + 1))
        # compra depois do vencimento de dezembro vai para a fatura de janeiro do ano seguinte
        self.assertEqual(competencia_compra_cartao(dezembro), (ANO, 1))
        self.assertEqual(total_insumos_mes(ANO, MES), Decimal('10.00'))
        self.assertEqual(total_insumos_mes(ANO, MES + 1), Decimal('20.00'))
        self.assertEqual(total_insumos_mes(ANO, 1), Decimal('40.00'))
        self.assertEqual(compras_cartao_insumo(ANO - 1), [])

    def test_sem_dia_de_vencimento_usa_mes_da_compra(self):
        cartao = self.criar_cartao()
        compra = self.criar_compra(cartao, 'A', Decimal('10.00'), date(ANO, MES, 30))
        self.assertEqual(competencia_compra_cartao(compra), (ANO, MES))

    def test_vencimento_maior_que_o_mes_usa_ultimo_dia(self):
        cartao = self.criar_cartao(dia_vencimento=31)
        compra = self.criar_compra(cartao, 'A', Decimal('10.00'), date(ANO, 2, 28))
        seguinte = self.criar_compra(cartao, 'B', Decimal('10.00'), date(ANO, 3, 1))
        self.assertEqual(competencia_compra_cartao(compra), (ANO, 2))
        self.assertEqual(competencia_compra_cartao(seguinte), (ANO, 3))

    # --- PLANILHA CONSOLIDADA ---

    def test_excluir_gasto_fixo_so_afeta_contas_a_pagar(self):
        cartao = self.criar_cartao()
        self.criar_compra(cartao, 'AUTO PECAS', Decimal('300.00'), date(ANO, MES, 5))
        self.criar_conta('OLEO', Decimal('200.00'))
        # dupla marcação (gasto fixo + insumo): fica fora quando excluir_gasto_fixo
        self.criar_conta('ENERGIA', Decimal('500.00'), gasto_fixo=True)

        # o cartão continua somado
        self.assertEqual(total_insumos_mes(ANO, MES, excluir_gasto_fixo=True), Decimal('500.00'))
        self.assertEqual(len(lancamentos_insumo(ANO, MES, excluir_gasto_fixo=True)), 2)

    def test_cartao_nao_entra_no_faturamento_liquido(self):
        cartao = self.criar_cartao()
        self.criar_compra(cartao, 'AUTO PECAS', Decimal('300.00'), date(ANO, MES, 5))
        self.criar_compra(cartao, 'RESTAURANTE', Decimal('300.00'), date(ANO, MES, 5), insumo=False)
        conta = self.criar_conta('OLEO', Decimal('200.00'))
        conta.status = 'Pago'
        db.session.commit()

        resposta = self.client.get(f'/relatorios/faturamento-liquido?ano={ANO}')
        self.assertEqual(resposta.status_code, 200)
        # saídas só do Contas a Pagar: a fatura do cartão, de insumo ou não, fica de fora
        self.assertEqual(valor_da_linha(resposta.text, '>Setembro<'),
                         ['0,00', '200,00', '-200,00'])

    # --- MIGRATION ---

    def test_migration_e_idempotente(self):
        cartao = self.criar_cartao()
        self.criar_compra(cartao, 'ANTIGA', Decimal('10.00'), date(ANO, MES, 5))
        db.session.execute(text('ALTER TABLE compras_cartao DROP COLUMN is_insumo'))
        db.session.commit()
        run_migration()
        self.assertEqual(db.session.execute(text('SELECT is_insumo FROM compras_cartao')).scalar(), 0)
        run_migration()
        colunas = {c['name'] for c in inspect(db.engine).get_columns('compras_cartao')}
        self.assertIn('is_insumo', colunas)


if __name__ == '__main__':
    unittest.main()
