import io
import unittest
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from unittest.mock import patch
import test_duplicidade
from app import db
from app.models import OrdensServico, OSItem, FechamentoOS, ProdutoServico, MovimentacaoEstoque, Recebiveis, TermoGarantia

class Forms(HTMLParser):
    def __init__(self):
        super().__init__(); self.depth=0; self.nested=False
    def handle_starttag(self, tag, attrs):
        if tag=='form':
            self.nested |= self.depth > 0
            self.depth += 1
    def handle_endtag(self, tag):
        if tag=='form': self.depth -= 1

class RelatoriosTest(unittest.TestCase):
    setUp=test_duplicidade.DuplicidadeTest.setUp
    tearDown=test_duplicidade.DuplicidadeTest.tearDown
    def criar(self, status='Aberta', fechamento=True):
        ordem=OrdensServico(cliente_id=self.cliente.id, data_entrega_prevista=date.today(), data_saida_veiculo=date.today(),status=status,valor_geral=200)
        db.session.add(ordem); db.session.flush()
        item=OSItem(os_id=ordem.id,tipo='peca',descricao='PECA TESTE',quantidade=2,valor_unitario=100,valor_total=200)
        db.session.add(item)
        db.session.add(ProdutoServico(tipo='peca',descricao='PECA TESTE',quantidade_atual=10))
        if fechamento: db.session.add(FechamentoOS(os_id=ordem.id,data_referencia=date(2020,1,1)))
        db.session.commit()
        return ordem,item
    def test_finalizacao_atualiza_data_e_estoque(self):
        ordem,item=self.criar()
        self.client.post(f'/os/finalizar/{ordem.id}',data={'data_referencia':'2026-09-15'})
        db.session.refresh(ordem)
        self.assertEqual(ordem.status,'Finalizada')
        self.assertEqual(ordem.fechamento.data_referencia,date(2026,9,15))
        self.assertEqual(ProdutoServico.query.first().quantidade_atual,8)
        self.assertEqual(MovimentacaoEstoque.query.count(),1)
    def test_finalizacao_sem_fechamento_e_sem_data(self):
        ordem,item=self.criar(fechamento=False)
        self.client.post(f'/os/finalizar/{ordem.id}')
        db.session.refresh(ordem)
        self.assertEqual(ordem.status,'Finalizada')
        self.assertEqual(ordem.fechamento.data_referencia,date.today())
    def test_data_invalida_reverte_finalizacao_e_estoque(self):
        ordem,item=self.criar()
        self.client.post(f'/os/finalizar/{ordem.id}',data={'data_referencia':'invalida'})
        db.session.refresh(ordem)
        self.assertEqual(ordem.status,'Aberta')
        self.assertEqual(ProdutoServico.query.first().quantidade_atual,10)
        self.assertEqual(MovimentacaoEstoque.query.count(),0)
    def test_desconsiderar_reincluir_so_relatorio(self):
        ordem,item=self.criar('Finalizada')
        titulo=Recebiveis(cliente_id=self.cliente.id,os_id=ordem.id,valor=200,status='Recebido')
        db.session.add(titulo);db.session.commit()
        filtros={'filtro_mes':'9','filtro_ano':'2026','filtro_cliente':'TESTE','filtro_os_id':str(ordem.id)}
        for lucro in (0,200):
            r=self.client.post(f'/financeiro/fechamento/alternar-item/{item.id}',data=filtros)
            db.session.refresh(item)
            self.assertEqual(ordem.fechamento.lucro_estimado,lucro)
            self.assertIn('mes=9',r.location)
            self.assertIn('cliente=TESTE',r.location)
            self.assertEqual(ordem.valor_geral,200)
            self.assertEqual(titulo.valor,200)
            self.assertEqual(titulo.status,'Recebido')
            self.assertEqual(ProdutoServico.query.first().quantidade_atual,10)
            self.assertEqual(MovimentacaoEstoque.query.count(),0)
    def test_nao_altera_item_os_aberta(self):
        ordem,item=self.criar()
        self.client.post(f'/financeiro/fechamento/alternar-item/{item.id}')
        db.session.refresh(item);self.assertFalse(item.cancelado)
    def test_render_e_salvar_custos_com_filtros(self):
        ordem,item=self.criar('Finalizada')
        r=self.client.get('/relatorios/fechamento?mes=&ano=&cliente=&os_id=')
        self.assertEqual(r.status_code,200)
        self.assertIn('PECA TESTE',r.text)
        self.assertIn('R$ 0,00',r.text)
        parser=Forms();parser.feed(r.text)
        self.assertFalse(parser.nested);self.assertEqual(parser.depth,0)
        self.assertIn(f'form="formItemRelatorio{item.id}"',r.text)
        r=self.client.post(f'/relatorios/fechamento/editar/{ordem.fechamento.id}',data={'v_pecas_compradas':'R$ 50,25','v_comissao_mecanico':'10,00','filtro_mes':'9','filtro_ano':'2026'})
        db.session.refresh(ordem.fechamento)
        self.assertEqual(ordem.fechamento.lucro_estimado,Decimal('139.75'))
        self.assertIn('mes=9',r.location)

    def dados_termo(self):
        return {
            'descricao_cobertura':'Cobertura total de peças e mão de obra.',
            'prazo_garantia':'90 dias',
            'data_inicio':'2026-09-01',
            'data_termino':'2026-11-30',
            'emissor_nome':'JOAO SILVA',
        }

    def test_gerar_termo_garantia_os_finalizada(self):
        ordem,item=self.criar('Finalizada')
        r=self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=self.dados_termo())
        termo=TermoGarantia.query.filter_by(os_id=ordem.id).first()
        self.assertIsNotNone(termo)
        self.assertEqual(termo.prazo_garantia,'90 dias')
        self.assertIn(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}/imprimir',r.location)

    def test_termo_garantia_bloqueado_para_os_aberta(self):
        ordem,item=self.criar('Aberta')
        r=self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=self.dados_termo())
        self.assertIsNone(TermoGarantia.query.filter_by(os_id=ordem.id).first())
        self.assertIn('/relatorios/documentos',r.location)

    def test_termo_garantia_sem_campos_obrigatorios(self):
        ordem,item=self.criar('Finalizada')
        dados=self.dados_termo(); dados['descricao_cobertura']=''
        r=self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=dados)
        termo=TermoGarantia.query.filter_by(os_id=ordem.id).first()
        self.assertIsNotNone(termo)
        self.assertIsNone(termo.descricao_cobertura)
        self.assertIn(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}/imprimir',r.location)

    def test_termo_garantia_totalmente_em_branco(self):
        ordem,item=self.criar('Finalizada')
        r=self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data={})
        termo=TermoGarantia.query.filter_by(os_id=ordem.id).first()
        self.assertIsNotNone(termo)
        r=self.client.get(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}/imprimir')
        self.assertEqual(r.status_code,200)

    def test_imprimir_termo_garantia_reproduz_certificado_padrao(self):
        ordem,item=self.criar('Finalizada')
        self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=self.dados_termo())
        r=self.client.get(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}/imprimir')
        self.assertEqual(r.status_code,200)
        self.assertIn('CERTIFICADO DE GARANTIA',r.text)
        self.assertIn('NORMAS DE GARANTIA',r.text)
        self.assertIn('PRIMEIRA TROCA DE ÓLEO',r.text)
        self.assertIn('90 dias',r.text)

    def test_editar_termo_garantia_existente(self):
        ordem,item=self.criar('Finalizada')
        self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=self.dados_termo())
        dados=self.dados_termo(); dados['prazo_garantia']='180 dias'
        self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=dados)
        self.assertEqual(TermoGarantia.query.filter_by(os_id=ordem.id).count(),1)
        self.assertEqual(TermoGarantia.query.filter_by(os_id=ordem.id).first().prazo_garantia,'180 dias')

    def test_zip_documentacao_inclui_termo_apenas_quando_existe(self):
        import zipfile, io
        ordem,item=self.criar('Finalizada')
        r=self.client.get(f'/relatorios/documentos/baixar-zip/{ordem.fechamento.id}')
        zf=zipfile.ZipFile(io.BytesIO(r.data))
        self.assertFalse(any('TERMO_DE_GARANTIA' in n for n in zf.namelist()))

        self.client.post(f'/relatorios/documentos/termo-garantia/{ordem.fechamento.id}',data=self.dados_termo())
        r=self.client.get(f'/relatorios/documentos/baixar-zip/{ordem.fechamento.id}')
        zf=zipfile.ZipFile(io.BytesIO(r.data))
        self.assertIn(f'TERMO_DE_GARANTIA_OS_{ordem.id}.html',zf.namelist())

    @patch('app.routes.relatorios.upload_file_to_s3')
    def test_upload_relacao_pecas_anexa_sem_afetar_boleto_nf(self,mock_upload):
        ordem,item=self.criar('Finalizada')
        db.session.refresh(ordem.fechamento)
        ordem.fechamento.arquivo_boleto='boleto_existente.pdf'
        db.session.commit()

        pdf=(io.BytesIO(b'%PDF-1.4 fake'),'relacao.pdf')
        r=self.client.post(f'/relatorios/documentos/upload/{ordem.fechamento.id}/relacao_pecas',data={'arquivo':pdf},content_type='multipart/form-data')
        db.session.refresh(ordem.fechamento)

        self.assertTrue(mock_upload.called)
        self.assertIsNotNone(ordem.fechamento.arquivo_relacao_pecas)
        self.assertEqual(ordem.fechamento.arquivo_boleto,'boleto_existente.pdf')

    @patch('app.routes.relatorios.upload_file_to_s3')
    def test_upload_relacao_pecas_rejeita_extensao_invalida(self,mock_upload):
        ordem,item=self.criar('Finalizada')
        arquivo=(io.BytesIO(b'conteudo qualquer'),'relacao.txt')
        self.client.post(f'/relatorios/documentos/upload/{ordem.fechamento.id}/relacao_pecas',data={'arquivo':arquivo},content_type='multipart/form-data')
        db.session.refresh(ordem.fechamento)

        self.assertFalse(mock_upload.called)
        self.assertIsNone(ordem.fechamento.arquivo_relacao_pecas)

    @patch('app.routes.relatorios.delete_file_from_s3')
    def test_excluir_relacao_pecas(self,mock_delete):
        ordem,item=self.criar('Finalizada')
        db.session.refresh(ordem.fechamento)
        ordem.fechamento.arquivo_relacao_pecas='rp1.pdf|rp2.pdf'
        db.session.commit()

        self.client.post(f'/relatorios/documentos/excluir/{ordem.fechamento.id}/relacao_pecas?filename=rp1.pdf')
        db.session.refresh(ordem.fechamento)

        self.assertTrue(mock_delete.called)
        self.assertEqual(ordem.fechamento.arquivo_relacao_pecas,'rp2.pdf')

    @patch('app.routes.relatorios.download_file_bytes_from_s3',return_value=b'%PDF-1.4 conteudo')
    def test_zip_inclui_relacao_pecas_com_nome_padrao(self,mock_download):
        import zipfile
        ordem,item=self.criar('Finalizada')
        db.session.refresh(ordem.fechamento)
        ordem.fechamento.arquivo_relacao_pecas='rp1.pdf|rp2.pdf'
        db.session.commit()

        r=self.client.get(f'/relatorios/documentos/baixar-zip/{ordem.fechamento.id}')
        zf=zipfile.ZipFile(io.BytesIO(r.data))
        self.assertIn(f'RELACAO_PECAS_OS_{ordem.id}_1.pdf',zf.namelist())
        self.assertIn(f'RELACAO_PECAS_OS_{ordem.id}_2.pdf',zf.namelist())

    def test_total_geral_sem_registros(self):
        r=self.client.get('/relatorios/fechamento?mes=1&ano=1999&cliente=&os_id=')
        self.assertEqual(r.status_code,200)
        self.assertNotIn('Total Geral',r.text)

    def test_total_geral_um_registro(self):
        ordem,item=self.criar('Finalizada')
        f=ordem.fechamento
        f.valor_pecas_compradas=Decimal('50.00'); f.valor_pecas_estoque=Decimal('10.00')
        f.valor_gasto_servicos=Decimal('5.00'); f.comissao_mecanico=Decimal('20.00')
        f.comissao_vendedor=Decimal('15.00'); f.taxa_nota_fiscal=Decimal('2.00'); f.taxas_cartao=Decimal('3.00')
        db.session.commit()

        r=self.client.get('/relatorios/fechamento?mes=&ano=&cliente=&os_id=')
        self.assertIn('Total Geral',r.text)
        linha_total=r.text.split('Total Geral',1)[1].split('</tr>')[0]
        self.assertIn('R$ 50,00',linha_total)
        self.assertIn('R$ 10,00',linha_total)
        self.assertIn('R$ 5,00',linha_total)
        self.assertIn('R$ 20,00',linha_total)
        self.assertIn('R$ 15,00',linha_total)
        self.assertIn('R$ 2,00',linha_total)
        self.assertIn('R$ 3,00',linha_total)
        self.assertEqual(f.lucro_estimado,Decimal('95.00'))
        self.assertIn('R$ 95,00',linha_total)

    def test_total_geral_multiplos_registros_soma_apenas_colunas_pedidas(self):
        ordem1,item1=self.criar('Finalizada')
        ordem2,item2=self.criar('Finalizada')
        ordem1.fechamento.valor_pecas_compradas=Decimal('50.00')
        ordem2.fechamento.valor_pecas_compradas=Decimal('30.00')
        ordem1.fechamento.comissao_mecanico=Decimal('10.00')
        ordem2.fechamento.comissao_mecanico=Decimal('20.00')
        db.session.commit()

        r=self.client.get('/relatorios/fechamento?mes=&ano=&cliente=&os_id=')
        self.assertIn('R$ 80,00',r.text)
        self.assertIn('R$ 30,00',r.text)

    def test_total_geral_trata_nulos_como_zero(self):
        ordem,item=self.criar('Finalizada')
        f=ordem.fechamento
        f.valor_pecas_compradas=None; f.comissao_mecanico=None
        db.session.commit()

        r=self.client.get('/relatorios/fechamento?mes=&ano=&cliente=&os_id=')
        self.assertEqual(r.status_code,200)
        self.assertIn('Total Geral',r.text)

    def test_total_geral_respeita_filtro_por_os(self):
        ordem1,item1=self.criar('Finalizada')
        ordem2,item2=self.criar('Finalizada')
        ordem1.fechamento.valor_pecas_compradas=Decimal('100.00')
        ordem2.fechamento.valor_pecas_compradas=Decimal('999.00')
        db.session.commit()

        r=self.client.get(f'/relatorios/fechamento?mes=&ano=&cliente=&os_id={ordem1.id}')
        self.assertIn('R$ 100,00',r.text)
        self.assertNotIn('R$ 999,00',r.text)
