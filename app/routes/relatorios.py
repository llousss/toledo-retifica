import io
import zipfile
from flask import Blueprint, abort, render_template, request, flash, redirect, url_for, send_file
from app.models import FechamentoOS, OrdensServico, Cliente, GastoFixo, TermoGarantia, db
from flask_login import login_required
from app.utils.decorators import permission_required
from app.utils.helpers import limpar_moeda_segura, int_seguro, registrar_log
from app.utils.s3_helper import upload_file_to_s3, generate_presigned_url, delete_file_from_s3, download_file_bytes_from_s3
from app.utils.financeiro_consolidado import (
    MESES_PT,
    _dec,
    anos_disponiveis_financeiro,
    composicao_mes,
    contas_gasto_fixo,
    entradas_mes,
    gastos_fixos_manuais,
    lancamentos_insumo,
    query_fechamentos_finalizados,
    saidas_mes,
    somar,
)
from sqlalchemy import func, extract
from sqlalchemy.orm import joinedload
from datetime import datetime
from decimal import Decimal
import uuid
from werkzeug.utils import secure_filename

relatorios_bp = Blueprint('relatorios', __name__)



ALLOWED_EXTENSIONS = {'pdf'}

CAMPO_ANEXO_POR_TIPO = {
    'boleto': 'arquivo_boleto',
    'nf': 'arquivo_nf',
    'relacao_pecas': 'arquivo_relacao_pecas',
}

def allowed_file(filename):
    return '.' in filename and filename.rsplit('.', 1)[1].lower() in ALLOWED_EXTENSIONS


@relatorios_bp.route('/')
@login_required
@permission_required('relatorios')
def index():
    return render_template('relatorios/index.html')

# --- MÓDULO: GASTOS FIXOS (GERENCIAMENTO) ---

@relatorios_bp.route('/gastos-fixos')
@login_required
@permission_required('relatorios')
def listar_gastos_fixos():
    """Lista os custos operacionais fixos: cadastros manuais + contas a pagar marcadas como gasto fixo"""
    hoje = datetime.now()
    filtro_mes = request.args.get('mes')
    filtro_ano = request.args.get('ano')

    if not any(chave in request.args for chave in ('mes', 'ano')):
        filtro_mes = str(hoje.month)
        filtro_ano = str(hoje.year)

    mes_int = int_seguro(filtro_mes)
    ano_int = int_seguro(filtro_ano)

    # As duas fontes vêm dos helpers compartilhados: é o mesmo cálculo consumido pela
    # planilha de Faturamento Líquido, para que as telas nunca divirjam.
    # 1) Gastos fixos cadastrados manualmente (valor mensal recorrente)
    gastos_manuais = gastos_fixos_manuais(ano_int, mes_int)

    # 2) Contas a pagar sinalizadas como gasto fixo, na competência do mês de referência
    #    (parcelas do mesmo grupo contam uma única vez)
    contas_fixas = contas_gasto_fixo(ano_int, mes_int)

    # Linhas unificadas para a tabela do relatório
    linhas = []
    for gasto in gastos_manuais:
        linhas.append({
            'origem': 'manual',
            'id': gasto.id,
            'descricao': gasto.descricao,
            'valor': gasto.valor or Decimal('0'),
            'vencimento': None,
            'status': None,
        })
    for conta in contas_fixas:
        linhas.append({
            'origem': 'conta',
            'id': conta.id,
            'descricao': conta.cedente,
            'valor': conta.valor or Decimal('0'),
            'vencimento': conta.data_vencimento,
            'status': conta.status,
        })

    total_manual = somar(g.valor for g in gastos_manuais)
    total_contas = somar(c.valor for c in contas_fixas)
    total = total_manual + total_contas

    anos_disponiveis = anos_disponiveis_financeiro(hoje.year)

    return render_template(
        'relatorios/gastos_fixos.html',
        linhas=linhas,
        gastos=gastos_manuais,
        total=total,
        total_manual=total_manual,
        total_contas=total_contas,
        qtd_contas=len(contas_fixas),
        anos_disponiveis=anos_disponiveis,
        mes_sel=filtro_mes,
        ano_sel=filtro_ano
    )

