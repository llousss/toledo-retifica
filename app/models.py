from app import db, login_manager
from flask_login import UserMixin
from werkzeug.security import generate_password_hash, check_password_hash
from datetime import datetime
import pytz

# --- FUNÇÃO AUXILIAR DE FUSO HORÁRIO ---
def get_local_time():
    fuso_br = pytz.timezone('America/Sao_Paulo')
    return datetime.now(fuso_br).replace(tzinfo=None)

# --- TABELA DE ASSOCIAÇÃO (USUÁRIO <-> MÓDULO) ---
# Substitui o antigo sistema complexo de perfis por uma ligação direta

usuario_modulos_diretos = db.Table('usuario_modulos_diretos',
    db.Column('usuario_id', db.Integer, db.ForeignKey('usuarios.id'), primary_key=True),
    db.Column('modulo_id', db.Integer, db.ForeignKey('modulos.id'), primary_key=True)
)

# --- SISTEMA DE USUÁRIOS E PERMISSÕES SIMPLIFICADO ---

class Modulo(db.Model):
    __tablename__ = 'modulos'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(50), nullable=False)
    chave = db.Column(db.String(50), unique=True, nullable=False)

class Role(db.Model):
    __tablename__ = 'roles'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(50), nullable=False)
    usuarios = db.relationship('Usuario', backref='role', lazy=True)

class Usuario(db.Model, UserMixin):
    __tablename__ = 'usuarios'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(100), nullable=False)
    email = db.Column(db.String(100), unique=True, nullable=False)
    senha_hash = db.Column(db.String(255), nullable=False)
    role_id = db.Column(db.Integer, db.ForeignKey('roles.id'))
    ativo = db.Column(db.Boolean, default=True)
    forcar_troca_senha = db.Column(db.Boolean, default=True)

    # Nova ligação direta e única com os módulos
    modulos_diretos = db.relationship('Modulo', secondary=usuario_modulos_diretos, backref='usuarios_autorizados')

    def tem_permissao(self, chave_modulo):
        # Níveis 1 (Admin) e 2 (Gerente) têm acesso inquestionável a tudo
        if self.role_id in [1, 2]:
            return True
        # Se for usuário comum, verifica se ele tem o módulo ligado na sua checklist
        return any(m.chave == chave_modulo for m in self.modulos_diretos)

    def get_home_url(self):
        if self.role_id in [1, 2]:
            return 'admin.dashboard'
        
        prioridade = [
            ('os', 'os.listar_os'),
            ('contas_pagar', 'financeiro.listar_contas'),
            ('recebiveis', 'financeiro.listar_recebiveis'),
            ('cartoes', 'financeiro.listar_cartoes'),
            ('clientes', 'clientes.listar'),
            ('produtos', 'produtos.listar'),
            ('combustiveis', 'combustiveis.listar'),
            ('rh', 'rh.listar'),
            ('relatorios', 'relatorios.index')
        ]
        
        for chave, rota in prioridade:
            if self.tem_permissao(chave):
                return rota
                
        return 'auth.logout'

    def set_senha(self, senha):
        self.senha_hash = generate_password_hash(senha)

    def checar_senha(self, senha):
        return check_password_hash(self.senha_hash, senha)

# --- CLIENTES E VEÍCULOS ---
class Cliente(db.Model):
    __tablename__ = 'clientes'
    id = db.Column(db.Integer, primary_key=True)
    tipo_pessoa = db.Column(db.String(10), nullable=False, default='Fisica') 
    nome = db.Column(db.String(150), nullable=False) 
    nome_fantasia = db.Column(db.String(150), nullable=False) 
    email = db.Column(db.String(100), nullable=False)
    rg_cnpj = db.Column(db.String(20), nullable=False)
    cpf_ie = db.Column(db.String(20), nullable=False) 
    cep = db.Column(db.String(10), nullable=False)
    endereco = db.Column(db.Text, nullable=False)
    bairro = db.Column(db.String(100), nullable=False)
    cidade = db.Column(db.String(100), nullable=False)
    estado = db.Column(db.String(2), nullable=False)
    telefone = db.Column(db.String(20), nullable=False)
    celular = db.Column(db.String(20), nullable=False)
    ativo = db.Column(db.Boolean, nullable=False, default=True)
    
    data_ultimo_contato = db.Column(db.Date, nullable=True)
    quantidade_contatos_sem_os = db.Column(db.Integer, default=0)

    @property
    def pendencias_cadastro(self):
        from app.utils.cadastro_cliente import pendencias_cadastro
        return pendencias_cadastro(self)

