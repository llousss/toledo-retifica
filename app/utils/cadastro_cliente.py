"""Regra única de completude, sem flags persistidas nem dados substitutos."""
import re

CAMPOS = ('tipo_pessoa', 'nome', 'nome_fantasia', 'email', 'rg_cnpj', 'cpf_ie',
          'cep', 'endereco', 'bairro', 'cidade', 'estado', 'telefone', 'celular')


def pendencias_cadastro(cliente):
    if cliente is None:
        return ['Cliente válido vinculado']
    obter = cliente.get if isinstance(cliente, dict) else lambda k: getattr(cliente, k, None)
    tipo = obter('tipo_pessoa')
    campos = {'nome': 'Nome / Razão social',
              'rg_cnpj': 'CNPJ' if tipo == 'Juridica' else 'CPF',
              'cpf_ie': 'Inscrição estadual' if tipo == 'Juridica' else 'RG',
              'email': 'E-mail', 'celular': 'Celular', 'telefone': 'Telefone Fixo',
              'cep': 'CEP', 'endereco': 'Endereço', 'bairro': 'Bairro',
              'cidade': 'Cidade', 'estado': 'Estado'}
    if tipo == 'Juridica':
        campos['nome_fantasia'] = 'Nome Fantasia'
    faltantes = [] if tipo in ('Fisica', 'Juridica') else ['Tipo de pessoa']
    for campo, label in campos.items():
        valor = str(obter(campo) or '').strip()
        presente = any(c.isalnum() for c in valor)
        if campo in ('rg_cnpj', 'cep', 'telefone', 'celular'):
            presente = any(c.isdigit() for c in valor)
        if not presente:
            faltantes.append(label)
    return faltantes


def normalizar_cadastro(dados):
    # Strings vazias representam ausência e são compatíveis com NOT NULL
    # no SQLite/MySQL existentes; não usar placeholders ou documentos fictícios.
    resultado = {campo: str(dados.get(campo) or '').strip() for campo in CAMPOS}
    for campo in CAMPOS:
        if campo in ('rg_cnpj', 'cep', 'telefone', 'celular'):
            resultado[campo] = ''.join(filter(str.isdigit, resultado[campo]))
        elif campo == 'cpf_ie':
            resultado[campo] = ''.join(filter(str.isalnum, resultado[campo])).upper()
        elif campo == 'email':
            resultado[campo] = resultado[campo].lower()
        elif campo != 'tipo_pessoa':
            resultado[campo] = resultado[campo].upper()
    if resultado['tipo_pessoa'] == 'Fisica' and resultado['nome_fantasia'] in ('', 'PF'):
        resultado['nome_fantasia'] = ('PF - ' + resultado['nome'])[:150]
    return resultado


def validar_dados(dados, completo=True):
    faltantes = pendencias_cadastro(dados)
    if not completo:
        faltantes = [p for p in faltantes if p in ('Tipo de pessoa', 'Nome / Razão social')]
    if faltantes:
        raise ValueError('Cadastro pendente. Preencha: ' + ', '.join(faltantes) + '.')
    limites = {'nome': 150, 'nome_fantasia': 150, 'email': 100, 'rg_cnpj': 20,
               'cpf_ie': 20, 'cep': 10, 'bairro': 100, 'cidade': 100, 'estado': 2,
               'telefone': 20, 'celular': 20}
    for campo, limite in limites.items():
        if len(dados[campo]) > limite:
            raise ValueError(f'O campo {campo} excede {limite} caracteres.')
    if dados['email'] and not re.fullmatch(r'[^\s@]+@[^\s@]+', dados['email']):
        raise ValueError('Informe um e-mail válido.')


def resumo_cliente(cliente):
    pendencias = pendencias_cadastro(cliente)
    return dict(id=cliente.id, nome=cliente.nome, nome_fantasia=cliente.nome_fantasia, rg_cnpj=cliente.rg_cnpj,
                celular=cliente.celular, ativo=cliente.ativo,
                cadastro_completo=not pendencias, campos_faltantes=pendencias)
