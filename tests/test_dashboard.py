import unittest
from datetime import date, datetime, time, timedelta
from decimal import Decimal

import test_duplicidade
from app import db
from app.models import CartaoCredito, CompraCartao, FechamentoOS, OrdensServico


class DashboardFluxoTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def test_fluxo_mensal_e_padrao_e_geral_nao_e_exibido(self):
        resposta = self.client.get('/admin/dashboard')

        self.assertEqual(resposta.status_code, 200)
        self.assertNotIn('Geral (Todos)', resposta.text)
        self.assertIn('<option value="mensal" selected>Este Mês</option>', resposta.text)
        self.assertIn('<option value="anual" >Este Ano</option>', resposta.text)

    def test_fluxo_anual_permanece_disponivel(self):
        resposta = self.client.get('/admin/dashboard?fluxo_periodo=anual')

        self.assertEqual(resposta.status_code, 200)
        self.assertIn('<option value="anual" selected>Este Ano</option>', resposta.text)
        self.assertIn('<option value="mensal" >Este Mês</option>', resposta.text)

    def test_fluxo_geral_antigo_e_tratado_como_mensal(self):
        resposta = self.client.get('/admin/dashboard?fluxo_periodo=geral')

        self.assertEqual(resposta.status_code, 200)
        self.assertIn('<option value="mensal" selected>Este Mês</option>', resposta.text)

    def test_os_abertas_e_faturamento_fechado_hoje_usam_criterios_distintos(self):
        hoje = date.today()
        aberta_hoje_fechada_hoje = OrdensServico(
            cliente_id=self.cliente.id, data_emissao=datetime.combine(hoje, time.min),
            data_entrega_prevista=hoje, data_saida_veiculo=hoje,
            status='Finalizada', valor_geral=500
        )
        aberta_hoje_sem_fechamento = OrdensServico(
            cliente_id=self.cliente.id, data_emissao=datetime.combine(hoje, time.min),
            data_entrega_prevista=hoje, valor_geral=1000
        )
        aberta_ontem_fechada_hoje = OrdensServico(
            cliente_id=self.cliente.id, data_emissao=datetime.combine(hoje - timedelta(days=1), time.min),
            data_entrega_prevista=hoje, data_saida_veiculo=hoje,
            status='Finalizada', valor_geral=300
        )
        db.session.add_all([aberta_hoje_fechada_hoje, aberta_hoje_sem_fechamento, aberta_ontem_fechada_hoje])
        db.session.flush()
        db.session.add_all([
            FechamentoOS(os_id=aberta_hoje_fechada_hoje.id, data_referencia=hoje),
            FechamentoOS(os_id=aberta_ontem_fechada_hoje.id, data_referencia=hoje),
        ])
        db.session.commit()

        resposta = self.client.get('/admin/dashboard')

        self.assertEqual(resposta.status_code, 200)
        self.assertIn('OS Abertas Hoje', resposta.text)
        self.assertIn('>2</h3>', resposta.text)
        self.assertIn('Faturamento fechado hoje:', resposta.text)
        self.assertIn('R$ 800,00', resposta.text)

    def test_transacoes_cartao_somam_a_parcela_do_dia(self):
        hoje = date.today()
        cartao = CartaoCredito(nome='CARTAO TESTE')
        db.session.add(cartao)
        db.session.flush()
        db.session.add_all([
            # 2ª parcela de uma compra de 300 em 3x cai hoje: entra 100, não 300
            CompraCartao(cartao_id=cartao.id, data_compra=hoje, local_compra='PNEUS',
                         valor_total=Decimal('300.00'), parcela_atual=2, total_parcelas=3),
            CompraCartao(cartao_id=cartao.id, data_compra=hoje, local_compra='POSTO',
                         valor_total=Decimal('45.50'), parcela_atual=1, total_parcelas=1),
            CompraCartao(cartao_id=cartao.id, data_compra=hoje - timedelta(days=1), local_compra='ONTEM',
                         valor_total=Decimal('999.00'), parcela_atual=1, total_parcelas=1),
        ])
        db.session.commit()

        resposta = self.client.get('/admin/dashboard')

        self.assertEqual(resposta.status_code, 200)
        card = resposta.text.split('Transações Cartão', 1)[1].split('</small>', 1)[0]
        self.assertIn('R$ 145,50', card)
        self.assertIn('Parcelas de hoje', card)
