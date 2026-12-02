"""Paridade entre o card "Folha Mensal" do Dashboard e a Folha de Pagamento.

O card deve mostrar a soma dos "Subtotais do Funcionário" da Folha de Pagamento (ambas
as quinzenas, mesma competência) de todos os funcionários — inclusive inativos que
tiveram lançamento no mês. A competência segue a quinzena de referência: uma 2ª quinzena
paga até o dia 15 pertence ao mês anterior.
"""
import re
import unittest
from datetime import date
from decimal import Decimal
from urllib.parse import quote

from werkzeug.datastructures import MultiDict

import test_duplicidade
from app import db
from app.models import Emprestimo, FolhaPagamento, Funcionario, OrdensServico
from app.utils.folha_mensal import competencia, resumo_folha_mes, total_folha_mes

ANO = 2026
MES = 9
Q1 = '1ª Quinzena'
Q2 = '2ª Quinzena'


def valor_apos(html, marcador):
    """Primeiro valor monetário (R$) que aparece depois do marcador, como ``Decimal``."""
    trecho = html.split(marcador, 1)[1]
    texto = re.search(r'R\$ (-?[\d.]+,\d{2})', trecho).group(1)
    return Decimal(texto.replace('.', '').replace(',', '.'))


def mes_anterior(ano, mes):
    return (ano - 1, 12) if mes == 1 else (ano, mes - 1)


def mes_seguinte(ano, mes):
    return (ano + 1, 1) if mes == 12 else (ano, mes + 1)


