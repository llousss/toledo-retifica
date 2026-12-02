-- ==========================================================
-- ESTRUTURA DE BANCO DE DATOS: SISTEMA TOLEDO
-- ==========================================================

-- 1. SISTEMA DE USUÁRIOS E PERMISSÕES
CREATE TABLE roles (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(50) NOT NULL -- Admin, Vendedor, Mecânico, etc.
);

CREATE TABLE usuarios (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(100) NOT NULL,
    email VARCHAR(100) UNIQUE NOT NULL,
    senha_hash VARCHAR(255) NOT NULL,
    role_id INTEGER REFERENCES roles(id),
    ativo BOOLEAN DEFAULT TRUE,
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 2. CADASTRO DE CLIENTES E VEÍCULOS
CREATE TABLE clientes (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(150) NOT NULL,
    endereco TEXT,
    bairro VARCHAR(100),
    cidade VARCHAR(100),
    estado CHAR(2),
    cep VARCHAR(10),
    telefone VARCHAR(20),
    celular VARCHAR(20),
    rg_cnpj VARCHAR(20),
    cpf_ie VARCHAR(20),
    criado_em TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE veiculos (
    id SERIAL PRIMARY KEY,
    cliente_id INTEGER REFERENCES clientes(id) ON DELETE CASCADE,
    modelo VARCHAR(100),
    placa VARCHAR(10) UNIQUE,
    ano INTEGER
);

-- 3. MÓDULO DE ORDEM DE SERVIÇO (OS)
CREATE TABLE ordens_servico (
    id SERIAL PRIMARY KEY,
    data_emissao TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    cliente_id INTEGER REFERENCES clientes(id),
    veiculo_id INTEGER REFERENCES veiculos(id),
    km_atual INTEGER,
    vendedor_id INTEGER REFERENCES usuarios(id),
    
    -- Financeiro na OS
    valor_total_mao_de_obra DECIMAL(10,2) DEFAULT 0,
    valor_total_pecas DECIMAL(10,2) DEFAULT 0,
    valor_geral DECIMAL(10,2) DEFAULT 0,
    
    forma_pagamento VARCHAR(50), -- pix, cartao_credito, cartao_debito, boleto, cheque
    chave_pix VARCHAR(100),
    observacoes_pagamento TEXT,
    observacoes_gerais TEXT,
    
    criado_por INTEGER REFERENCES usuarios(id),
    status VARCHAR(20) DEFAULT 'Aberta' -- Aberta, Finalizada, Cancelada
);

-- Itens da OS (Mão de Obra e Peças)
CREATE TABLE os_itens (
    id SERIAL PRIMARY KEY,
    os_id INTEGER REFERENCES ordens_servico(id) ON DELETE CASCADE,
    tipo VARCHAR(10), -- 'servico' ou 'peca'
    descricao VARCHAR(255),
    quantidade INTEGER DEFAULT 1,
    valor_unitario DECIMAL(10,2),
    valor_total DECIMAL(10,2)
);

-- 4. FINANCEIRO: CONTAS A PAGAR, RECEBER E CARTÕES
CREATE TABLE contas_pagar (
    id SERIAL PRIMARY KEY,
    descricao VARCHAR(255),
    valor DECIMAL(10,2),
    data_vencimento DATE,
    status VARCHAR(20) DEFAULT 'Pendente',
    categoria VARCHAR(50) -- Ex: Aluguel, Luz, etc.
);

CREATE TABLE recebiveis (
    id SERIAL PRIMARY KEY,
    os_id INTEGER REFERENCES ordens_servico(id),
    tipo VARCHAR(20), -- 'Boleto' ou 'Cheque'
    valor DECIMAL(10,2),
    data_vencimento DATE,
    status VARCHAR(20) DEFAULT 'Pendente'
);

CREATE TABLE transacoes_cartao (
    id SERIAL PRIMARY KEY,
    os_id INTEGER REFERENCES ordens_servico(id),
    tipo VARCHAR(20), -- 'Crédito' ou 'Débito'
    valor_bruto DECIMAL(10,2),
    data_transacao TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);

-- 5. MÓDULO DE COMBUSTÍVEL
CREATE TABLE combustiveis (
    id SERIAL PRIMARY KEY,
    veiculo_id INTEGER REFERENCES veiculos(id),
    quantidade_litros DECIMAL(10,2),
    valor_total DECIMAL(10,2),
    data_abastecimento DATE,
    usuario_registro INTEGER REFERENCES usuarios(id)
);

-- 6. RECURSOS HUMANOS: QUINZENAS E FOLHA
CREATE TABLE funcionarios (
    id SERIAL PRIMARY KEY,
    nome VARCHAR(150),
    salario_base DECIMAL(10,2),
    chave_pix VARCHAR(100)
);

CREATE TABLE folha_quinzenas (
    id SERIAL PRIMARY KEY,
    funcionario_id INTEGER REFERENCES funcionarios(id),
    data_periodo DATE,
    valor_salario_base DECIMAL(10,2),
    descontos DECIMAL(10,2) DEFAULT 0,
    extras DECIMAL(10,2) DEFAULT 0,
    saldo_quinzena DECIMAL(10,2),
    pago BOOLEAN DEFAULT FALSE,
    data_pagamento TIMESTAMP
);

-- 7. SISTEMA DE LOGS E AUDITORIA (Para o Dashboard Admin)
CREATE TABLE logs_sistema (
    id SERIAL PRIMARY KEY,
    usuario_id INTEGER REFERENCES usuarios(id),
    tabela_afetada VARCHAR(50),
    registro_id INTEGER,
    acao VARCHAR(20), -- 'INSERT', 'UPDATE', 'DELETE'
    descricao TEXT,
    data_hora TIMESTAMP DEFAULT CURRENT_TIMESTAMP
);