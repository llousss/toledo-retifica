"""Executar: python -m unittest discover -s tests -v (SQLite em memória)."""
import unittest
from decimal import Decimal
from datetime import date
from werkzeug.datastructures import MultiDict

from app import create_app, db
from config import Config
from app.models import Usuario, Role, Cliente, ContasPagar, Recebiveis, CartaoCredito, CompraCartao, ProdutoServico, MovimentacaoEstoque
from app.utils.duplicidade import encontrar_duplicados


class DuplicidadeTest(unittest.TestCase):
    def setUp(self):
        self.config_anterior = {k: getattr(Config, k, None) for k in ('SQLALCHEMY_DATABASE_URI', 'SECRET_KEY', 'WTF_CSRF_ENABLED', 'RATELIMIT_ENABLED')}
        Config.SQLALCHEMY_DATABASE_URI = 'sqlite:///:memory:'
        Config.SECRET_KEY = 'teste-isolado'
        Config.WTF_CSRF_ENABLED = False
        Config.RATELIMIT_ENABLED = False
        self.app = create_app()
        self.app.config['TESTING'] = True
        self.ctx = self.app.app_context()
        self.ctx.push()
        db.create_all()
        db.session.add(Role(id=1, nome='Master'))
        db.session.add(Usuario(id=1, nome='Teste', email='teste@example.invalid', senha_hash='teste', role_id=1, forcar_troca_senha=False))
        self.cliente = Cliente(nome='CLIENTE TESTE', nome_fantasia='TESTE', rg_cnpj='12345678901', cpf_ie='123', email='teste@example.invalid', cep='12345678', endereco='RUA', bairro='BAIRRO', cidade='CIDADE', estado='SP', telefone='1199999999', celular='11999999999')
        db.session.add(self.cliente)
        db.session.commit()
        self.client = self.app.test_client()
        with self.client.session_transaction() as sessao:
            sessao['_user_id'] = '1'
            sessao['_fresh'] = True

    def tearDown(self):
        db.session.remove()
        db.drop_all()
        db.engine.dispose()
        self.ctx.pop()
        for key, value in self.config_anterior.items():
            if value is None:
                delattr(Config, key)
            else:
                setattr(Config, key, value)

    def post(self, path, data):
        return self.client.post(path, data=data, headers={'X-Duplicidade-UI': '1'})

    def test_conta_bloqueio_confirmacao_e_flash(self):
        dados = {'cedente':'Fornecedor', 'vencimento':'2026-09-10', 'valor':'100,00', 'filial':'toledo'}
        self.assertEqual(self.post('/financeiro/contas-pagar/nova', dados).status_code, 200)
        aviso = self.post('/financeiro/contas-pagar/nova', dados)
        self.assertEqual(aviso.status_code, 409)
        self.assertEqual(ContasPagar.query.count(), 1)
        dados['_confirmacao_duplicidade'] = aviso.json['token']
        resultado = self.post('/financeiro/contas-pagar/nova', dados)
        self.assertIn('redirect', resultado.json)
        self.assertEqual(ContasPagar.query.count(), 2)
        with self.client.session_transaction() as sessao:
            self.assertTrue(sessao.get('_flashes'))

    def test_token_nao_autoriza_dados_alterados(self):
        dados = {'cedente':'Fornecedor','vencimento':'2026-09-10','valor':'100','filial':'toledo'}
        self.post('/financeiro/contas-pagar/nova', dados)
        dados['_confirmacao_duplicidade'] = self.post('/financeiro/contas-pagar/nova', dados).json['token']
        dados['observacoes'] = 'alterado'
        self.assertEqual(self.post('/financeiro/contas-pagar/nova', dados).status_code, 409)
        self.assertEqual(ContasPagar.query.count(), 1)

    def test_parcela_posterior_impede_lote_inteiro(self):
        db.session.add(ContasPagar(cedente='Fornecedor (2/3)', valor=100, data_vencimento=date(2026,10,10), filial='toledo'))
        db.session.commit()
        dados={'cedente':' fornecedor ','vencimento':'2026-09-10','valor':'300','filial':'toledo','programar_conta':'on','tipo_recorrencia':'parcelada','quantidade_meses':'3'}
        self.assertEqual(self.post('/financeiro/contas-pagar/nova',dados).status_code,409)
        self.assertEqual(ContasPagar.query.count(),1)

    def test_filial_diferente_permitida(self):
        dados={'cedente':'Fornecedor','vencimento':'2026-09-10','valor':'100','filial':'toledo'}
        self.post('/financeiro/contas-pagar/nova',dados)
        dados['filial']='norte'
        self.assertEqual(self.post('/financeiro/contas-pagar/nova',dados).status_code,200)
        self.assertEqual(ContasPagar.query.count(),2)

    def test_recebivel_pago_e_datas_manuais(self):
        db.session.add(Recebiveis(cliente_id=self.cliente.id,valor=100,data_vencimento=date(2026,11,20),filial='toledo',status='Recebido'))
        db.session.commit()
        dados=MultiDict({'cliente_id':str(self.cliente.id),'valor':'200','total_parcelas':'2','data_vencimento':'2026-09-10','filial':'toledo','is_datas_manuais':'on'})
        dados.setlist('datas_manuais[]',['2026-10-20','2026-11-20'])
        aviso=self.post('/financeiro/recebiveis/novo',dados)
        self.assertEqual(aviso.status_code,409)
        self.assertEqual(Recebiveis.query.count(),1)
        dados['_confirmacao_duplicidade']=aviso.json['token']
        self.assertEqual(self.post('/financeiro/recebiveis/novo',dados).status_code,200)
        self.assertEqual(Recebiveis.query.count(),3)

    def dados_cliente(self):
        return {'tipo_pessoa':'Fisica','nome':'Outra Pessoa','rg_cnpj':'123.456.789-01','cpf_ie':'123','email':'teste@example.invalid','cep':'12345678','endereco':'Rua','bairro':'Bairro','cidade':'Cidade','estado':'SP','telefone':'1199999999','celular':'11999999999','ativo':True}

    def test_cliente_rapido_json(self):
        dados=self.dados_cliente()
        aviso=self.client.post('/clientes/api/cadastrar_rapido',json=dados)
        self.assertEqual(aviso.status_code,409)
        self.assertEqual(Cliente.query.count(),1)
        dados['_confirmacao_duplicidade']=aviso.json['token']
        self.assertTrue(self.client.post('/clientes/api/cadastrar_rapido',json=dados).json['success'])
        self.assertEqual(Cliente.query.count(),2)

    def test_cliente_normal_nome_inativo(self):
        self.cliente.ativo=False
        db.session.commit()
        dados=self.dados_cliente()
        dados.update(nome='  cliente   teste ',rg_cnpj='99999999999',ativo='on')
        aviso=self.post('/clientes/novo',dados)
        self.assertEqual(aviso.status_code,409)
        dados['_confirmacao_duplicidade']=aviso.json['token']
        self.assertEqual(self.post('/clientes/novo',dados).status_code,200)
        self.assertEqual(Cliente.query.count(),2)

    def test_catalogo_estoque_so_apos_confirmar(self):
        db.session.add(ProdutoServico(tipo='peca',descricao='FILTRO DE ÓLEO',valor_unitario=10))
        db.session.commit()
        dados={'tipo':'peca','descricao':' filtro  de óleo ','valor_unitario':'20','quantidade_inicial':'5'}
        aviso=self.post('/produtos/novo',dados)
        self.assertEqual(aviso.status_code,409)
        self.assertEqual(MovimentacaoEstoque.query.count(),0)
        dados['_confirmacao_duplicidade']=aviso.json['token']
        self.assertEqual(self.post('/produtos/novo',dados).status_code,200)
        self.assertEqual(ProdutoServico.query.count(),2)
        self.assertEqual(MovimentacaoEstoque.query.one().quantidade,Decimal('5'))

    def test_cartao_nome_unico(self):
        db.session.add(CartaoCredito(nome='EMPRESA'))
        db.session.commit()
        aviso=self.post('/financeiro/cartoes/novo-cartao',{'nome':' empresa '})
        self.assertEqual(aviso.status_code,409)
        self.assertTrue(aviso.json['bloqueado'])
        self.assertIsNone(aviso.json['token'])
        self.assertEqual(CartaoCredito.query.count(),1)

    def test_compra_parcelada(self):
        cartao=CartaoCredito(nome='EMPRESA')
        db.session.add(cartao)
        db.session.commit()
        dados={'cartao_id':str(cartao.id),'local':'Loja','data':'2026-09-10','valor':'300','parcelas':'3'}
        self.post('/financeiro/cartoes/nova-compra',dados)
        aviso=self.post('/financeiro/cartoes/nova-compra',dados)
        self.assertEqual(aviso.status_code,409)
        self.assertEqual(aviso.json['total'],3)
        self.assertEqual(CompraCartao.query.count(),3)
        dados['_confirmacao_duplicidade']=aviso.json['token']
        self.post('/financeiro/cartoes/nova-compra',dados)
        self.assertEqual(CompraCartao.query.count(),6)

    def test_post_sem_javascript_tem_confirmacao(self):
        db.session.add(ProdutoServico(tipo='peca',descricao='FILTRO'))
        db.session.commit()
        resposta=self.client.post('/produtos/novo',data={'tipo':'peca','descricao':'FILTRO'})
        self.assertEqual(resposta.status_code,409)
        self.assertIn('Sim, criar mesmo assim',resposta.text)
        self.assertEqual(ProdutoServico.query.count(),1)

    def test_sem_permissao_nao_expoe_duplicados(self):
        db.session.get(Usuario, 1).role_id=None
        db.session.commit()
        resposta=self.post('/clientes/novo',self.dados_cliente())
        self.assertEqual(resposta.status_code,403)


if __name__ == '__main__':
    unittest.main()
