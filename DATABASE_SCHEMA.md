# Esquema do Banco de Dados (Toledo Retífica)

Este documento detalha toda a estrutura do banco de dados (tabelas, colunas, chaves primárias/estrangeiras e tipos de dados) para fins de manutenção e consulta rápida. O ORM utilizado é o **SQLAlchemy**.

---

## 1. Módulo de Usuários e Permissões

### Tabela: `modulos`
Catálogo de todos os módulos do sistema disponíveis para permissão.
- `id` (Integer, PK)
- `nome` (String 50): Nome amigável (ex: "Contas a Pagar")
- `chave` (String 50, Unique): Chave interna do módulo (ex: "contas_pagar")

### Tabela: `roles`
Cargos ou papéis no sistema (ex: Admin, Gerente, Comum).
- `id` (Integer, PK)
- `nome` (String 50)

### Tabela: `usuarios`
Usuários que acessam o sistema.
- `id` (Integer, PK)
- `nome` (String 100)
- `email` (String 100, Unique)
- `senha_hash` (String 255): Senha criptografada
- `role_id` (Integer, FK -> `roles.id`)
- `ativo` (Boolean): default True
- `forcar_troca_senha` (Boolean): default True

### Tabela: `usuario_modulos_diretos` (Associação N:N)
Relaciona um usuário comum com os módulos que ele pode acessar.
- `usuario_id` (Integer, FK -> `usuarios.id`, PK)
- `modulo_id` (Integer, FK -> `modulos.id`, PK)

---

## 2. Clientes e Veículos

### Tabela: `clientes`

Pré-cadastro (28/09/2026): sem alteração de esquema. Tipo e nome são obrigatórios;
campos de texto restantes podem conter `''` até a regularização. NOT NULL permanece
inalterado. A propriedade `pendencias_cadastro` é calculada, não uma coluna, e a
finalização da OS exige completude. Convenção existente: `rg_cnpj` armazena CPF/CNPJ;
`cpf_ie` armazena RG/inscrição estadual. Nome fantasia PF recebe `PF - NOME` quando vazio.

- `id` (Integer, PK)
- `tipo_pessoa` (String 10): "Fisica" ou "Juridica"
- `nome` (String 150)
- `nome_fantasia` (String 150)
- `email` (String 100)
- `rg_cnpj` (String 20)
- `cpf_ie` (String 20)
- `cep` (String 10)
- `endereco` (Text)
- `bairro` (String 100)
- `cidade` (String 100)
- `estado` (String 2)
- `telefone` (String 20)
- `celular` (String 20)
- `ativo` (Boolean): default True
- `data_ultimo_contato` (Date, Nullable)
- `quantidade_contatos_sem_os` (Integer): default 0

### Tabela: `veiculos`
- `id` (Integer, PK)
- `cliente_id` (Integer, FK -> `clientes.id`)
- `placa` (String 10)
- `modelo` (String 100)
- `motor` (String 100)
- `ano` (Integer)
- `is_frota` (Boolean): default False

---

## 3. Catálogo e Estoque

### Tabela: `produtos_servicos`
- `id` (Integer, PK)
- `tipo` (String 10): "peca" ou "servico"
- `descricao` (String 255)
- `valor_unitario` (Numeric 10,2): Preço de venda unitário, utilizado nas buscas da OS.
- `valor_custo` (Numeric 10,2, Nullable): Custo unitário da peça; nulo significa não informado.
- `percentual_venda` (Numeric 7,2, Nullable): Acréscimo percentual sobre o custo, não margem sobre a venda. Ex.: custo 10,00 e percentual 70 produzem venda 17,00.
- `quantidade_atual` (Numeric 10,2)
- `estoque_minimo` (Numeric 10,2)
- `unidade_medida` (String 10): default 'UN'
- `criado_em` (DateTime)

Na criação/edição de peças com custo e percentual preenchidos, o servidor calcula `valor_unitario = valor_custo × (1 + percentual_venda / 100)`, arredondado para centavos (ROUND_HALF_UP). Os campos de custo e percentual devem ser preenchidos juntos; ambos nulos permitem venda manual para cadastros sem custo conhecido. Serviços mantêm venda manual. A migração `catalogo_precificacao_migration.py` adiciona somente as duas colunas anuláveis, sem alterar preços existentes ou itens de OS emitidas.

