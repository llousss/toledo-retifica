"""Filtros de busca e status na tela de Controle de Estoque em SQLite isolado."""
import re
import unittest
from decimal import Decimal
import test_duplicidade
from app import db
from app.models import ProdutoServico


class EstoqueFiltrosTest(unittest.TestCase):
    setUp_base = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def setUp(self):
        self.setUp_base()
        ProdutoServico.query.delete()
        def peca(desc, qtd, minimo):
            p = ProdutoServico(tipo='peca', descricao=desc, valor_unitario=Decimal('10'), valor_custo=Decimal('5'),
                               percentual_venda=Decimal('100'), estoque_minimo=Decimal(minimo),
                               unidade_medida='UN', quantidade_atual=Decimal(qtd))
            db.session.add(p)
            return p
        self.esgotada = peca('FILTRO DE OLEO', 0, 2)
        self.abaixo = peca('PASTILHA DE FREIO', 1, 5)
        self.normal = peca('VELA DE IGNICAO', 10, 3)
        db.session.add(ProdutoServico(tipo='servico', descricao='TROCA DE OLEO', valor_unitario=Decimal('50')))
        db.session.commit()

    def ids_na_tabela(self, **params):
        resposta = self.client.get('/produtos/estoque', query_string=params)
        self.assertEqual(resposta.status_code, 200)
        html = resposta.get_data(as_text=True)
        return {int(i) for i in re.findall(r'ID: #(\d+)', html)}, html

    def test_sem_filtro_lista_todas_as_pecas(self):
        ids, _ = self.ids_na_tabela()
        self.assertEqual(ids, {self.esgotada.id, self.abaixo.id, self.normal.id})

    def test_busca_por_descricao_e_id(self):
        self.assertEqual(self.ids_na_tabela(q='oleo')[0], {self.esgotada.id})
        self.assertEqual(self.ids_na_tabela(q=f'#{self.normal.id}')[0], {self.normal.id})

    def test_filtro_por_status(self):
        self.assertEqual(self.ids_na_tabela(status='esgotado')[0], {self.esgotada.id})
        self.assertEqual(self.ids_na_tabela(status='abaixo')[0], {self.abaixo.id})
        self.assertEqual(self.ids_na_tabela(status='normal')[0], {self.normal.id})

    def test_busca_e_status_combinados(self):
        self.assertEqual(self.ids_na_tabela(q='freio', status='normal')[0], set())
        self.assertEqual(self.ids_na_tabela(q='freio', status='abaixo')[0], {self.abaixo.id})

    def test_cards_ignoram_filtro(self):
        _, html = self.ids_na_tabela(status='normal')
        # Total de unidades das 3 peças (0 + 1 + 10), não só da filtrada.
        self.assertRegex(html, r'>\s*11 <small class="fs-6">unidades')

    def test_movimentar_mantem_filtro(self):
        resposta = self.client.post(f'/produtos/estoque/movimentar/{self.normal.id}', data={
            'tipo_movimento': 'ENTRADA', 'quantidade': '1', 'motivo': 'teste',
            'filtro_q': 'vela', 'filtro_status': 'normal'})
        self.assertEqual(resposta.status_code, 302)
        self.assertIn('q=vela', resposta.location)
        self.assertIn('status=normal', resposta.location)


if __name__ == '__main__':
    unittest.main()
