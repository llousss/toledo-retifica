"""Cadastro pendente em SQLite isolado; nunca usa o banco configurado."""
import unittest
from datetime import date
from unittest.mock import patch
from sqlalchemy import update
import test_duplicidade
import test_relatorios
import test_os_reabertura
from app import db
from app.models import (Cliente, OrdensServico, Veiculo, FechamentoOS, ProdutoServico,
                        MovimentacaoEstoque, LogSistema, Usuario, Role, Modulo)
from app.utils.cadastro_cliente import pendencias_cadastro, normalizar_cadastro, validar_dados


class CadastroPendenteTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown
    criar = test_relatorios.RelatoriosTest.criar
    dados_cliente = test_duplicidade.DuplicidadeTest.dados_cliente
    dados_edicao = test_os_reabertura.ReaberturaTest.dados_edicao

    def minimo(self, tipo='Fisica', nome='PRÉ CADASTRO'):
        resposta = self.client.post('/clientes/api/cadastrar_rapido', json={'tipo_pessoa': tipo, 'nome': nome})
        self.assertEqual(resposta.status_code, 200)
        self.assertFalse(resposta.json['cadastro_completo'])
        return db.session.get(Cliente, resposta.json['id'])

    def test_abertura_edicao_e_regularizacao_mesmo_cliente(self):
        cliente = self.minimo()
        self.assertEqual(cliente.email, '')
        self.assertEqual(cliente.rg_cnpj, '')
        self.assertEqual(cliente.nome_fantasia, 'PF - PRÉ CADASTRO')
        self.cliente = cliente
        dados = self.dados_edicao(None, [(None, 'SERVIÇO', 1, 'servico')])
        self.client.post('/os/nova', data=dados)
        ordem = OrdensServico.query.one()
        self.assertEqual(ordem.status, 'Aberta')
        vid, cid = ordem.veiculo_id, cliente.id
        self.client.post(f'/os/editar/{ordem.id}', data=self.dados_edicao(ordem, [(ordem.os_itens[0].id, 'SERVIÇO', 2, 'servico')]))
        db.session.refresh(ordem)
        self.assertEqual(ordem.valor_geral, 200)
        resposta = self.client.post(f'/os/finalizar/{ordem.id}', follow_redirects=True)
        self.assertIn('Cadastro pendente', resposta.text)
        self.assertIn('Completar cadastro', resposta.text)
        completo = self.dados_cliente()
        completo['nome'] = cliente.nome
        resposta = self.client.post(f'/clientes/api/completar/{cid}', json=completo)
        self.assertTrue(resposta.json['cadastro_completo'])
        self.assertEqual(Cliente.query.count(), 2)
        self.assertEqual((ordem.cliente_id, ordem.veiculo_id), (cid, vid))
        self.assertEqual(db.session.get(Veiculo, vid).cliente_id, cid)
        self.client.post(f'/os/finalizar/{ordem.id}')
        db.session.refresh(ordem)
        self.assertEqual(ordem.status, 'Finalizada')

    def test_cliente_existente_incompleto_abre_os(self):
        self.cliente.email = ''
        db.session.commit()
        resposta = self.client.post('/os/nova', data=self.dados_edicao(None, []))
        self.assertEqual(resposta.status_code, 302)
        self.assertEqual(OrdensServico.query.one().cliente_id, self.cliente.id)

    def test_bloqueio_sem_efeitos_e_sem_confiar_no_browser(self):
        ordem, _ = self.criar()
        self.cliente.email = '  '
        db.session.commit()
        with patch('app.routes.os.baixar_estoque') as baixar:
            self.client.post(f'/os/finalizar/{ordem.id}', data={'cadastro_completo': 'true'})
            baixar.assert_not_called()
        db.session.expire_all()
        self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(ordem.fechamento.data_referencia, date(2020, 1, 1))
        self.assertEqual(ProdutoServico.query.one().quantidade_atual, 10)
        self.assertEqual(MovimentacaoEstoque.query.count(), 0)
        self.assertEqual(LogSistema.query.count(), 0)

    def test_sem_fechamento_nao_cria_ao_bloquear(self):
        ordem, _ = self.criar(fechamento=False)
        self.cliente.telefone = ''
        db.session.commit()
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.assertEqual(FechamentoOS.query.count(), 0)
        self.assertEqual(ordem.status, 'Aberta')

    def test_cliente_ausente_e_invalido_bloqueiam(self):
        ordem, _ = self.criar()
        for cid in (None, 999999):
            ordem.cliente_id = cid
            db.session.commit()
            resposta = self.client.post(f'/os/finalizar/{ordem.id}')
            self.assertIn('/os/editar/', resposta.location)
            self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(MovimentacaoEstoque.query.count(), 0)

    def test_consulta_dados_atuais_mesmo_com_objeto_em_cache(self):
        ordem, _ = self.criar()
        self.assertTrue(self.cliente.email)
        db.session.execute(update(Cliente).where(Cliente.id == self.cliente.id).values(email=''),
                           execution_options={'synchronize_session': False})
        self.assertTrue(self.cliente.email)
        self.client.post(f'/os/finalizar/{ordem.id}')
        db.session.refresh(ordem)
        self.assertEqual(ordem.status, 'Aberta')

    def test_reaberta_exige_cadastro_completo(self):
        ordem, _ = self.criar()
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.cliente.email = ''
        db.session.commit()
        self.assertEqual(ordem.status, 'Finalizada')  # sem mudança retroativa
        self.client.post(f'/os/reabrir/{ordem.id}', data={'motivo_reabertura': 'Revisão'})
        movimentos = MovimentacaoEstoque.query.count()
        data_anterior = ordem.fechamento.data_referencia
        self.client.post(f'/os/finalizar/{ordem.id}')
        db.session.expire_all()
        self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(MovimentacaoEstoque.query.count(), movimentos)
        self.assertEqual(ordem.fechamento.data_referencia, data_anterior)
        self.assertEqual(ProdutoServico.query.one().quantidade_atual, 10)

    def test_unica_regra_campos_mascaras_e_pessoa_juridica(self):
        dados = normalizar_cadastro(self.dados_cliente())
        validar_dados(dados)
        for campo in dados:
            if campo == 'nome_fantasia':
                continue
            incompleto = dict(dados, **{campo: ' .-/()__ '})
            with self.subTest(campo=campo):
                self.assertTrue(pendencias_cadastro(incompleto))
                with self.assertRaises(ValueError):
                    validar_dados(incompleto)
        pj = self.minimo('Juridica', 'EMPRESA')
        self.assertEqual(pj.nome_fantasia, '')
        self.assertIn('Nome Fantasia', pj.pendencias_cadastro)
        self.assertIn('Inscrição estadual', pj.pendencias_cadastro)
        dados.update(tipo_pessoa='Juridica', nome_fantasia='')
        self.assertEqual(self.client.post('/clientes/novo', data=dict(dados, rg_cnpj='88888888888888', nome='NOVA EMPRESA')).status_code, 400)
        self.assertEqual(self.client.post(f'/clientes/api/completar/{pj.id}', json=dados).status_code, 400)

    def test_minimos_invalidos_e_email_formato(self):
        for dados in ({'nome': 'Pessoa'}, {'tipo_pessoa': 'Fisica', 'nome': '  '},
                      {'tipo_pessoa': 'Outra', 'nome': 'Pessoa'},
                      {'tipo_pessoa': 'Fisica', 'nome': 'Pessoa', 'email': 'invalido'}):
            self.assertEqual(self.client.post('/clientes/api/cadastrar_rapido', json=dados).status_code, 400)
        self.assertEqual(Cliente.query.count(), 1)

    def test_homonimos_exigem_confirmacao_sem_vinculo_automatico(self):
        primeiro = self.minimo()
        dados = dict(tipo_pessoa='Fisica', nome=primeiro.nome)
        resposta = self.client.post('/clientes/api/cadastrar_rapido', json=dados)
        self.assertEqual(resposta.status_code, 409)
        self.assertEqual(Cliente.query.count(), 2)
        dados['_confirmacao_duplicidade'] = resposta.json['token']
        resposta = self.client.post('/clientes/api/cadastrar_rapido', json=dados)
        self.assertNotEqual(resposta.json['id'], primeiro.id)
        self.assertEqual(Cliente.query.count(), 3)

    def test_permissao_os_consulta_mas_nao_altera_cliente(self):
        usuario = db.session.get(Usuario, 1)
        role = Role(id=3, nome='Operador')
        modulo = Modulo(nome='OS', chave='os')
        db.session.add_all([role, modulo]); db.session.flush()
        usuario.role_id = 3; usuario.modulos_diretos.append(modulo)
        db.session.commit()
        self.assertEqual(self.client.get('/clientes/api/buscar?q=TESTE').status_code, 200)
        self.assertEqual(self.client.get(f'/clientes/api/get/{self.cliente.id}').status_code, 200)
        for path in ('/clientes/api/cadastrar_rapido', f'/clientes/api/completar/{self.cliente.id}'):
            self.assertEqual(self.client.post(path, json=self.dados_cliente()).status_code, 403)
        pagina = self.client.get('/os/nova')
        self.assertIn('usuário autorizado', pagina.text)
        self.assertNotIn('id="novoCadastroCliente"', pagina.text)

    def test_csrf_regularizacao_e_formularios_separados(self):
        self.app.config['WTF_CSRF_ENABLED'] = True
        self.assertEqual(self.client.post(f'/clientes/api/completar/{self.cliente.id}', json=self.dados_cliente()).status_code, 400)
        pagina = self.client.get('/os/nova')
        parser = test_relatorios.Forms(); parser.feed(pagina.text)
        self.assertFalse(parser.nested)
        self.assertEqual(parser.depth, 0)

    def test_busca_listas_documento_e_bloqueio_visual(self):
        self.cliente = self.minimo()
        self.client.post('/os/nova', data=self.dados_edicao(None, []))
        ordem = OrdensServico.query.one()
        for path in ('/clientes/', '/os/', f'/os/editar/{ordem.id}', f'/os/visualizar/{ordem.id}', '/financeiro/recebiveis'):
            with self.subTest(path=path):
                self.assertEqual(self.client.get(path).status_code, 200)
        pagina = self.client.get('/os/').text
        self.assertIn('Completar cadastro', pagina)
        self.assertNotIn('title="Finalizar OS"', pagina)
        dados = self.client.get(f'/clientes/api/get/{self.cliente.id}').json
        self.assertEqual(dados['campos_faltantes'], self.cliente.pendencias_cadastro)


if __name__ == '__main__':
    unittest.main()