class Veiculo(db.Model):
    __tablename__ = 'veiculos'
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'))
    placa = db.Column(db.String(10))
    modelo = db.Column(db.String(100))
    motor = db.Column(db.String(100))
    ano = db.Column(db.Integer)
    is_frota = db.Column(db.Boolean, default=False) 

# --- CATÁLOGO DE PRODUTOS E SERVIÇOS ---
class ProdutoServico(db.Model):
    __tablename__ = 'produtos_servicos'
    id = db.Column(db.Integer, primary_key=True)
    tipo = db.Column(db.String(10), nullable=False) 
    descricao = db.Column(db.String(255), nullable=False)
    valor_unitario = db.Column(db.Numeric(10, 2), default=0)
    valor_custo = db.Column(db.Numeric(10, 2), nullable=True)
    percentual_venda = db.Column(db.Numeric(7, 2), nullable=True)
    quantidade_atual = db.Column(db.Numeric(10, 2), default=0)
    estoque_minimo = db.Column(db.Numeric(10, 2), default=0)
    unidade_medida = db.Column(db.String(10), default='UN')
    criado_em = db.Column(db.DateTime, default=get_local_time)
    movimentacoes = db.relationship('MovimentacaoEstoque', backref='produto', lazy=True, cascade="all, delete-orphan")

    @property
    def valor_total_estoque(self):
        if self.tipo == 'peca':
            return (self.valor_unitario or 0) * (self.quantidade_atual or 0)
        return 0

class MovimentacaoEstoque(db.Model):
    __tablename__ = 'movimentacoes_estoque'
    id = db.Column(db.Integer, primary_key=True)
    produto_id = db.Column(db.Integer, db.ForeignKey('produtos_servicos.id'), nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'), nullable=False)
    tipo = db.Column(db.String(10), nullable=False) 
    quantidade = db.Column(db.Numeric(10, 2), nullable=False)
    motivo = db.Column(db.String(255))
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), index=True)
    estorno_de_id = db.Column(db.Integer, db.ForeignKey('movimentacoes_estoque.id'), unique=True)
    data_hora = db.Column(db.DateTime, default=get_local_time)
    usuario = db.relationship('Usuario', backref='minhas_movimentacoes')

# --- ORDEM DE SERVIÇO ---
class OrdensServico(db.Model):
    __tablename__ = 'ordens_servico'
    id = db.Column(db.Integer, primary_key=True)
    data_emissao = db.Column(db.DateTime, default=get_local_time)
    data_entrega_prevista = db.Column(db.Date, nullable=False)
    data_saida_veiculo = db.Column(db.Date, nullable=True) 
    filial = db.Column(db.String(20), default='toledo')
    
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'))
    veiculo_id = db.Column(db.Integer, db.ForeignKey('veiculos.id'))
    veiculo_motor = db.Column(db.String(200))
    km_atual = db.Column(db.Integer)
    vendedor_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'))
    cancelado_por_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'))
    vendedor_nome = db.Column(db.String(100))
    vendedor_funcionario_id = db.Column(db.Integer, db.ForeignKey('funcionarios.id'), nullable=True)
    
    valor_total_mao_de_obra = db.Column(db.Numeric(10, 2), default=0)
    desconto_mao_de_obra = db.Column(db.Numeric(10, 2), default=0)
    valor_total_pecas = db.Column(db.Numeric(10, 2), default=0)
    desconto_pecas = db.Column(db.Numeric(10, 2), default=0)
    
    retifica_nome = db.Column(db.String(150))
    retifica_razao_social = db.Column(db.String(150))
    retifica_cnpj = db.Column(db.String(20))
    retifica_endereco = db.Column(db.String(255))
    retifica_telefone = db.Column(db.String(20))
    retifica_valor = db.Column(db.Numeric(10, 2), default=0)
    retifica_obs = db.Column(db.Text)
    
    valor_geral = db.Column(db.Numeric(10, 2), default=0)
    forma_pagamento = db.Column(db.String(50))
    chave_pix = db.Column(db.String(100))
    observacoes_pagamento = db.Column(db.Text)
    observacoes_gerais = db.Column(db.Text)
    status = db.Column(db.String(20), default='Aberta')
    data_finalizacao_anterior = db.Column(db.Date, nullable=True)
    reaberta_em = db.Column(db.DateTime, nullable=True)
    estoque_controlado = db.Column(db.Boolean, nullable=False, default=False, server_default='0')
    motivo_cancelamento = db.Column(db.Text)

    cliente = db.relationship('Cliente', backref='lista_ordens')
    veiculo = db.relationship('Veiculo', backref='lista_ordens')
    vendedor = db.relationship('Usuario', foreign_keys=[vendedor_id], backref='vendas_realizadas')
    cancelado_por = db.relationship('Usuario', foreign_keys=[cancelado_por_id])
    funcionario_vendedor = db.relationship('Funcionario', foreign_keys=[vendedor_funcionario_id], backref='ordens_vendidas')
    os_itens = db.relationship('OSItem', backref='ordem', lazy=True, cascade="all, delete-orphan")

