"""Catálogo e migração: testes apenas em SQLite em memória."""
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from sqlalchemy import inspect, text
import test_duplicidade
from app import db
from app.models import ProdutoServico, MovimentacaoEstoque, OSItem, OrdensServico
from app.utils.precificacao import precificar_catalogo
from catalogo_precificacao_migration import migrar_precificacao


class PrecificacaoTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def dados(self, **alteracoes):
        dados = dict(tipo='peca', descricao='CAMISA', valor_custo='R$ 10,00',
                     percentual_venda='70', valor_unitario='9999', quantidade_inicial='2',
                     estoque_minimo='1', unidade_medida='UN')
        dados.update(alteracoes)
        return dados

    def test_criar_calcula_no_servidor_e_disponibiliza_venda_para_os(self):
        resposta = self.client.post('/produtos/novo', data=self.dados())
        self.assertEqual(resposta.status_code, 302)
        item = ProdutoServico.query.one()
        self.assertEqual((item.valor_custo, item.percentual_venda, item.valor_unitario),
                         (Decimal('10'), Decimal('70'), Decimal('17')))
        self.assertEqual(MovimentacaoEstoque.query.one().quantidade, Decimal('2'))
        self.assertEqual(self.client.get(f'/produtos/api/get/{item.id}').json['valor'], 17)
        self.assertEqual(self.client.get('/produtos/api/buscar?q=CAMISA').json[0]['valor'], 17)
        pagina = self.client.get('/produtos/').text
        self.assertIn('Valor de custo', pagina)
        self.assertIn('70,00%', pagina)
        self.assertIn('R$ 17,00', pagina)

    def test_edicao_recalcula_sem_alterar_os_anterior_e_exclusao(self):
        self.client.post('/produtos/novo', data=self.dados())
        produto = ProdutoServico.query.one()
        ordem = OrdensServico(cliente_id=self.cliente.id, data_entrega_prevista=date.today())
        db.session.add(ordem)
        db.session.flush()
        item_os = OSItem(os_id=ordem.id, tipo='peca', descricao='CAMISA', quantidade=1, valor_unitario=17, valor_total=17)
        db.session.add(item_os)
        db.session.commit()
        resposta = self.client.post(f'/produtos/editar/{produto.id}', data=self.dados(valor_custo='20,00', percentual_venda='12.50'))
        self.assertEqual(resposta.status_code, 302)
        db.session.refresh(produto)
        self.assertEqual(produto.valor_unitario, Decimal('22.50'))
        db.session.refresh(item_os)
        self.assertEqual(item_os.valor_total, Decimal('17'))
        pid = produto.id
        self.client.post(f'/produtos/excluir/{pid}')
        self.assertIsNone(db.session.get(ProdutoServico, pid))
        self.assertEqual(MovimentacaoEstoque.query.count(), 0)
        self.assertEqual(OSItem.query.count(), 1)

    def test_sem_custo_preserva_venda_manual_e_servicos(self):
        for tipo in ['peca', 'servico']:
            with self.subTest(tipo=tipo):
                self.client.post('/produtos/novo', data=self.dados(tipo=tipo, descricao=tipo, valor_custo='', percentual_venda='', valor_unitario='R$ 125,50'))
                produto = ProdutoServico.query.filter_by(tipo=tipo).one()
                self.assertIsNone(produto.valor_custo)
                self.assertIsNone(produto.percentual_venda)
                self.assertEqual(produto.valor_unitario, Decimal('125.50'))
                self.client.post(f'/produtos/editar/{produto.id}', data=self.dados(valor_custo='', percentual_venda='', valor_unitario='125,50'))
                db.session.refresh(produto)
                self.assertEqual(produto.valor_unitario, Decimal('125.50'))

    def test_arredondamento_percentual_fracionado_zero_e_milhar(self):
        for custo, percentual, esperado in [('10,00', '70', '17.00'), ('0,05', '10', '0.06'),
                ('1.234,56', '12,50', '1388.88'), ('10', '0', '10.00'), ('0', '70', '0.00')]:
            with self.subTest(custo=custo, percentual=percentual):
                self.assertEqual(precificar_catalogo(self.dados(valor_custo=custo, percentual_venda=percentual), 'peca')[2], Decimal(esperado))

    def test_invalidos_rejeitados_sem_gravar(self):
        casos = [dict(valor_custo='-1'), dict(percentual_venda='-1'), dict(valor_custo='NaN'),
                 dict(percentual_venda='Infinity'), dict(valor_custo='10,001'), dict(percentual_venda='100000'),
                 dict(valor_custo='99999999.99', percentual_venda='70'), dict(valor_custo=''),
                 dict(percentual_venda=''), dict(valor_custo='', percentual_venda='', valor_unitario='abc')]
        for alteracoes in casos:
            with self.subTest(alteracoes=alteracoes):
                self.client.post('/produtos/novo', data=self.dados(**alteracoes))
                self.assertEqual(ProdutoServico.query.count(), 0)
                self.assertEqual(MovimentacaoEstoque.query.count(), 0)

    def test_edicao_invalida_preserva_valores(self):
        self.client.post('/produtos/novo', data=self.dados())
        produto = ProdutoServico.query.one()
        self.client.post(f'/produtos/editar/{produto.id}', data=self.dados(valor_custo='-1', descricao='ALTERADO'))
        db.session.refresh(produto)
        self.assertEqual(produto.descricao, 'CAMISA')
        self.assertEqual(produto.valor_unitario, Decimal('17'))

    def test_duplicidade_preserva_custo_e_percentual_na_confirmacao(self):
        dados = self.dados()
        self.client.post('/produtos/novo', data=dados)
        resposta = self.client.post('/produtos/novo', data=dados, headers={'X-Duplicidade-UI': '1'})
        self.assertEqual(resposta.status_code, 409)
        self.assertEqual(ProdutoServico.query.count(), 1)
        dados['_confirmacao_duplicidade'] = resposta.json['token']
        self.client.post('/produtos/novo', data=dados, headers={'X-Duplicidade-UI': '1'})
        self.assertEqual(ProdutoServico.query.count(), 2)
        self.assertTrue(all(p.valor_unitario == Decimal('17') for p in ProdutoServico.query.all()))

    def test_falha_estoque_reverte_cadastro_inteiro(self):
        with patch('app.routes.produtos.MovimentacaoEstoque', side_effect=RuntimeError('falha simulada')):
            self.client.post('/produtos/novo', data=self.dados())
        self.assertEqual(ProdutoServico.query.count(), 0)

    def test_migracao_repetivel_preserva_preco_e_dados_preenchidos(self):
        self.assertEqual(str(db.engine.url), 'sqlite:///:memory:')
        # Simula a tabela antiga somente no banco de teste descartável.
        db.session.execute(text('DROP TABLE produtos_servicos'))
        db.session.execute(text('CREATE TABLE produtos_servicos (id INTEGER PRIMARY KEY, valor_unitario NUMERIC(10,2))'))
        db.session.execute(text('INSERT INTO produtos_servicos VALUES (1, 42.50)'))
        db.session.commit()
        migrar_precificacao()
        self.assertEqual({c['name'] for c in inspect(db.engine).get_columns('produtos_servicos')},
                         {'id', 'valor_unitario', 'valor_custo', 'percentual_venda'})
        linha = db.session.execute(text('SELECT valor_unitario, valor_custo, percentual_venda FROM produtos_servicos')).one()
        self.assertEqual(tuple(linha), (42.5, None, None))
        db.session.execute(text('UPDATE produtos_servicos SET valor_custo=25, percentual_venda=70'))
        db.session.commit()
        migrar_precificacao()
        self.assertEqual(tuple(db.session.execute(text('SELECT valor_unitario, valor_custo, percentual_venda FROM produtos_servicos')).one()), (42.5, 25, 70))


if __name__ == '__main__':
    unittest.main()