### Tabela: `movimentacoes_estoque`
- `id` (Integer, PK)
- `produto_id` (Integer, FK -> `produtos_servicos.id`)
- `usuario_id` (Integer, FK -> `usuarios.id`)
- `tipo` (String 10): "ENTRADA" ou "SAIDA"
- `quantidade` (Numeric 10,2)
- `motivo` (String 255)
- `os_id` (Integer, Nullable, índice, FK -> `ordens_servico.id`): OS que originou a baixa ou o estorno.
- `estorno_de_id` (Integer, Nullable, Unique, FK -> `movimentacoes_estoque.id`): baixa original estornada; impede estornos repetidos.
- `data_hora` (DateTime)

---

## 4. Ordens de Serviço (OS)

### Tabela: `ordens_servico`
- `id` (Integer, PK)
- `data_emissao` (DateTime)
- `data_entrega_prevista` (Date)
- `data_saida_veiculo` (Date, Nullable)
- `filial` (String 20): default 'toledo'
- `cliente_id` (Integer, FK -> `clientes.id`)
- `veiculo_id` (Integer, FK -> `veiculos.id`)
- `veiculo_motor` (String 200)
- `km_atual` (Integer)
- `vendedor_id` (Integer, FK -> `usuarios.id`)
- `cancelado_por_id` (Integer, FK -> `usuarios.id`)
- `vendedor_nome` (String 100)
- `vendedor_funcionario_id` (Integer, FK -> `funcionarios.id`)
- `valor_total_mao_de_obra` (Numeric 10,2)
- `desconto_mao_de_obra` (Numeric 10,2)
- `valor_total_pecas` (Numeric 10,2)
- `desconto_pecas` (Numeric 10,2)
- `retifica_nome` (String 150)
- `retifica_razao_social` (String 150)
- `retifica_cnpj` (String 20)
- `retifica_endereco` (String 255)
- `retifica_telefone` (String 20)
- `retifica_valor` (Numeric 10,2)
- `retifica_obs` (Text)
- `valor_geral` (Numeric 10,2)
- `forma_pagamento` (String 50)
- `chave_pix` (String 100)
- `observacoes_pagamento` (Text)
- `observacoes_gerais` (Text)
- `status` (String 20): Aberta, Finalizada ou Cancelada.
- `data_finalizacao_anterior` (Date, Nullable): cópia da data de referência do fechamento imediatamente anterior à última reabertura; não é a data/hora real da finalização.
- `reaberta_em` (DateTime, Nullable): momento da última reabertura no horário de Brasília.
- `estoque_controlado` (Boolean, Not Null, default False): indica que o fluxo rastreável foi aplicado; permite distinguir OS novas sem baixa de registros antigos sem histórico.
- `motivo_cancelamento` (Text)

A migração aditiva `os_reabertura_migration.py` adiciona esses campos e índices sem alterar saldos, datas ou status existentes. Reaberturas ficam registradas em `logs_sistema` com usuário, data/hora, motivo e data de fechamento anterior. Baixas legadas só são vinculadas ao reabrir quando existe um único log de finalização e histórico compatível; OS antigas com peças e sem movimentações são bloqueadas para conferência. Produtos com histórico de estoque de OS e OS finalizadas/reabertas ou com vínculos financeiros não podem ser excluídos pela aplicação.

### Tabela: `os_itens`
Itens (peças ou serviços) atrelados a uma OS.
- `id` (Integer, PK)
- `os_id` (Integer, FK -> `ordens_servico.id`)
- `tipo` (String 10): "peca" ou "servico"
- `descricao` (String 255)
- `quantidade` (Numeric 10,2)
- `valor_unitario` (Numeric 10,2)
- `valor_total` (Numeric 10,2)
- `cancelado` (Boolean): default False; desconsidera o item apenas no relatório. Preservado na edição por ID e não interfere na baixa de estoque.

### Tabela: `fechamento_os`
Documentação financeira e controle de lucro da OS finalizada.
- `id` (Integer, PK)
- `os_id` (Integer, FK -> `ordens_servico.id`)
- `data_referencia` (Date): Data para uso nos relatórios financeiros
- `valor_pecas_compradas` (Numeric 10,2)
- `valor_pecas_estoque` (Numeric 10,2)
- `valor_gasto_servicos` (Numeric 10,2)
- `comissao_mecanico` (Numeric 10,2)
- `comissao_vendedor` (Numeric 10,2)
- `taxas_cartao` (Numeric 10,2)
- `taxa_nota_fiscal` (Numeric 10,2)
- `vendedor_obs` (String 100)
- `pagamento_metodo` (String 100)
- `obs_pagamento` (String 255)
- `arquivo_os`, `arquivo_boleto`, `arquivo_nf` (String 255): Caminhos dos PDFs no S3 Cloudflare R2
- `arquivo_relacao_pecas` (String 255): Caminhos dos PDFs de Relação de Peças no S3 Cloudflare R2, múltiplos arquivos separados por `|` (mesmo padrão de `arquivo_boleto`/`arquivo_nf`)