@relatorios_bp.route('/gastos-fixos/novo', methods=['POST'])
@login_required
@permission_required('relatorios')
def novo_gasto_fixo():
    """Cadastra um novo custo recorrente"""
    try:
        desc = request.form.get('descricao')
        valor = limpar_moeda_segura(request.form.get('valor'))
        
        db.session.add(GastoFixo(descricao=desc.upper().strip(), valor=valor))
        db.session.commit()
        registrar_log('gastos_fixos', None, 'INSERT', f"Cadastrou gasto fixo: {desc.upper().strip()}")
        flash("Gasto fixo registrado com sucesso!", "success")
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao salvar gasto fixo: {str(e)}")
        flash("Erro interno ao salvar. Contate o suporte.", "danger")
    return redirect(url_for('relatorios.listar_gastos_fixos', mes=request.form.get('mes'), ano=request.form.get('ano')))

@relatorios_bp.route('/gastos-fixos/excluir/<int:id>', methods=['POST'])
@login_required
@permission_required('relatorios')
def excluir_gasto_fixo(id):
    """Remove um gasto fixo cadastrado manualmente.

    Contas vindas do Contas a Pagar não passam por aqui: para retirá-las do
    Custo Operacional o usuário deve desmarcar a flag na própria conta.
    """
    gasto = GastoFixo.query.get_or_404(id)
    try:
        descricao = gasto.descricao
        db.session.delete(gasto)
        db.session.commit()
        registrar_log('gastos_fixos', id, 'DELETE', f"Excluiu gasto fixo: {descricao}")
        flash("Gasto removido.", "info")
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao excluir gasto fixo: {str(e)}")
        flash("Erro interno ao excluir. Contate o suporte.", "danger")
    return redirect(url_for('relatorios.listar_gastos_fixos', mes=request.form.get('mes'), ano=request.form.get('ano')))

# --- MÓDULO: COMPRAS DE INSUMOS ---

@relatorios_bp.route('/insumos')
@login_required
@permission_required('relatorios')
def listar_insumos():
    """Planilha de compras de insumos.

    Duas fontes: contas a pagar marcadas com ``is_insumo`` (no mês do vencimento) e
    parcelas de cartão de crédito marcadas com ``is_insumo`` (no mês da fatura).
    Diferente do Custo Operacional, aqui NÃO se deduplica por ``grupo_id`` —
    cada parcela de uma compra parcelada é um desembolso real e é somada no
    mês do seu próprio vencimento.
    """
    hoje = datetime.now()
    filtro_ano = request.args.get('ano')
    filtro_mes = request.args.get('mes')

    ano_int = int_seguro(filtro_ano) or hoje.year
    filtro_ano = str(ano_int)
    mes_int = int_seguro(filtro_mes)

    lancamentos_ano = lancamentos_insumo(ano_int)

    # Valor gasto por mês: os 12 meses sempre presentes, zerados quando não há compras
    totais_por_mes = {m: Decimal('0') for m in range(1, 13)}
    qtd_por_mes = {m: 0 for m in range(1, 13)}
    for lancamento in lancamentos_ano:
        totais_por_mes[lancamento['mes']] += lancamento['valor']
        qtd_por_mes[lancamento['mes']] += 1

    meses = [
        {
            'numero': m,
            'nome': MESES_PT[m - 1],
            'total': totais_por_mes[m],
            'quantidade': qtd_por_mes[m],
        }
        for m in range(1, 13)
    ]

    total_ano = somar(totais_por_mes.values())

    # Detalhamento: mês selecionado ou, sem filtro de mês, o ano inteiro
    if mes_int:
        detalhes = [l for l in lancamentos_ano if l['mes'] == mes_int]
    else:
        detalhes = list(lancamentos_ano)

    total_detalhe = somar(l['valor'] for l in detalhes)

    anos_disponiveis = anos_disponiveis_financeiro(hoje.year)
    if ano_int not in anos_disponiveis:
        anos_disponiveis = sorted(set(anos_disponiveis) | {ano_int}, reverse=True)

    return render_template(
        'relatorios/insumos.html',
        meses=meses,
        detalhes=detalhes,
        total_ano=total_ano,
        total_detalhe=total_detalhe,
        qtd_detalhe=len(detalhes),
        anos_disponiveis=anos_disponiveis,
        ano_sel=filtro_ano,
        mes_sel=str(mes_int) if mes_int else '',
        nome_mes_sel=MESES_PT[mes_int - 1] if mes_int else None
    )