class OSItem(db.Model):
    __tablename__ = 'os_itens'
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'))
    tipo = db.Column(db.String(10)) 
    descricao = db.Column(db.String(255))
    quantidade = db.Column(db.Numeric(10, 2), default=1) 
    valor_unitario = db.Column(db.Numeric(10, 2))
    valor_total = db.Column(db.Numeric(10, 2))
    cancelado = db.Column(db.Boolean, default=False)

# --- MÓDULO DE RELATÓRIO DE FECHAMENTO ---
class FechamentoOS(db.Model):
    __tablename__ = 'fechamento_os'
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), nullable=False)
    data_referencia = db.Column(db.Date, nullable=False, default=get_local_time)
    valor_pecas_compradas = db.Column(db.Numeric(10, 2), default=0)
    valor_pecas_estoque = db.Column(db.Numeric(10, 2), default=0)
    valor_gasto_servicos = db.Column(db.Numeric(10, 2), default=0)
    comissao_mecanico = db.Column(db.Numeric(10, 2), default=0)
    comissao_vendedor = db.Column(db.Numeric(10, 2), default=0)
    taxas_cartao = db.Column(db.Numeric(10, 2), default=0)
    taxa_nota_fiscal = db.Column(db.Numeric(10, 2), default=0) 
    vendedor_obs = db.Column(db.String(100))
    pagamento_metodo = db.Column(db.String(100))
    obs_pagamento = db.Column(db.String(255))
    arquivo_os = db.Column(db.String(255))
    arquivo_boleto = db.Column(db.String(255))
    arquivo_nf = db.Column(db.String(255))
    arquivo_relacao_pecas = db.Column(db.String(255))
    ordem = db.relationship('OrdensServico', backref=db.backref('fechamento', uselist=False, cascade="all, delete-orphan"))

    @property
    def valor_bruto(self):
        bruto = sum(item.valor_total for item in self.ordem.os_itens if not item.cancelado)
        bruto -= (self.ordem.desconto_mao_de_obra or 0)
        bruto -= (self.ordem.desconto_pecas or 0)
        return bruto

    @property
    def lucro_estimado(self):
        bruto = self.valor_bruto
        custos = (
            (self.valor_pecas_compradas or 0) + (self.valor_pecas_estoque or 0) + 
            (self.valor_gasto_servicos or 0) + (self.comissao_mecanico or 0) + 
            (self.comissao_vendedor or 0) + (self.taxas_cartao or 0) + (self.taxa_nota_fiscal or 0)
        )
        return bruto - custos

class TermoGarantia(db.Model):
    __tablename__ = 'termos_garantia'
    id = db.Column(db.Integer, primary_key=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), nullable=False, unique=True)

    cliente_nome = db.Column(db.String(150))
    cliente_documento = db.Column(db.String(20))
    cliente_telefone = db.Column(db.String(20))
    cliente_endereco = db.Column(db.String(255))
    veiculo_motor = db.Column(db.String(200))
    veiculo_placa = db.Column(db.String(10))
    km_atual = db.Column(db.Integer)
    data_emissao = db.Column(db.Date)
    data_saida = db.Column(db.Date)
    responsavel_nome = db.Column(db.String(100))

    descricao_cobertura = db.Column(db.Text)
    prazo_garantia = db.Column(db.String(100))
    data_inicio = db.Column(db.Date)
    data_termino = db.Column(db.Date)
    condicoes = db.Column(db.Text)
    exclusoes = db.Column(db.Text)
    observacoes = db.Column(db.Text)
    emissor_nome = db.Column(db.String(100))
    emissor_cargo = db.Column(db.String(100))

    criado_em = db.Column(db.DateTime, default=get_local_time)
    atualizado_em = db.Column(db.DateTime, default=get_local_time, onupdate=get_local_time)

    ordem = db.relationship('OrdensServico', backref=db.backref('termo_garantia', uselist=False, cascade="all, delete-orphan"))

