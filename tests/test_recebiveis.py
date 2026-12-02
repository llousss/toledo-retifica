"""Regressões de status e edição usando somente SQLite em memória."""
from datetime import date, timedelta
from decimal import Decimal
from flask import template_rendered
import test_duplicidade
from app import db
from app.models import Recebiveis
import unittest


class RecebiveisTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def criar(self, status, dias, filial='toledo'):
        item = Recebiveis(cliente_id=self.cliente.id, valor=100, tipo='boleto',
            data_vencimento=date.today() + timedelta(days=dias), status=status,
            filial=filial, forma_pagamento_texto='DESTINATÁRIO TESTE')
        db.session.add(item)
        db.session.commit()
        return item

    def editar(self, item, status, dias):
        return self.client.post(f'/financeiro/recebiveis/editar/{item.id}', data={
            'cliente_id': str(self.cliente.id), 'valor': '150,00', 'tipo': 'cheque',
            'data_vencimento': (date.today() + timedelta(days=dias)).isoformat(),
            'status': status, 'passado_para': 'NOVO DESTINATÁRIO', 'filial': 'toledo'})

    def test_editar_pago_reabrir_pagar_excluir(self):
        item = self.criar('Recebido', -1)
        self.assertEqual(self.editar(item, 'Pendente', 1).status_code, 302)
        db.session.refresh(item)
        self.assertEqual(item.status, 'Pendente')
        self.assertEqual(item.valor, Decimal('150.00'))
        self.assertEqual(item.forma_pagamento_texto, 'NOVO DESTINATÁRIO')
        self.client.post(f'/financeiro/recebiveis/dar-baixa/{item.id}')
        db.session.refresh(item)
        self.assertEqual(item.status, 'Recebido')
        self.editar(item, 'Recebido', -1)
        self.assertEqual(item.status, 'Recebido')
        self.client.post(f'/financeiro/recebiveis/excluir/{item.id}')
        self.assertEqual(Recebiveis.query.count(), 0)

    def test_vencido_virtual_e_status_invalido_sem_alteracoes(self):
        item = self.criar('Recebido', 1)
        for status in ['Vencido', 'qualquer']:
            resposta = self.editar(item, status, 1)
            self.assertEqual(resposta.status_code, 302)
            db.session.refresh(item)
            self.assertEqual(item.status, 'Recebido')
            self.assertEqual(item.valor, Decimal('100'))
        self.editar(item, 'Vencido', -1)
        db.session.refresh(item)
        self.assertEqual(item.status, 'Pendente')

    def test_filtros_datas_total_e_coluna(self):
        pago = self.criar('Recebido', -2)
        vencido = self.criar('Pendente', -1)
        pendente = self.criar('Pendente', 0)
        boleto = self.criar('Boleto Pendente', -1)
        self.criar('Pendente', -1, 'norte')
        for filtro, esperados in [('pago', [pago.id]), ('vencido', [vencido.id, boleto.id]),
                                  ('pendente', [pendente.id]), ('boleto_pendente', [boleto.id])]:
            contextos = []
            def capturar(sender, template, context, **extra):
                contextos.append(context)
            with template_rendered.connected_to(capturar, self.app):
                resposta = self.client.get('/financeiro/recebiveis', query_string={
                    'mes': 0, 'ano': 0, 'status': filtro, 'filial': 'toledo'})
            self.assertEqual(resposta.status_code, 200)
            self.assertEqual(sorted(r.id for r in contextos[0]['recebiveis']), sorted(esperados))
            self.assertEqual(contextos[0]['total_valor'], 100 * len(esperados))
            self.assertIn('Passado para', resposta.text)
            self.assertIn('DESTINATÁRIO TESTE', resposta.text)
            self.assertEqual(resposta.text.count('onclick="abrirModalEdicao(this)"'), len(esperados))

    def test_boleto_pendente_e_chegada(self):
        item = self.criar('Recebido', -1)
        self.editar(item, 'Boleto Pendente', -1)
        db.session.refresh(item)
        self.assertEqual(item.status, 'Boleto Pendente')
        self.client.post(f'/financeiro/recebiveis/boleto-chegou/{item.id}')
        db.session.refresh(item)
        self.assertEqual(item.status, 'Pendente')


if __name__ == '__main__':
    unittest.main()