# --- PLANILHA: FATURAMENTO LÍQUIDO (CONSOLIDADO) ---

# Tipos de recebível na ordem das colunas da planilha e dos blocos do detalhe.
TIPOS_ENTRADA = [('boleto', 'Boletos'), ('cheque', 'Cheques'), ('pix', 'Pix'), ('cartao', 'Cartão')]


def _outras_entradas(por_tipo):
    """Recebíveis com tipo fora dos quatro conhecidos (vazio ou legado)."""
    conhecidos = {chave for chave, _ in TIPOS_ENTRADA}
    return somar(v for k, v in por_tipo.items() if k not in conhecidos)


@relatorios_bp.route('/faturamento-liquido')
@login_required
@permission_required('relatorios')
def faturamento_liquido():
    """Planilha consolidada mês a mês: entradas − saídas.

    Entradas: recebíveis (boleto, pix, cheque e cartão) com status Recebido, pelo
    vencimento. Saídas: contas a pagar com status Pago, pelo vencimento (abertas em
    contas fixas, insumo e outras). Tela somente leitura: apenas agrega, pelos helpers de
    ``app/utils/financeiro_consolidado.py``. Cada mês abre o detalhe em
    ``faturamento_liquido_detalhe``.
    """
    hoje = datetime.now()
    ano_int = int_seguro(request.args.get('ano')) or hoje.year

    meses = []
    for numero in range(1, 13):
        entradas = entradas_mes(ano_int, numero)
        saidas = saidas_mes(ano_int, numero)
        meses.append({
            'numero': numero,
            'nome': MESES_PT[numero - 1],
            'entradas': entradas['total'],
            'entradas_por_tipo': entradas['por_tipo'],
            'entradas_outros': _outras_entradas(entradas['por_tipo']),
            'saidas': saidas['total'],
            'saidas_detalhe': saidas,
            'total': entradas['total'] - saidas['total'],
        })

    totais = {
        'entradas': somar(m['entradas'] for m in meses),
        'entradas_por_tipo': {
            chave: somar(m['entradas_por_tipo'].get(chave) for m in meses) for chave, _ in TIPOS_ENTRADA
        },
        'entradas_outros': somar(m['entradas_outros'] for m in meses),
        'contas_fixas': somar(m['saidas_detalhe']['contas_fixas'] for m in meses),
        'insumo': somar(m['saidas_detalhe']['insumo'] for m in meses),
        'outras': somar(m['saidas_detalhe']['outras'] for m in meses),
        'saidas': somar(m['saidas'] for m in meses),
        'total': somar(m['total'] for m in meses),
    }

    anos_disponiveis = anos_disponiveis_financeiro(hoje.year)
    if ano_int not in anos_disponiveis:
        anos_disponiveis = sorted(set(anos_disponiveis) | {ano_int}, reverse=True)

    return render_template(
        'relatorios/faturamento_liquido.html',
        meses=meses,
        totais=totais,
        tipos_entrada=TIPOS_ENTRADA,
        anos_disponiveis=anos_disponiveis,
        ano_sel=str(ano_int)
    )


@relatorios_bp.route('/faturamento-liquido/<int:ano>/<int:mes>')
@login_required
@permission_required('relatorios')
def faturamento_liquido_detalhe(ano, mes):
    """Composição de um mês da planilha: cada lançamento que entrou em Entradas e em
    Saídas, de onde veio e quanto puxou, mais o que ficou de fora e por qual regra."""
    if not 1 <= mes <= 12 or not 1900 <= ano <= 9999:
        abort(404)

    composicao = composicao_mes(ano, mes)
    entradas = composicao['entradas']

    grupos_entrada = []
    conhecidos = set()
    for chave, rotulo in TIPOS_ENTRADA:
        conhecidos.add(chave)
        itens = [r for r in entradas['itens'] if (r.tipo or '').lower() == chave]
        grupos_entrada.append({'chave': chave, 'rotulo': rotulo, 'itens': itens,
                               'total': entradas['por_tipo'].get(chave, Decimal('0'))})
    outros = [r for r in entradas['itens'] if (r.tipo or '').lower() not in conhecidos]
    if outros:
        grupos_entrada.append({'chave': 'outros', 'rotulo': 'Outros tipos', 'itens': outros,
                               'total': _outras_entradas(entradas['por_tipo'])})

    anterior = (ano - 1, 12) if mes == 1 else (ano, mes - 1)
    proximo = (ano + 1, 1) if mes == 12 else (ano, mes + 1)

    return render_template(
        'relatorios/faturamento_liquido_detalhe.html',
        c=composicao,
        grupos_entrada=grupos_entrada,
        ano=ano,
        mes=mes,
        nome_mes=MESES_PT[mes - 1],
        anterior={'ano': anterior[0], 'mes': anterior[1], 'nome': MESES_PT[anterior[1] - 1]},
        proximo={'ano': proximo[0], 'mes': proximo[1], 'nome': MESES_PT[proximo[1] - 1]},
    )


