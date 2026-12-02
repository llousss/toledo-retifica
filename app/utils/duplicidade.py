"""Avisos de duplicidade antes de qualquer escrita dos cadastros protegidos."""
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from functools import wraps
import hashlib
import json
import re

from dateutil.relativedelta import relativedelta
from flask import current_app, jsonify, make_response, render_template, request
from flask_login import current_user
from itsdangerous import URLSafeTimedSerializer, BadSignature

from app.models import Cliente, ContasPagar, Recebiveis, CartaoCredito, CompraCartao, ProdutoServico
from app.utils.helpers import limpar_moeda_segura


def normalizar(valor):
    return ' '.join(str(valor or '').split()).casefold()


def dinheiro(valor):
    return Decimal(str(valor)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def encontrar_duplicados(tipo, dados):
    """Retorna apenas identificadores e um resumo, sem documentos pessoais."""
    encontrados = {}

    def adicionar(registro, resumo):
        encontrados[registro.id] = {'id': registro.id, 'resumo': resumo}

    if tipo == 'clientes':
        documento = re.sub(r'\D', '', dados.get('rg_cnpj', ''))
        nome = normalizar(dados.get('nome'))
        for cliente in Cliente.query.all():
            if (documento and documento == re.sub(r'\D', '', cliente.rg_cnpj or '')) or (nome and nome == normalizar(cliente.nome)):
                adicionar(cliente, cliente.nome)
    elif tipo == 'catalogo':
        nome = normalizar(dados.get('descricao'))
        for item in ProdutoServico.query.filter_by(tipo=dados.get('tipo')).all():
            if nome and normalizar(item.descricao) == nome:
                adicionar(item, item.descricao)
    elif tipo == 'cartoes':
        nome = normalizar(dados.get('nome'))
        for cartao in CartaoCredito.query.all():
            if nome and normalizar(cartao.nome) == nome:
                adicionar(cartao, cartao.nome)
    else:
        valor = limpar_moeda_segura(dados.get('valor'))
        if tipo == 'contas':
            programar = dados.get('programar_conta') == 'on'
            recorrencia = dados.get('tipo_recorrencia')
            parcelas = 12 if programar and recorrencia == 'fixa' else int(dados.get('quantidade_meses') or 1) if programar else 1
            valor = valor / parcelas if programar and recorrencia == 'parcelada' and parcelas > 0 else valor
            data = datetime.strptime(dados.get('vencimento', ''), '%Y-%m-%d').date()
        elif tipo == 'recebiveis':
            parcelas = max(1, int(dados.get('total_parcelas') or 1))
            valor /= parcelas
            data = datetime.strptime(dados.get('data_vencimento', ''), '%Y-%m-%d').date()
        else:
            parcelas = max(1, int(dados.get('parcelas') or 1))
            data = datetime.strptime(dados.get('data', ''), '%Y-%m-%d').date()
        datas_manuais = dados.getlist('datas_manuais[]')
        for indice in range(parcelas):
            vencimento = data + relativedelta(months=indice)
            if tipo != 'compras' and dados.get('is_datas_manuais') == 'on' and indice < len(datas_manuais) and datas_manuais[indice].strip():
                vencimento = datetime.strptime(datas_manuais[indice], '%Y-%m-%d').date()
            if tipo == 'contas':
                candidatos = ContasPagar.query.filter_by(data_vencimento=vencimento, valor=dinheiro(valor), filial=dados.get('filial', 'toledo')).all()
                nome = normalizar(dados.get('cedente'))
                for item in candidatos:
                    # As parcelas recebem o sufixo (1/3) na rota de criação.
                    cedente = re.sub(r'\s+\(\d+/\d+\)$', '', item.cedente or '')
                    if nome and normalizar(cedente) == nome:
                        adicionar(item, f'{item.cedente} — {vencimento:%d/%m/%Y} — R$ {float(item.valor):.2f}'.replace('.', ','))
            elif tipo == 'recebiveis':
                cliente_id = dados.get('cliente_id', '')
                if not str(cliente_id).isdigit():
                    cliente = Cliente.query.filter(Cliente.nome.ilike(str(cliente_id).strip())).first()
                    cliente_id = cliente.id if cliente else None
                for item in Recebiveis.query.filter_by(cliente_id=cliente_id, data_vencimento=vencimento, valor=dinheiro(valor), filial=dados.get('filial', 'toledo')).all():
                    adicionar(item, f'Recebível — {vencimento:%d/%m/%Y} — R$ {float(item.valor):.2f}'.replace('.', ','))
            else:
                for item in CompraCartao.query.filter_by(cartao_id=dados.get('cartao_id'), data_compra=vencimento, valor_total=dinheiro(valor)).all():
                    if normalizar(item.local_compra) == normalizar(dados.get('local')):
                        adicionar(item, f'{item.local_compra} — {vencimento:%d/%m/%Y}')
    return list(encontrados.values())


def verificar_duplicidade(tipo):
    """Mantém permissões/CSRF das rotas e exige confirmação vinculada aos dados."""
    def decorator(funcao):
        @wraps(funcao)
        def protegida(*args, **kwargs):
            def executar():
                resposta = make_response(funcao(*args, **kwargs))
                # Evita consumir flashes seguindo o redirecionamento via fetch.
                if request.headers.get('X-Duplicidade-UI') == '1' and resposta.status_code in (302, 303):
                    return jsonify({'redirect': resposta.headers['Location']})
                return resposta

            if request.method != 'POST':
                return executar()
            dados = request.get_json(silent=True) if request.is_json else request.form
            dados = dados or {}
            try:
                duplicados = encontrar_duplicados(tipo, dados)
            except (ValueError, TypeError, ArithmeticError):
                # A validação original da rota responde aos dados inválidos.
                return executar()
            if not duplicados:
                return executar()
            campos = dict(dados) if request.is_json else dados.to_dict(flat=False)
            campos.pop('_confirmacao_duplicidade', None)
            campos.pop('csrf_token', None)
            assinatura = hashlib.sha256(json.dumps(campos, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            contexto = [current_user.id, request.endpoint, assinatura, sorted(d['id'] for d in duplicados)]
            serializer = URLSafeTimedSerializer(current_app.secret_key, salt='duplicidade-v1')
            token = dados.get('_confirmacao_duplicidade', '')
            bloqueado = tipo == 'cartoes'
            if token and not bloqueado:
                try:
                    if serializer.loads(token, max_age=600) == contexto:
                        return executar()
                except BadSignature:
                    pass
            resposta = {
                'success': False, 'duplicidade': True, 'bloqueado': bloqueado,
                'message': 'Já existe um cartão com esse nome. Use o cartão existente ou informe outro nome.' if bloqueado else 'Já existe um cadastro semelhante. Deseja criar mesmo assim?',
                'registros': duplicados[:10], 'total': len(duplicados),
                'token': None if bloqueado else serializer.dumps(contexto),
            }
            if request.is_json or request.headers.get('X-Duplicidade-UI') == '1':
                return jsonify(resposta), 409
            return render_template('duplicidade.html', aviso=resposta, campos=request.form, destino=request.path), 409
        return protegida
    return decorator