### Tabela: `termos_garantia`
Termo de Garantia individual por OS finalizada, vinculado 1:1 a `ordens_servico`.
- `id` (Integer, PK)
- `os_id` (Integer, FK -> `ordens_servico.id`, único)
- `cliente_nome`, `cliente_documento`, `cliente_telefone`, `cliente_endereco`: snapshot editável dos dados do cliente no momento do termo
- `veiculo_motor`, `veiculo_placa`, `km_atual`: snapshot editável dos dados do veículo
- `data_emissao`, `data_saida` (Date): datas da OS, editáveis no termo
- `responsavel_nome` (String 100): vendedor/responsável pela OS
- `descricao_cobertura` (Text, opcional)
- `prazo_garantia` (String 100, opcional)
- `data_inicio`, `data_termino` (Date, opcionais): vigência da garantia
- `condicoes`, `exclusoes`, `observacoes` (Text, opcionais)
- `emissor_nome` (String 100, opcional), `emissor_cargo` (String 100)
- Todos os campos do termo são opcionais; nenhum é obrigatório no formulário.
- `criado_em`, `atualizado_em` (DateTime)
- Os itens (peças/serviços) exibidos no termo não são duplicados aqui: a impressão lê `ordem.os_itens` (não cancelados) ao vivo.

---

## 5. Módulo Financeiro

### Tabela: `contas_pagar`
- `id` (Integer, PK)
- `grupo_id` (String 50, Nullable)
- `data_vencimento` (Date)
- `cedente` (String 150)
- `valor` (Numeric 10,2)
- `tipo_pgto` (String 50)
- `status` (String 20): "Pendente", "Pago" ou "Boleto Pendente"
- `data_pagamento` (Date, Nullable)
- `os_id` (Integer, FK -> `ordens_servico.id`, Nullable)
- `filial` (String 20): default 'toledo'
- `tipo_pessoa` (String 20): default 'Juridica'
- `observacoes` (Text, Nullable)
- `is_gasto_fixo` (Boolean, Not Null): default False. Quando True, a conta e puxada automaticamente para o relatorio de Custo Operacional (Gestao de Gastos Fixos), na competencia do seu `data_vencimento`. Parcelas que compartilham o mesmo `grupo_id` sao contabilizadas uma unica vez por mes.
- `is_insumo` (Boolean, Not Null): default False. Quando True, a conta e puxada automaticamente para o relatorio de Compras de Insumos, somada no mes do seu `data_vencimento`. Diferente de `is_gasto_fixo`, aqui NAO ha deduplicacao por `grupo_id`: cada parcela de uma compra parcelada e um desembolso real e conta no seu proprio mes. As duas flags sao independentes — uma conta pode ter ambas, uma ou nenhuma.

### Tabela: `recebiveis` (Recebíveis)
- `id` (Integer, PK)
- `cliente_id` (Integer, FK -> `clientes.id`)
- `os_id` (Integer, FK -> `ordens_servico.id`, Nullable)
- `filial` (String 20): default 'toledo'
- `tipo` (String 20): boleto, cheque, etc.
- `forma_pagamento_texto` (String 100)
- `parcela_atual` (Integer)
- `total_parcelas` (Integer)
- `valor` (Numeric 10,2): Valor da parcela
- `valor_total` (Numeric 10,2): Valor total
- `numero_documento` (String 50)
- `data_vencimento` (Date)
- `descricao` (Text)
- `status` (String 20): "Pendente", "Recebido" ou "Boleto Pendente"

### Tabela: `gastos_fixos`
Custos operacionais lancados manualmente no relatorio de Gastos Fixos. O relatorio soma
estes registros com as `contas_pagar` marcadas com `is_gasto_fixo = True`.
- `id` (Integer, PK)
- `descricao` (String 255)
- `valor` (Numeric 10,2)
- `criado_em` (DateTime)