# --- RELATÓRIO: DOCUMENTAÇÃO (OS / BOLETO / NF) ---

@relatorios_bp.route('/documentos')
@login_required
@permission_required('relatorios')
def relatorio_documentos():
    hoje = datetime.now()
    filtro_mes = request.args.get('mes')
    filtro_ano = request.args.get('ano')
    filtro_cliente = request.args.get('cliente')
    filtro_os = request.args.get('os_id')

    if not any(chave in request.args for chave in ('mes', 'ano', 'cliente', 'os_id')):
        filtro_mes = str(hoje.month)
        filtro_ano = str(hoje.year)

    query = FechamentoOS.query.join(OrdensServico).join(Cliente).filter(OrdensServico.status == 'Finalizada')

    if filtro_os:
        query = query.filter(OrdensServico.id == filtro_os)
    if filtro_cliente:
        query = query.filter(Cliente.nome.ilike(f'%{filtro_cliente}%'))
    if filtro_mes and filtro_mes != "":
        query = query.filter(extract('month', FechamentoOS.data_referencia) == int_seguro(filtro_mes))
    if filtro_ano and filtro_ano != "":
        query = query.filter(extract('year', FechamentoOS.data_referencia) == int_seguro(filtro_ano))

    dados = query.order_by(FechamentoOS.data_referencia.desc(), OrdensServico.id.desc()).all()
    anos_disponiveis = [ano[0] for ano in db.session.query(extract('year', FechamentoOS.data_referencia)).distinct().order_by(extract('year', FechamentoOS.data_referencia).desc()).all()]
    if hoje.year not in anos_disponiveis: anos_disponiveis.insert(0, hoje.year)

    return render_template(
        'relatorios/documentos.html', 
        dados=dados,
        anos_disponiveis=anos_disponiveis,
        mes_sel=filtro_mes,
        ano_sel=filtro_ano,
        cliente_sel=filtro_cliente,
        os_id_sel=filtro_os
    )

@relatorios_bp.route('/documentos/upload/<int:fechamento_id>/<string:tipo>', methods=['POST'])
@login_required
@permission_required('relatorios')
def upload_documento(fechamento_id, tipo):
    fechamento = FechamentoOS.query.get_or_404(fechamento_id)
    if 'arquivo' not in request.files:
        flash("Nenhum arquivo enviado.", "danger")
        return redirect(url_for('relatorios.relatorio_documentos'))
    
    files = request.files.getlist('arquivo')
    if not files or all(f.filename == '' for f in files):
        flash("Arquivo não selecionado.", "danger")
        return redirect(url_for('relatorios.relatorio_documentos'))

    campo = CAMPO_ANEXO_POR_TIPO.get(tipo)
    if not campo:
        flash("Tipo de documento inválido.", "danger")
        return redirect(url_for('relatorios.relatorio_documentos'))

    uploaded_count = 0
    for file in files:
        if file and allowed_file(file.filename):
            ext = file.filename.rsplit('.', 1)[1].lower()
            filename = secure_filename(f"os_{fechamento.os_id}_{tipo}_{uuid.uuid4().hex[:8]}.{ext}")

            try:
                upload_file_to_s3(file, filename)

                valor_atual = getattr(fechamento, campo)
                setattr(fechamento, campo, f"{valor_atual}|{filename}" if valor_atual else filename)

                uploaded_count += 1
            except Exception as e:
                print(f"Erro S3 upload: {str(e)}")
                flash(f"Erro ao enviar o arquivo {file.filename} para a nuvem. Contate o suporte.", "danger")

    if uploaded_count > 0:
        db.session.commit()
        registrar_log('fechamento_os', fechamento_id, 'UPLOAD', f"Enviou {uploaded_count} documento(s) ({tipo.upper()})")
        flash(f"{uploaded_count} documento(s) ({tipo.upper()}) anexado(s) com sucesso!", "success")
    elif not any(flash_msg for cat, flash_msg in request.environ.get('flashes', [])):
        flash("Apenas arquivos PDF são permitidos.", "danger")

    return redirect(url_for('relatorios.relatorio_documentos'))

