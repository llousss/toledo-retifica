"""Regressão do ciclo completo em SQLite isolado; não acessa banco configurado."""
import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import patch
from sqlalchemy import text, inspect
from sqlalchemy.exc import IntegrityError
from werkzeug.datastructures import MultiDict
import test_duplicidade
import test_relatorios
from test_relatorios import Forms
from app import db
from app.models import (OrdensServico, OSItem, FechamentoOS, ProdutoServico,
                        MovimentacaoEstoque, LogSistema, Usuario, Role, Modulo,
                        Veiculo, Recebiveis, ContasPagar, Funcionario,
                        FolhaPagamento, ComissaoFolha)
from os_reabertura_migration import run_migration


class ReaberturaTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown
    criar = test_relatorios.RelatoriosTest.criar

    def preparar(self):
        ordem, item = self.criar()
        veiculo = Veiculo(cliente_id=self.cliente.id, placa='ABC1234', modelo='MOTOR')
        db.session.add(veiculo); db.session.flush()
        ordem.veiculo_id = veiculo.id
        ordem.veiculo_motor = 'MOTOR'
        ordem.fechamento.valor_gasto_servicos = 12
        ordem.fechamento.arquivo_nf = 'nf-preservada.pdf'
        db.session.commit()
        self.client.post(f'/os/finalizar/{ordem.id}', data={'data_referencia': '2026-09-15'})
        db.session.expire_all()
        return ordem, item

    def reabrir(self, ordem, **kwargs):
        return self.client.post(f'/os/reabrir/{ordem.id}',
                                data={'motivo_reabertura': 'Corrigir peças'}, **kwargs)

    def dados_edicao(self, ordem, itens):
        dados = MultiDict(dict(cliente_id=str(self.cliente.id), veiculo_motor='MOTOR',
                          placa='ABC1234', km='123', data_entrega='2026-09-15',
                          data_saida='2026-09-16', forma_pagamento='pix'))
        for item_id, descricao, qtd, tipo in itens:
            for chave, valor in [('item_id[]', str(item_id) if item_id else ''),
                                 ('item_descricao[]', descricao), ('item_quantidade[]', str(qtd)),
                                 ('item_valor[]', '100,00'), ('item_tipo[]', tipo)]:
                dados.add(chave, valor)
        return dados

    def saldo(self):
        db.session.expire_all()
        return ProdutoServico.query.filter_by(descricao='PECA TESTE').one().quantidade_atual

    def test_ciclo_preserva_itens_fechamento_e_data_anterior(self):
        ordem, item = self.preparar()
        fid, iid = ordem.fechamento.id, item.id
        item.cancelado = True; db.session.commit()
        resposta = self.reabrir(ordem, follow_redirects=True)
        self.assertEqual(resposta.status_code, 200)
        self.assertIn('15/09/2026', resposta.text)
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(ordem.data_finalizacao_anterior, date(2026, 9, 15))
        self.assertIsNotNone(ordem.reaberta_em)
        self.client.post(f'/os/editar/{ordem.id}', data=self.dados_edicao(ordem, [(iid, 'PECA TESTE', 3, 'peca')]))
        db.session.expire_all()
        self.assertEqual(item.id, iid); self.assertTrue(item.cancelado)
        self.assertEqual(item.quantidade, 3)
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.assertEqual(self.saldo(), 7)  # exclusão no relatório não interfere no estoque
        self.assertEqual(ordem.fechamento.id, fid)
        self.assertEqual(ordem.fechamento.data_referencia, date(2026, 9, 15))
        self.assertEqual(ordem.fechamento.valor_gasto_servicos, 12)
        self.assertEqual(ordem.fechamento.arquivo_nf, 'nf-preservada.pdf')
        self.assertEqual(ordem.valor_geral, 300)
        self.assertEqual(OSItem.query.filter_by(os_id=ordem.id).count(), 1)
        log = LogSistema.query.filter_by(acao='REABERTURA').one()
        self.assertEqual(log.usuario_id, 1)
        self.assertIn('Corrigir peças', log.descricao)
        self.assertIn('15/09/2026', log.descricao)

    def test_repeticoes_e_multiplos_ciclos_nao_duplicam_estoque(self):
        ordem, item = self.preparar()
        for nova_data in ['2026-09-16', '2026-09-17']:
            anterior = ordem.fechamento.data_referencia
            self.reabrir(ordem); self.reabrir(ordem)
            self.assertEqual(self.saldo(), 10)
            self.assertEqual(ordem.data_finalizacao_anterior, anterior)
            self.client.post(f'/os/finalizar/{ordem.id}', data={'data_referencia': nova_data})
            self.client.post(f'/os/finalizar/{ordem.id}')
            self.assertEqual(self.saldo(), 8)
            self.assertEqual(ordem.fechamento.data_referencia.isoformat(), nova_data)
        self.assertEqual(MovimentacaoEstoque.query.filter_by(tipo='ENTRADA').count(), 2)
        self.assertEqual(LogSistema.query.filter_by(acao='REABERTURA').count(), 2)

    def test_remover_e_adicionar_pecas_na_refinalizacao(self):
        ordem, item = self.preparar(); iid = item.id
        self.reabrir(ordem)
        produto = ProdutoServico(descricao='NOVA PECA', tipo='peca', quantidade_atual=20)
        db.session.add(produto); db.session.commit()
        self.client.post(f'/os/editar/{ordem.id}', data=self.dados_edicao(ordem, [(None, 'NOVA PECA', 4, 'peca')]))
        db.session.expire_all()
        self.assertIsNone(db.session.get(OSItem, iid))
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(produto.quantidade_atual, 16)

    def test_pecas_repetidas_sao_somadas_antes_da_baixa(self):
        ordem, item = self.criar()
        item.quantidade = 6
        db.session.add(OSItem(os_id=ordem.id, descricao=item.descricao, tipo='peca', quantidade=6))
        db.session.commit()
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(MovimentacaoEstoque.query.count(), 0)

    def test_falha_na_auditoria_reverte_estorno_status_e_data(self):
        ordem, item = self.preparar()
        with patch('app.routes.os.log_os', side_effect=RuntimeError('falha simulada')):
            self.reabrir(ordem)
        self.assertEqual(self.saldo(), 8)
        self.assertEqual(ordem.status, 'Finalizada')
        self.assertIsNone(ordem.reaberta_em)
        self.assertIsNone(ordem.data_finalizacao_anterior)
        self.assertEqual(MovimentacaoEstoque.query.count(), 1)

    def test_falha_no_commit_reverte_tudo(self):
        ordem, item = self.preparar()
        with patch.object(db.session, 'commit', side_effect=RuntimeError('falha simulada')):
            self.reabrir(ordem)
        self.assertEqual(self.saldo(), 8)
        self.assertEqual(ordem.status, 'Finalizada')
        self.assertEqual(LogSistema.query.filter_by(acao='REABERTURA').count(), 0)

    def test_motivo_obrigatorio_e_status_invalidos(self):
        ordem, item = self.preparar()
        for motivo in ['', '   ', 'x' * 1001]:
            self.client.post(f'/os/reabrir/{ordem.id}', data={'motivo_reabertura': motivo})
            self.assertEqual(self.saldo(), 8)
            self.assertEqual(ordem.status, 'Finalizada')
        self.reabrir(ordem)
        self.client.post(f'/os/cancelar/{ordem.id}', data={'motivo_cancelamento': 'Cancelamento'})
        self.reabrir(ordem)
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Cancelada')

    def test_usuario_com_permissao_os_nao_pode_reabrir(self):
        ordem, item = self.preparar()
        usuario = db.session.get(Usuario, 1)
        role = Role(id=3, nome='Operador')
        modulo = Modulo(nome='OS', chave='os')
        db.session.add_all([role, modulo]); db.session.flush()
        usuario.role_id = 3
        usuario.modulos_diretos.append(modulo)
        db.session.commit()
        self.assertEqual(self.reabrir(ordem).status_code, 403)
        self.assertEqual(self.saldo(), 8)
        pagina = self.client.get('/os/')
        self.assertNotIn('title="Reabrir OS"', pagina.text)

    def test_sem_csrf_e_get_nao_reabrem(self):
        ordem, item = self.preparar()
        self.assertEqual(self.client.get(f'/os/reabrir/{ordem.id}').status_code, 405)
        self.app.config['WTF_CSRF_ENABLED'] = True
        self.assertEqual(self.reabrir(ordem).status_code, 400)
        self.assertEqual(self.saldo(), 8)

    def test_legacy_estorna_pelo_produto_original_renomeado(self):
        ordem, item = self.preparar()
        movimento = MovimentacaoEstoque.query.one()
        movimento.os_id = None
        ordem.estoque_controlado = False
        produto = ProdutoServico.query.one()
        produto.descricao = 'NOME ALTERADO'
        db.session.commit()
        self.reabrir(ordem)
        db.session.expire_all()
        self.assertEqual(ordem.status, 'Aberta')
        self.assertEqual(produto.quantidade_atual, 10)
        self.assertEqual(movimento.os_id, ordem.id)
        self.assertEqual(MovimentacaoEstoque.query.filter_by(tipo='ENTRADA').one().estorno_de_id, movimento.id)

    def test_legacy_sem_historico_ou_com_finalizacao_duplicada_bloqueia(self):
        ordem, item = self.criar('Finalizada')
        resposta = self.reabrir(ordem, follow_redirects=True)
        self.assertIn('histórico de estoque suficiente', resposta.text)
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Finalizada')
        for _ in range(2):
            db.session.add(LogSistema(tabela_afetada='ordens_servico', registro_id=ordem.id,
                                      acao='STATUS', descricao=f'OS #{ordem.id} FINALIZADA'))
        db.session.commit()
        self.reabrir(ordem)
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Finalizada')

    def test_sem_produto_catalogado_pode_reabrir_novo_fluxo(self):
        ordem, item = self.criar()
        item.descricao = 'PECA FORA DO CATALOGO'
        db.session.commit()
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.reabrir(ordem)
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(ordem.status, 'Aberta')

    def test_financeiro_folha_e_relatorio_preservados(self):
        ordem, item = self.preparar()
        funcionario = Funcionario(nome='MECANICO')
        db.session.add(funcionario); db.session.flush()
        folha = FolhaPagamento(funcionario_id=funcionario.id, comissao=20, status='Pago')
        db.session.add(folha); db.session.flush()
        comissao = ComissaoFolha(folha_id=folha.id, os_id=ordem.id, valor_base=200, valor_comissao=20)
        recebivel = Recebiveis(cliente_id=self.cliente.id, os_id=ordem.id, valor=200, status='Recebido')
        despesa = ContasPagar(os_id=ordem.id, cedente='FORNECEDOR', valor=10, data_vencimento=date.today(), status='Pago')
        db.session.add_all([comissao, recebivel, despesa]); db.session.commit()
        resposta = self.reabrir(ordem, follow_redirects=True)
        self.assertIn('comissões em folha', resposta.text)
        self.client.post(f'/os/editar/{ordem.id}', data=self.dados_edicao(ordem, [(item.id, item.descricao, 3, 'peca')]))
        db.session.expire_all()
        self.assertEqual(recebivel.valor, 200); self.assertEqual(recebivel.status, 'Recebido')
        self.assertEqual(despesa.valor, 10); self.assertEqual(despesa.status, 'Pago')
        self.assertEqual(comissao.valor_comissao, 20); self.assertEqual(folha.status, 'Pago')
        self.assertNotIn('PECA TESTE', self.client.get('/relatorios/fechamento?mes=&ano=').text)
        self.client.post(f'/os/finalizar/{ordem.id}')
        self.assertIn('PECA TESTE', self.client.get('/relatorios/fechamento?mes=&ano=').text)

    def test_item_de_outra_os_e_formulario_antigo_rejeitados(self):
        ordem, item = self.preparar(); self.reabrir(ordem)
        outra, estrangeiro = self.criar()
        for ids in [(estrangeiro.id, item.id), (item.id, item.id)]:
            dados = self.dados_edicao(ordem, [(i, 'PECA TESTE', 5, 'peca') for i in ids])
            self.client.post(f'/os/editar/{ordem.id}', data=dados)
            db.session.expire_all()
            self.assertEqual(item.quantidade, 2)
        dados = self.dados_edicao(ordem, [(item.id, 'PECA TESTE', 5, 'peca')])
        del dados['item_id[]']
        self.client.post(f'/os/editar/{ordem.id}', data=dados)
        db.session.expire_all()
        self.assertEqual(item.quantidade, 2)

    def test_finalizada_nao_edita_e_reaberta_nao_exclui_historico(self):
        ordem, item = self.preparar()
        self.client.post(f'/os/editar/{ordem.id}', data=self.dados_edicao(ordem, [(item.id, 'PECA TESTE', 5, 'peca')]))
        self.assertEqual(self.saldo(), 8)
        self.assertEqual(item.quantidade, 2)
        self.reabrir(ordem)
        self.client.post(f'/os/excluir/{ordem.id}')
        db.session.expire_all()
        self.assertIsNotNone(db.session.get(OrdensServico, ordem.id))
        self.assertEqual(MovimentacaoEstoque.query.count(), 2)

    def test_formularios_sem_aninhamento_e_data_no_modal(self):
        ordem, item = self.preparar(); self.reabrir(ordem)
        pagina = self.client.get('/os/')
        self.assertEqual(pagina.status_code, 200)
        self.assertIn("'2026-09-15'", pagina.text)
        parser = Forms(); parser.feed(pagina.text)
        self.assertFalse(parser.nested); self.assertEqual(parser.depth, 0)

    def test_unicidade_estorno_no_banco(self):
        ordem, item = self.preparar(); self.reabrir(ordem)
        estorno = MovimentacaoEstoque.query.filter_by(tipo='ENTRADA').one()
        db.session.add(MovimentacaoEstoque(os_id=ordem.id, produto_id=estorno.produto_id,
            usuario_id=1, tipo='ENTRADA', quantidade=2, estorno_de_id=estorno.estorno_de_id))
        with self.assertRaises(IntegrityError):
            db.session.commit()
        db.session.rollback()

    def test_produto_com_baixas_nao_pode_perder_historico(self):
        ordem, item = self.preparar()
        produto = ProdutoServico.query.one(); pid = produto.id
        self.client.post(f'/produtos/excluir/{pid}')
        db.session.expire_all()
        self.assertIsNotNone(db.session.get(ProdutoServico, pid))
        self.assertEqual(MovimentacaoEstoque.query.count(), 1)
        self.reabrir(ordem)
        self.client.post(f'/produtos/excluir/{pid}')
        self.assertEqual(self.saldo(), 10)
        self.assertEqual(MovimentacaoEstoque.query.count(), 2)

    def test_movimentacao_manual_e_reabertura_somam_saldos(self):
        ordem, item = self.preparar()
        pid = ProdutoServico.query.one().id
        self.client.post(f'/produtos/estoque/movimentar/{pid}', data={
            'tipo_movimento': 'ENTRADA', 'quantidade': '5', 'motivo': 'COMPRA'})
        self.reabrir(ordem)
        self.assertEqual(self.saldo(), 15)
        self.client.post(f'/produtos/estoque/movimentar/{pid}', data={
            'tipo_movimento': 'SAIDA', 'quantidade': '16', 'motivo': 'TESTE'})
        self.assertEqual(self.saldo(), 15)
        self.assertEqual(MovimentacaoEstoque.query.count(), 3)

    def test_migracao_repetivel_em_schema_antigo_preserva_dados(self):
        db.session.remove(); db.drop_all()
        db.session.execute(text('CREATE TABLE ordens_servico (id INTEGER PRIMARY KEY, status VARCHAR(20))'))
        db.session.execute(text('CREATE TABLE movimentacoes_estoque (id INTEGER PRIMARY KEY, quantidade NUMERIC(10,2), motivo VARCHAR(255))'))
        db.session.execute(text("INSERT INTO ordens_servico VALUES (1, 'Finalizada')"))
        db.session.execute(text("INSERT INTO movimentacoes_estoque VALUES (1, 2, 'VENDA AUTOMÁTICA NA OS #1')"))
        db.session.commit()
        run_migration(); run_migration()
        row = db.session.execute(text('SELECT status, estoque_controlado, data_finalizacao_anterior FROM ordens_servico')).one()
        self.assertEqual(tuple(row), ('Finalizada', 0, None))
        self.assertEqual(db.session.execute(text('SELECT quantidade, os_id, estorno_de_id FROM movimentacoes_estoque')).one(), (2, None, None))
        self.assertEqual(len(inspect(db.engine).get_foreign_keys('movimentacoes_estoque')), 2)


if __name__ == '__main__':
    unittest.main()