class FolhaMensalTest(unittest.TestCase):
    setUp = test_duplicidade.DuplicidadeTest.setUp
    tearDown = test_duplicidade.DuplicidadeTest.tearDown

    def criar_funcionario(self, nome):
        funcionario = Funcionario(nome=nome, ativo=True)
        db.session.add(funcionario)
        db.session.commit()
        return funcionario

    def lancar(self, funcionario, data, tipo, salario, comissao=None, extra='0,00',
               vale='0,00', falta='0,00', emprestimo=None, filtro=(MES, ANO)):
        """Lança pela rota real da Folha de Pagamento, que calcula o ``valor_total``."""
        dados = MultiDict({
            'funcionario_id': str(funcionario.id), 'data': data.isoformat(), 'tipo': tipo,
            'salario_quinzena': salario, 'extra': extra, 'vale': vale, 'falta': falta,
            'filtro_mes': str(filtro[0]), 'filtro_ano': str(filtro[1]),
        })
        if comissao:
            ordem = OrdensServico(cliente_id=self.cliente.id, data_entrega_prevista=data,
                                  valor_geral=Decimal(comissao) * 10)
            db.session.add(ordem)
            db.session.commit()
            dados.setlist('os_ids[]', [str(ordem.id)])
            dados.setlist('porcentagens[]', ['10'])
            dados.setlist('valores_base[]', [str(Decimal(comissao) * 10)])
            dados.setlist('valores_calculados[]', [comissao])
            dados['comissao_obs'] = 'COMISSAO OS'
        if emprestimo:
            dados.setlist('emprestimos_selecionados[]', [str(emprestimo.id)])
        resposta = self.client.post('/financeiro/folha-pagamento/novo', data=dados)
        self.assertEqual(resposta.status_code, 302)
        lancamento = FolhaPagamento.query.order_by(FolhaPagamento.id.desc()).first()
        self.assertEqual(lancamento.data_pagamento, data)
        return lancamento

    def cenario(self, ano=ANO, mes=MES):
        """Três funcionários na competência ``ano``/``mes``, com lançamentos nos meses vizinhos.

        Competência (ambas as quinzenas):
          ANA    1.650,50 (1ª: comissão 250,50 e falta 100) + 1.320,00 (2ª paga no dia 5 do
                 mês seguinte: extra 120 e parcela de empréstimo 300) = 2.970,50
          BRUNO  1.280,25 (1ª: extra 80,25) + 1.050,00 (2ª paga no dia 28: vale 150) = 2.330,25
          CARLOS 900,00 (1ª) — desligado depois de receber
          Total  6.200,75
        """
        ano_ant, mes_ant = mes_anterior(ano, mes)
        ano_seg, mes_seg = mes_seguinte(ano, mes)
        ana = self.criar_funcionario('ANA SOUZA')
        bruno = self.criar_funcionario('BRUNO LIMA')
        carlos = self.criar_funcionario('CARLOS DIAS')
        emprestimo = Emprestimo(funcionario_id=ana.id, valor_total=Decimal('900.00'), parcelas=3,
                                valor_parcela=Decimal('300.00'), descricao='EMPRESTIMO', status='Ativo')
        db.session.add(emprestimo)
        db.session.commit()

        # mês anterior: a 2ª quinzena dele é paga no dia 5 da competência
        self.lancar(ana, date(ano_ant, mes_ant, 20), Q1, '1.500,00')
        self.lancar(ana, date(ano, mes, 5), Q2, '1.500,00', vale='200,00')
        # competência
        self.lancar(ana, date(ano, mes, 20), Q1, '1.500,00', comissao='250.50', falta='100,00')
        self.lancar(ana, date(ano_seg, mes_seg, 5), Q2, '1.500,00', extra='120,00', emprestimo=emprestimo)
        self.lancar(bruno, date(ano, mes, 20), Q1, '1.200,00', extra='80,25')
        self.lancar(bruno, date(ano, mes, 28), Q2, '1.200,00', vale='150,00')
        self.lancar(carlos, date(ano, mes, 18), Q1, '900,00')
        # mês seguinte
        self.lancar(bruno, date(ano_seg, mes_seg, 20), Q1, '1.200,00')

        carlos.ativo = False
        db.session.commit()
        return ana, bruno, carlos

    def abas_da_folha(self, ano, mes):
        html = self.client.get(f'/financeiro/folha-pagamento?mes={mes}&ano={ano}&quinzena=0').text
        return [int(i) for i in re.findall(r'funcionario_id=(\d+)[^"]*">\s*<i class="bi bi-person"></i>', html)]

    def subtotais_da_folha(self, ano, mes):
        """{funcionario_id: "Subtotal do Funcionário"} percorrendo todas as abas da Folha."""
        subtotais = {}
        for funcionario_id in self.abas_da_folha(ano, mes):
            html = self.client.get(f'/financeiro/folha-pagamento?funcionario_id={funcionario_id}'
                                   f'&mes={mes}&ano={ano}&quinzena=0').text
            subtotais[funcionario_id] = valor_apos(html, 'Subtotal do Funcionário:')
        return subtotais

    # --- REGRA DE COMPETÊNCIA ---

    def test_competencia_pela_quinzena_de_referencia(self):
        self.assertEqual(competencia(date(2026, 10, 5), Q2), (2026, 9))
        self.assertEqual(competencia(date(2026, 10, 15), Q2), (2026, 9))
        self.assertEqual(competencia(date(2026, 10, 16), Q2), (2026, 10))
        self.assertEqual(competencia(date(2026, 9, 30), Q2), (2026, 9))
        self.assertEqual(competencia(date(2027, 1, 10), Q2), (2026, 12))
        # 1ª quinzena e lançamentos sem tipo ficam sempre no mês do pagamento
        self.assertEqual(competencia(date(2026, 9, 5), Q1), (2026, 9))
        self.assertEqual(competencia(date(2026, 9, 25), Q1), (2026, 9))
        self.assertEqual(competencia(date(2026, 10, 5), None), (2026, 10))
        self.assertIsNone(competencia(None, Q2))

    # --- PARIDADE DASHBOARD x FOLHA DE PAGAMENTO ---

    def test_total_do_mes_e_a_soma_dos_subtotais_da_folha(self):
        ana, bruno, carlos = self.cenario()

        subtotais = self.subtotais_da_folha(ANO, MES)

        self.assertEqual(subtotais, {
            ana.id: Decimal('2970.50'),
            bruno.id: Decimal('2330.25'),
            carlos.id: Decimal('900.00'),
        })
        self.assertEqual(total_folha_mes(ANO, MES), Decimal('6200.75'))
        self.assertEqual(total_folha_mes(ANO, MES), sum(subtotais.values()))
        self.assertEqual(resumo_folha_mes(ANO, MES)['por_funcionario'], subtotais)

    def test_dashboard_mostra_a_soma_dos_subtotais_do_mes_corrente(self):
        hoje = date.today()
        self.cenario(hoje.year, hoje.month)

        html = self.client.get('/admin/dashboard').text
        valor_card = valor_apos(html, '<h4 class="fw-bold mb-0 text-warning">')

        self.assertEqual(valor_card, Decimal('6200.75'))
        self.assertEqual(valor_card, sum(self.subtotais_da_folha(hoje.year, hoje.month).values()))
        self.assertEqual(valor_apos(html, '1ª quinzena:'), Decimal('3830.75'))
        self.assertEqual(valor_apos(html, '2ª quinzena:'), Decimal('2370.00'))
        self.assertIn(f'/financeiro/folha-pagamento?mes={hoje.month}&amp;ano={hoje.year}&amp;quinzena=0', html)

    def test_descontos_comissoes_e_extras_entram_pelo_valor_total(self):
        ana, bruno, _ = self.cenario()
        lancamentos = {(p.funcionario_id, p.data_pagamento): p for p in FolhaPagamento.query.all()}

        primeira_ana = lancamentos[(ana.id, date(ANO, MES, 20))]
        self.assertEqual(primeira_ana.comissao, Decimal('250.50'))
        self.assertEqual(primeira_ana.falta, Decimal('100.00'))
        self.assertEqual(primeira_ana.valor_total, Decimal('1650.50'))

        segunda_ana = lancamentos[(ana.id, date(ANO, MES + 1, 5))]
        self.assertEqual(segunda_ana.extra, Decimal('120.00'))
        self.assertEqual(segunda_ana.emprestimo_desconto, Decimal('300.00'))
        self.assertEqual(segunda_ana.valor_total, Decimal('1320.00'))

        self.assertEqual(lancamentos[(bruno.id, date(ANO, MES, 20))].valor_total, Decimal('1280.25'))
        self.assertEqual(lancamentos[(bruno.id, date(ANO, MES, 28))].vale, Decimal('150.00'))
        self.assertEqual(lancamentos[(bruno.id, date(ANO, MES, 28))].valor_total, Decimal('1050.00'))

    def test_detalhe_por_quinzena_fecha_com_o_total(self):
        self.cenario()

        resumo = resumo_folha_mes(ANO, MES)

        self.assertEqual(resumo['por_quinzena'], {Q1: Decimal('3830.75'), Q2: Decimal('2370.00')})
        self.assertEqual(sum(resumo['por_quinzena'].values()), resumo['total'])

        html = self.client.get(f'/financeiro/folha-pagamento?mes={MES}&ano={ANO}&quinzena={quote(Q2)}').text
        self.assertEqual(valor_apos(html, 'Subtotal do Funcionário:'), Decimal('1320.00'))  # aba da ANA

    # --- MESES DIFERENTES ---

    def test_segunda_quinzena_paga_no_mes_seguinte_fica_na_competencia(self):
        ana, bruno, carlos = self.cenario()

        # agosto: 1ª de 1.500 + 2ª de 1.300 paga em 05/09 (ativos sem lançamento têm aba zerada;
        # o CARLOS, inativo, não tem aba porque não recebeu em agosto)
        self.assertEqual(total_folha_mes(ANO, MES - 1), Decimal('2800.00'))
        self.assertEqual(self.subtotais_da_folha(ANO, MES - 1),
                         {ana.id: Decimal('2800.00'), bruno.id: Decimal('0.00')})
        # outubro: só a 1ª do BRUNO — a 2ª de setembro da ANA, paga em 05/10, não entra
        self.assertEqual(total_folha_mes(ANO, MES + 1), Decimal('1200.00'))
        self.assertEqual(self.subtotais_da_folha(ANO, MES + 1),
                         {ana.id: Decimal('0.00'), bruno.id: Decimal('1200.00')})
        # a Folha sinaliza a competência quando ela difere do mês do pagamento
        html = self.client.get(f'/financeiro/folha-pagamento?funcionario_id={ana.id}&mes={MES}&ano={ANO}&quinzena=0').text
        self.assertIn(f'Ref. {MES:02d}/{ANO}', html)

    def test_virada_de_ano(self):
        funcionario = self.criar_funcionario('DANI ROCHA')
        self.lancar(funcionario, date(2026, 12, 20), Q1, '1.000,00', filtro=(12, 2026))
        self.lancar(funcionario, date(2027, 1, 10), Q2, '1.000,00', filtro=(1, 2027))
        self.lancar(funcionario, date(2027, 1, 20), Q1, '1.100,00', filtro=(1, 2027))

        self.assertEqual(total_folha_mes(2026, 12), Decimal('2000.00'))
        self.assertEqual(total_folha_mes(2027, 1), Decimal('1100.00'))
        self.assertEqual(self.subtotais_da_folha(2026, 12), {funcionario.id: Decimal('2000.00')})
        # filtro só por ano (Todos os Meses) segue a mesma competência
        html = self.client.get(f'/financeiro/folha-pagamento?funcionario_id={funcionario.id}&mes=0&ano=2026&quinzena=0').text
        self.assertEqual(valor_apos(html, 'Subtotal do Funcionário:'), Decimal('2000.00'))

    def test_filtro_so_por_ano_inclui_segundas_quinzenas_atrasadas_do_ano(self):
        funcionario = self.criar_funcionario('HELENA LIMA')
        self.lancar(funcionario, date(2026, 1, 5), Q2, '100,00', filtro=(1, 2026))    # competência 12/2025
        self.lancar(funcionario, date(2026, 3, 5), Q2, '200,00', filtro=(3, 2026))    # competência 02/2026
        self.lancar(funcionario, date(2026, 3, 20), Q1, '400,00', filtro=(3, 2026))   # competência 03/2026
        self.lancar(funcionario, date(2027, 1, 10), Q2, '800,00', filtro=(1, 2027))   # competência 12/2026
        self.lancar(funcionario, date(2027, 2, 10), Q2, '1.600,00', filtro=(2, 2027))  # competência 01/2027

        html = self.client.get(f'/financeiro/folha-pagamento?funcionario_id={funcionario.id}&mes=0&ano=2026&quinzena=0').text
        self.assertEqual(valor_apos(html, 'Subtotal do Funcionário:'), Decimal('1400.00'))

    # --- FUNCIONÁRIOS INATIVOS E STATUS ---

    def test_inativo_so_ganha_aba_nos_meses_em_que_tem_lancamento(self):
        ana, bruno, carlos = self.cenario()
        self.assertFalse(carlos.ativo)
        sem_lancamento = self.criar_funcionario('EDUARDO REIS')
        sem_lancamento.ativo = False
        db.session.commit()

        self.assertCountEqual(self.abas_da_folha(ANO, MES), [ana.id, bruno.id, carlos.id])
        self.assertCountEqual(self.abas_da_folha(ANO, MES - 1), [ana.id, bruno.id])
        html = self.client.get(f'/financeiro/folha-pagamento?funcionario_id={carlos.id}&mes={MES}&ano={ANO}&quinzena=0').text
        self.assertIn('>inativo</span>', html)
        # novos lançamentos continuam restritos a funcionários ativos
        modal_novo = html.split('id="modalNovoPagamento"', 1)[1].split('</select>', 1)[0]
        self.assertNotIn('CARLOS DIAS', modal_novo)

    def test_pago_e_pendente_entram_no_total(self):
        _, bruno, _ = self.cenario()
        lancamento = FolhaPagamento.query.filter_by(funcionario_id=bruno.id, data_pagamento=date(ANO, MES, 20)).one()

        self.client.post(f'/financeiro/folha-pagamento/pagar/{lancamento.id}', data={'mes': MES, 'ano': ANO})

        self.assertEqual(db.session.get(FolhaPagamento, lancamento.id).status, 'Pago')
        self.assertEqual(FolhaPagamento.query.filter_by(status='Pendente').count(), 7)
        self.assertEqual(total_folha_mes(ANO, MES), Decimal('6200.75'))

    def test_lancamento_sem_tipo_conta_no_mes_do_pagamento(self):
        funcionario = self.criar_funcionario('FABIO NUNES')
        db.session.add(FolhaPagamento(funcionario_id=funcionario.id, data_pagamento=date(ANO, MES, 10),
                                      tipo=None, salario_quinzena=Decimal('500.00'), valor_total=Decimal('500.00')))
        db.session.commit()

        self.assertEqual(total_folha_mes(ANO, MES), Decimal('500.00'))
        self.assertEqual(resumo_folha_mes(ANO, MES)['por_quinzena']['Outros'], Decimal('500.00'))
        self.assertEqual(self.subtotais_da_folha(ANO, MES), {funcionario.id: Decimal('500.00')})

    # --- LANÇAMENTO PELA TELA ---

    def test_segunda_quinzena_atrasada_volta_para_a_competencia_apos_salvar(self):
        funcionario = self.criar_funcionario('GABI MOTA')
        dados = {'funcionario_id': str(funcionario.id), 'data': f'{ANO}-{MES + 1:02d}-05', 'tipo': Q2,
                 'salario_quinzena': '1.000,00', 'filtro_mes': str(MES + 1), 'filtro_ano': str(ANO)}

        resposta = self.client.post('/financeiro/folha-pagamento/novo', data=dados)

        self.assertIn(f'mes={MES}&ano={ANO}', resposta.headers['Location'])


if __name__ == '__main__':
    unittest.main()