@relatorios_bp.route('/documentos/baixar/<string:filename>')
@login_required
@permission_required('relatorios')
def baixar_documento(filename):
    url = generate_presigned_url(filename)
    if url:
        return redirect(url)
    else:
        flash("Erro ao conectar com a nuvem para gerar o link.", "danger")
        return redirect(url_for('relatorios.relatorio_documentos'))

@relatorios_bp.route('/documentos/excluir/<int:id>/<string:tipo>', methods=['POST'])
@login_required
@permission_required('relatorios')
def excluir_documento(id, tipo):
    fechamento = FechamentoOS.query.get_or_404(id)
    filename = request.args.get('filename')
    
    campo = CAMPO_ANEXO_POR_TIPO.get(tipo)

    if filename and campo:
        delete_file_from_s3(filename)

        valor_atual = getattr(fechamento, campo)
        if valor_atual:
            arquivos = valor_atual.split('|')
            if filename in arquivos:
                arquivos.remove(filename)
                setattr(fechamento, campo, '|'.join(arquivos) if arquivos else None)

        db.session.commit()
        registrar_log('fechamento_os', id, 'DELETE', f"Excluiu documento anexo ({tipo.upper()})")
        flash(f"Documento removido.", "info")
        
    return redirect(url_for('relatorios.relatorio_documentos'))

def _parse_data(valor):
    if not valor:
        return None
    try:
        return datetime.strptime(valor, '%Y-%m-%d').date()
    except ValueError:
        return None

@relatorios_bp.route('/documentos/termo-garantia/<int:fechamento_id>', methods=['GET', 'POST'])
@login_required
@permission_required('relatorios')
def gerenciar_termo_garantia(fechamento_id):
    fechamento = FechamentoOS.query.get_or_404(fechamento_id)
    ordem = fechamento.ordem

    if ordem.status != 'Finalizada':
        flash("O Termo de Garantia só pode ser gerado para OS finalizadas.", "danger")
        return redirect(url_for('relatorios.relatorio_documentos'))

    termo = TermoGarantia.query.filter_by(os_id=ordem.id).first()

    if request.method == 'POST':
        descricao_cobertura = request.form.get('descricao_cobertura', '').strip() or None
        prazo_garantia = request.form.get('prazo_garantia', '').strip() or None
        data_inicio = _parse_data(request.form.get('data_inicio'))
        data_termino = _parse_data(request.form.get('data_termino'))
        emissor_nome = request.form.get('emissor_nome', '').strip() or None

        try:
            novo = termo is None
            if novo:
                termo = TermoGarantia(os_id=ordem.id)

            termo.cliente_nome = request.form.get('cliente_nome', '').strip() or (ordem.cliente.nome if ordem.cliente else None)
            termo.cliente_documento = request.form.get('cliente_documento', '').strip() or None
            termo.cliente_telefone = request.form.get('cliente_telefone', '').strip() or None
            termo.cliente_endereco = request.form.get('cliente_endereco', '').strip() or None
            termo.veiculo_motor = request.form.get('veiculo_motor', '').strip() or None
            termo.veiculo_placa = request.form.get('veiculo_placa', '').strip() or None
            termo.km_atual = int_seguro(request.form.get('km_atual'))
            termo.data_emissao = _parse_data(request.form.get('data_emissao'))
            termo.data_saida = _parse_data(request.form.get('data_saida'))
            termo.responsavel_nome = request.form.get('responsavel_nome', '').strip() or None

            termo.descricao_cobertura = descricao_cobertura
            termo.prazo_garantia = prazo_garantia
            termo.data_inicio = data_inicio
            termo.data_termino = data_termino
            termo.condicoes = request.form.get('condicoes', '').strip() or None
            termo.exclusoes = request.form.get('exclusoes', '').strip() or None
            termo.observacoes = request.form.get('observacoes', '').strip() or None
            termo.emissor_nome = emissor_nome
            termo.emissor_cargo = request.form.get('emissor_cargo', '').strip() or None

            if novo:
                db.session.add(termo)

            db.session.commit()
            registrar_log('termos_garantia', termo.id, 'UPSERT', f"Gerou/atualizou Termo de Garantia da OS #{ordem.id}")
            flash("Termo de Garantia salvo com sucesso!", "success")
            return redirect(url_for('relatorios.imprimir_termo_garantia', fechamento_id=fechamento.id))
        except Exception as e:
            db.session.rollback()
            print(f"Erro ao salvar Termo de Garantia: {str(e)}")
            flash("Erro interno ao salvar o Termo de Garantia.", "danger")

    return render_template('relatorios/termo_garantia_form.html', fechamento=fechamento, ordem=ordem, termo=termo, form_data=None)