# --- FINANCEIRO ---
class ContasPagar(db.Model):
    __tablename__ = 'contas_pagar'
    id = db.Column(db.Integer, primary_key=True)
    grupo_id = db.Column(db.String(50), nullable=True)
    data_vencimento = db.Column(db.Date, nullable=False)
    cedente = db.Column(db.String(150), nullable=False)
    valor = db.Column(db.Numeric(10, 2), nullable=False)
    tipo_pgto = db.Column(db.String(50))
    status = db.Column(db.String(20), default='Pendente')
    data_pagamento = db.Column(db.Date, nullable=True)
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), nullable=True)
    filial = db.Column(db.String(20), default='toledo')
    tipo_pessoa = db.Column(db.String(20), default='Juridica') 
    observacoes = db.Column(db.Text, nullable=True)
    is_gasto_fixo = db.Column(db.Boolean, default=False, nullable=False)
    is_insumo = db.Column(db.Boolean, default=False, nullable=False)
    ordem_servico = db.relationship('OrdensServico', backref='despesas_vinculadas')

class Recebiveis(db.Model):
    __tablename__ = 'recebiveis'
    id = db.Column(db.Integer, primary_key=True)
    cliente_id = db.Column(db.Integer, db.ForeignKey('clientes.id'))
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), nullable=True)
    filial = db.Column(db.String(20), default='toledo')
    tipo = db.Column(db.String(20)) 
    forma_pagamento_texto = db.Column(db.String(100))
    parcela_atual = db.Column(db.Integer, default=1)
    total_parcelas = db.Column(db.Integer, default=1)
    valor = db.Column(db.Numeric(10, 2), nullable=False)
    valor_total = db.Column(db.Numeric(10, 2))
    numero_documento = db.Column(db.String(50))
    data_vencimento = db.Column(db.Date)
    descricao = db.Column(db.Text)
    status = db.Column(db.String(20), default='Pendente')
    cliente = db.relationship('Cliente', backref='meus_recebiveis')
    ordem_servico = db.relationship('OrdensServico', backref='recebiveis_vinculados')

class GastoFixo(db.Model):
    __tablename__ = 'gastos_fixos'
    id = db.Column(db.Integer, primary_key=True)
    descricao = db.Column(db.String(255), nullable=False)
    valor = db.Column(db.Numeric(10, 2), nullable=False, default=0)
    criado_em = db.Column(db.DateTime, default=get_local_time)

class CartaoCredito(db.Model):
    __tablename__ = 'cartoes_credito'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(50), nullable=False, unique=True)
    dia_vencimento = db.Column(db.Integer, nullable=True)
    criado_em = db.Column(db.DateTime, default=get_local_time)
    compras = db.relationship('CompraCartao', backref='cartao', cascade="all, delete-orphan")

class CompraCartao(db.Model):
    __tablename__ = 'compras_cartao'
    id = db.Column(db.Integer, primary_key=True)
    cartao_id = db.Column(db.Integer, db.ForeignKey('cartoes_credito.id'), nullable=False)
    data_compra = db.Column(db.Date, nullable=False)
    local_compra = db.Column(db.String(150), nullable=False)
    colaborador = db.Column(db.String(100))
    valor_total = db.Column(db.Numeric(10, 2), nullable=False)
    parcela_atual = db.Column(db.Integer, default=1)
    total_parcelas = db.Column(db.Integer, default=1)
    is_insumo = db.Column(db.Boolean, default=False, nullable=False)

    @property
    def valor_parcela(self):
        if self.total_parcelas > 0:
            return self.valor_total / self.total_parcelas
        return self.valor_total

    @property
    def saldo_devedor(self):
        parcelas_restantes = self.total_parcelas - self.parcela_atual
        return parcelas_restantes * self.valor_parcela


class Combustiveis(db.Model):
    __tablename__ = 'combustiveis'
    id = db.Column(db.Integer, primary_key=True)
    data = db.Column(db.Date, nullable=False, default=get_local_time)
    veiculo_id = db.Column(db.Integer, db.ForeignKey('veiculos.id'), nullable=False)
    valor_total = db.Column(db.Numeric(10, 2), nullable=True)
    pedagio = db.Column(db.Numeric(10, 2), default=0)
    criado_em = db.Column(db.DateTime, default=get_local_time)
    veiculo = db.relationship('Veiculo', backref='abastecimentos')

