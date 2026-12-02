"""Busca de clientes por nome, nome fantasia e documento em SQLite isolado."""
import unittest
import test_duplicidade
from app import db
from app.models import Cliente


class BuscaClienteTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def buscar(self, termo, **extra):
        params = {'q': termo, 'incluir_inativos': 'false', **extra}
        resposta = self.client.get('/clientes/api/buscar', query_string=params)
        self.assertEqual(resposta.status_code, 200)
        return resposta.json

    def test_encontra_por_nome_fantasia_parcial_sem_case(self):
        self.cliente.nome_fantasia = 'Auto Peças Estrela'
        db.session.commit()
        achados = self.buscar('peças estr')
        self.assertEqual([c['id'] for c in achados], [self.cliente.id])
        self.assertEqual(achados[0]['nome_fantasia'], 'Auto Peças Estrela')

    def test_continua_encontrando_por_nome_e_documento(self):
        self.assertEqual([c['id'] for c in self.buscar('cliente teste')], [self.cliente.id])
        self.assertEqual([c['id'] for c in self.buscar('12345678901')], [self.cliente.id])

    def test_inativo_nao_aparece(self):
        self.cliente.nome_fantasia = 'FANTASIA UNICA'
        self.cliente.ativo = False
        db.session.commit()
        self.assertEqual(self.buscar('fantasia unica'), [])
        self.assertEqual(len(self.buscar('fantasia unica', incluir_inativos='true')), 1)

    def test_nome_fantasia_vem_no_json(self):
        self.assertEqual(self.buscar('CLIENTE TESTE')[0]['nome_fantasia'], 'TESTE')


if __name__ == '__main__':
    unittest.main()