@relatorios_bp.route('/documentos/termo-garantia/<int:fechamento_id>/imprimir')
@login_required
@permission_required('relatorios')
def imprimir_termo_garantia(fechamento_id):
    fechamento = FechamentoOS.query.get_or_404(fechamento_id)
    termo = TermoGarantia.query.filter_by(os_id=fechamento.os_id).first_or_404()
    return render_template('relatorios/termo_garantia_imprimir.html', fechamento=fechamento, ordem=fechamento.ordem, termo=termo)

@relatorios_bp.route('/documentos/baixar-zip/<int:id>')
@login_required
@permission_required('relatorios')
def baixar_zip_documentos(id):
    fechamento = FechamentoOS.query.get_or_404(id)
    os_id = fechamento.os_id

    memory_file = io.BytesIO()
    with zipfile.ZipFile(memory_file, 'w', zipfile.ZIP_DEFLATED) as zf:
        # Adicionar o Termo de Garantia da OS, se existir
        termo = TermoGarantia.query.filter_by(os_id=os_id).first()
        if termo:
            termo_html = render_template('relatorios/termo_garantia_imprimir.html', fechamento=fechamento, ordem=fechamento.ordem, termo=termo)
            zf.writestr(f'TERMO_DE_GARANTIA_OS_{os_id}.html', termo_html)

        # Adicionar os Boletos
        if fechamento.arquivo_boleto:
            for idx, boleto in enumerate(fechamento.arquivo_boleto.split('|'), start=1):
                boleto_bytes = download_file_bytes_from_s3(boleto)
                if boleto_bytes:
                    zf.writestr(f'BOLETO_OS_{os_id}_{idx}.pdf', boleto_bytes)
                
        # Adicionar as NFs
        if fechamento.arquivo_nf:
            for idx, nf in enumerate(fechamento.arquivo_nf.split('|'), start=1):
                nf_bytes = download_file_bytes_from_s3(nf)
                if nf_bytes:
                    zf.writestr(f'NF_OS_{os_id}_{idx}.pdf', nf_bytes)

        # Adicionar as Relações de Peças
        if fechamento.arquivo_relacao_pecas:
            for idx, rp in enumerate(fechamento.arquivo_relacao_pecas.split('|'), start=1):
                rp_bytes = download_file_bytes_from_s3(rp)
                if rp_bytes:
                    zf.writestr(f'RELACAO_PECAS_OS_{os_id}_{idx}.pdf', rp_bytes)

    memory_file.seek(0)
    return send_file(
        memory_file,
        mimetype='application/zip',
        as_attachment=True,
        download_name=f'Documentacao_OS_{os_id}.zip'
    )

# --- FECHAMENTO FINANCEIRO ---