class Funcionario(db.Model):
    __tablename__ = 'funcionarios'
    id = db.Column(db.Integer, primary_key=True)
    nome = db.Column(db.String(150), nullable=False)
    cpf_cnpj = db.Column(db.String(20))
    pix = db.Column(db.String(100))
    cep = db.Column(db.String(10))
    endereco = db.Column(db.Text)
    numero = db.Column(db.String(20))
    contato_urgencia = db.Column(db.String(100))
    contato_urgencia_2 = db.Column(db.String(100))
    data_admissao = db.Column(db.Date)
    cargo = db.Column(db.String(100))
    salario_base = db.Column(db.Numeric(10, 2))
    ativo = db.Column(db.Boolean, default=True)

class Emprestimo(db.Model):
    __tablename__ = 'emprestimos'
    id = db.Column(db.Integer, primary_key=True)
    funcionario_id = db.Column(db.Integer, db.ForeignKey('funcionarios.id'))
    data = db.Column(db.Date, default=get_local_time)
    valor_total = db.Column(db.Numeric(10, 2), nullable=False)
    parcelas = db.Column(db.Integer, nullable=False)
    valor_parcela = db.Column(db.Numeric(10, 2), nullable=False)
    descricao = db.Column(db.String(255))
    parcelas_pagas = db.Column(db.Integer, default=0)
    status = db.Column(db.String(50), default='Ativo')
    
    funcionario = db.relationship('Funcionario', backref='emprestimos')

class FolhaPagamento(db.Model):
    __tablename__ = 'folha_pagamento'
    id = db.Column(db.Integer, primary_key=True)
    funcionario_id = db.Column(db.Integer, db.ForeignKey('funcionarios.id'))
    data_pagamento = db.Column(db.Date)
    tipo = db.Column(db.String(50)) 
    salario_quinzena = db.Column(db.Numeric(10, 2), default=0)
    vale = db.Column(db.Numeric(10, 2), default=0)
    vale_obs = db.Column(db.Text)
    comissao = db.Column(db.Numeric(10, 2), default=0)
    comissao_obs = db.Column(db.Text)
    extra = db.Column(db.Numeric(10, 2), default=0)
    extra_obs = db.Column(db.Text)
    falta = db.Column(db.Numeric(10, 2), default=0)
    falta_obs = db.Column(db.Text)
    valor_total = db.Column(db.Numeric(10, 2), default=0) 
    emprestimo_desconto = db.Column(db.Numeric(10, 2), default=0)
    status = db.Column(db.String(20), default='Pendente')
    funcionario = db.relationship('Funcionario', backref='pagamentos')
    comissoes_detalhadas = db.relationship('ComissaoFolha', backref='folha', cascade="all, delete-orphan", lazy=True)
    emprestimos_detalhados = db.relationship('FolhaEmprestimo', backref='folha', cascade="all, delete-orphan", lazy=True)

class FolhaEmprestimo(db.Model):
    __tablename__ = 'folha_emprestimos'
    id = db.Column(db.Integer, primary_key=True)
    folha_id = db.Column(db.Integer, db.ForeignKey('folha_pagamento.id'), nullable=False)
    emprestimo_id = db.Column(db.Integer, db.ForeignKey('emprestimos.id'), nullable=False)
    valor_descontado = db.Column(db.Numeric(10, 2), nullable=False)
    emprestimo = db.relationship('Emprestimo')

class ComissaoFolha(db.Model):
    __tablename__ = 'comissoes_folha'
    id = db.Column(db.Integer, primary_key=True)
    folha_id = db.Column(db.Integer, db.ForeignKey('folha_pagamento.id'), nullable=False)
    os_id = db.Column(db.Integer, db.ForeignKey('ordens_servico.id'), nullable=False)
    porcentagem = db.Column(db.Numeric(5, 2))
    valor_base = db.Column(db.Numeric(10, 2))
    valor_comissao = db.Column(db.Numeric(10, 2))
    os = db.relationship('OrdensServico')

class LogSistema(db.Model):
    __tablename__ = 'logs_sistema'
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey('usuarios.id'))
    tabela_afetada = db.Column(db.String(50))
    registro_id = db.Column(db.Integer)
    acao = db.Column(db.String(20))
    descricao = db.Column(db.Text)
    data_hora = db.Column(db.DateTime, default=get_local_time)
    ip_address = db.Column(db.String(45))
    usuario = db.relationship('Usuario', foreign_keys=[usuario_id], backref='logs')

@login_manager.user_loader
def load_user(user_id):
    return Usuario.query.get(int(user_id))