### Tabela: `cartoes_credito`
- `id` (Integer, PK)
- `nome` (String 50, Unique)
- `dia_vencimento` (Integer)
- `criado_em` (DateTime)

### Tabela: `compras_cartao`
- `id` (Integer, PK)
- `cartao_id` (Integer, FK -> `cartoes_credito.id`)
- `data_compra` (Date)
- `local_compra` (String 150)
- `colaborador` (String 100)
- `valor_total` (Numeric 10,2)
- `parcela_atual` (Integer)
- `total_parcelas` (Integer)
- `is_insumo` (Boolean, Not Null): default False. Quando True, a parcela e puxada para o relatorio de Compras de Insumos (e para a planilha de Faturamento Liquido) pelo `valor_parcela`, no mes da fatura em que e cobrada (ciclo de `cartoes_credito.dia_vencimento`; sem dia de vencimento, o mes da `data_compra`). Na compra parcelada a marcacao vale para todas as parcelas geradas.

### Tabela: `transacoes_cartao`
- `id` (Integer, PK)
- `valor_bruto` (Numeric 10,2)
- `data_transacao` (DateTime)

---

## 6. Combustíveis e Frota

### Tabela: `combustiveis`
- `id` (Integer, PK)
- `data` (Date)
- `veiculo_id` (Integer, FK -> `veiculos.id`)
- `valor_total` (Numeric 10,2)
- `pedagio` (Numeric 10,2)
- `criado_em` (DateTime)

---

## 7. Módulo de RH (Folha e Funcionários)

### Tabela: `funcionarios`
- `id` (Integer, PK)
- `nome` (String 150)
- `cpf_cnpj` (String 20)
- `pix` (String 100)
- `cep` (String 10)
- `endereco` (Text)
- `numero` (String 20)
- `contato_urgencia`, `contato_urgencia_2` (String 100)
- `data_admissao` (Date)
- `cargo` (String 100)
- `salario_base` (Numeric 10,2)
- `ativo` (Boolean): default True

### Tabela: `folha_pagamento`
- `id` (Integer, PK)
- `funcionario_id` (Integer, FK -> `funcionarios.id`)
- `data_pagamento` (Date)
- `tipo` (String 50): Vale ou Salário
- `salario_quinzena` (Numeric 10,2)
- `vale` (Numeric 10,2), `vale_obs` (Text)
- `comissao` (Numeric 10,2), `comissao_obs` (Text)
- `extra` (Numeric 10,2), `extra_obs` (Text)
- `falta` (Numeric 10,2), `falta_obs` (Text)
- `emprestimo_desconto` (Numeric 10,2): Total abatido de empréstimos ativos nesta folha
- `valor_total` (Numeric 10,2)
- `status` (String 20): Pendente ou Pago

### Tabela: `emprestimos`
Controle de adiantamentos e empréstimos cedidos a funcionários.
- `id` (Integer, PK)
- `funcionario_id` (Integer, FK -> `funcionarios.id`)
- `data` (Date)
- `valor_total` (Numeric 10,2)
- `parcelas` (Integer)
- `valor_parcela` (Numeric 10,2)
- `descricao` (String 255)
- `parcelas_pagas` (Integer): default 0
- `status` (String 50): 'Ativo' ou 'Quitado'

### Tabela: `folha_emprestimos` (Associação)
Relaciona múltiplos empréstimos que sofreram desconto em uma única folha de pagamento.
- `id` (Integer, PK)
- `folha_id` (Integer, FK -> `folha_pagamento.id`)
- `emprestimo_id` (Integer, FK -> `emprestimos.id`)
- `valor_descontado` (Numeric 10,2)

### Tabela: `comissoes_folha`
Detalhamento de comissões por OS dentro de uma folha.
- `id` (Integer, PK)
- `folha_id` (Integer, FK -> `folha_pagamento.id`)
- `os_id` (Integer, FK -> `ordens_servico.id`)
- `porcentagem` (Numeric 5,2)
- `valor_base` (Numeric 10,2)
- `valor_comissao` (Numeric 10,2)

---

## 8. Log e Auditoria

### Tabela: `logs_sistema`
Auditoria de criação/alteração/exclusão em todos os módulos.
- `id` (Integer, PK)
- `usuario_id` (Integer, FK -> `usuarios.id`)
- `tabela_afetada` (String 50)
- `registro_id` (Integer)
- `acao` (String 20): Criação, Alteração, Exclusão
- `descricao` (Text)
- `data_hora` (DateTime)
- `ip_address` (String 45)