@relatorios_bp.route('/fechamento')
@login_required
@permission_required('relatorios')
def fechamento_financeiro():
    hoje = datetime.now()
    filtro_mes = request.args.get('mes')
    filtro_ano = request.args.get('ano')
    filtro_cliente = request.args.get('cliente')
    filtro_os = request.args.get('os_id')

    if not any(chave in request.args for chave in ('mes', 'ano', 'cliente', 'os_id')):
        filtro_mes = str(hoje.month)
        filtro_ano = str(hoje.year)

    # Mesma base usada pelos helpers consolidados (OS finalizadas + competência)
    query = query_fechamentos_finalizados(int_seguro(filtro_ano), int_seguro(filtro_mes)).join(Cliente)

    if filtro_os: query = query.filter(OrdensServico.id == filtro_os)
    if filtro_cliente: query = query.filter(Cliente.nome.ilike(f'%{filtro_cliente}%'))

    dados = query.options(joinedload(FechamentoOS.ordem).joinedload(OrdensServico.cliente)).order_by(FechamentoOS.data_referencia.desc(), OrdensServico.id.desc()).all()
    anos_disponiveis = [ano[0] for ano in db.session.query(extract('year', FechamentoOS.data_referencia)).distinct().order_by(extract('year', FechamentoOS.data_referencia).desc()).all()]
    if hoje.year not in anos_disponiveis: anos_disponiveis.insert(0, hoje.year)

    totais = {
        'valor_bruto': somar(item.valor_bruto for item in dados),
        'valor_pecas_compradas': somar(item.valor_pecas_compradas for item in dados),
        'valor_pecas_estoque': somar(item.valor_pecas_estoque for item in dados),
        'valor_gasto_servicos': somar(item.valor_gasto_servicos for item in dados),
        'comissao_mecanico': somar(item.comissao_mecanico for item in dados),
        'comissao_vendedor': somar(item.comissao_vendedor for item in dados),
        'taxa_nota_fiscal': somar(item.taxa_nota_fiscal for item in dados),
        'taxas_cartao': somar(item.taxas_cartao for item in dados),
        'lucro_estimado': somar(item.lucro_estimado for item in dados),
    }

    return render_template('relatorios/fechamento.html', dados=dados, anos_disponiveis=anos_disponiveis, mes_sel=filtro_mes, ano_sel=filtro_ano, cliente_sel=filtro_cliente, os_id_sel=filtro_os, totais=totais)

@relatorios_bp.route('/fechamento/editar/<int:id>', methods=['POST'])
@login_required
@permission_required('relatorios')
def editar_fechamento(id):
    item = FechamentoOS.query.get_or_404(id)
    
    # Captura os filtros que estavam ativos no momento da edição
    f_mes = request.form.get('filtro_mes')
    f_ano = request.form.get('filtro_ano')
    f_cliente = request.form.get('filtro_cliente')
    f_os_id = request.form.get('filtro_os_id')

    try:
        item.valor_pecas_compradas = limpar_moeda_segura(request.form.get('v_pecas_compradas'))
        item.valor_pecas_estoque = limpar_moeda_segura(request.form.get('v_pecas_estoque'))
        item.valor_gasto_servicos = limpar_moeda_segura(request.form.get('v_gasto_servicos'))
        item.comissao_mecanico = limpar_moeda_segura(request.form.get('v_comissao_mecanico'))
        item.comissao_vendedor = limpar_moeda_segura(request.form.get('v_comissao_vendedor'))
        item.taxas_cartao = limpar_moeda_segura(request.form.get('v_taxas_cartao'))
        item.taxa_nota_fiscal = limpar_moeda_segura(request.form.get('v_taxa_nf'))
        
        vendedor_manual = request.form.get('vendedor_nome')
        if vendedor_manual: item.vendedor_obs = vendedor_manual.upper()
        item.pagamento_metodo = request.form.get('pagamento', '').upper()
        item.obs_pagamento = request.form.get('obs_pagamento', '') 
        db.session.commit()
        registrar_log('fechamento_os', id, 'UPDATE', f"Atualizou valores de fechamento da OS #{item.os_id}")
        flash(f"Dados da OS #{item.os_id} atualizados!", "success")
    except Exception as e:
        db.session.rollback()
        print(f"Erro ao salvar update fechamento: {str(e)}")
        flash("Erro interno ao atualizar os dados.", "danger")
        
    # Redireciona devolvendo os filtros para a URL
    return redirect(url_for('relatorios.fechamento_financeiro', 
                            mes=f_mes, 
                            ano=f_ano, 
                            cliente=f_cliente, 
                            os_id=f_os_id))