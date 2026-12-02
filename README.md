# Toledo

Sistema web de gestão de uma retífica de motores com três unidades: ordem de serviço, estoque, financeiro, folha e relatórios num só lugar.

> Cópia anonimizada de um sistema em produção numa retífica de motores: nomes, dados e endereços foram trocados; a lógica é a original.

## O problema

Cada motor que entra na retífica vira uma ordem de serviço (OS) com peças, mão de obra, descontos, comissão do mecânico e uma forma de pagamento. A OS, o estoque, os boletos e contas e a folha ficavam em lugares separados, então perguntas como "quanto entrou e saiu no mês", "quanto esta OS deu de lucro" ou "que peça está acabando" não tinham resposta rápida, e não havia registro de quem alterou cada número.

## Como funciona

```mermaid
flowchart LR
    A[Cadastro de cliente<br/>e veículo] --> B[Ordem de serviço<br/>itens do catálogo]
    B -->|finalizar| C[Baixa no estoque]
    C --> D[Fechamento da OS<br/>custos e lucro]
    D --> E[Financeiro<br/>recebíveis e contas pagas]
    E --> F[Relatórios<br/>Faturamento Líquido]
```

- O balcão cadastra cliente e veículo; antes de gravar, o servidor procura registros parecidos (`app/utils/duplicidade.py`).
- A OS é montada com peças e mão de obra do catálogo, cada item com seu desconto. O navegador mostra uma prévia; o total gravado é recalculado no servidor.
- Ao finalizar a OS, as peças saem do estoque numa única transação, sem deixar saldo negativo. A reabertura estorna a baixa na mesma transação (`app/utils/os_fluxo.py`).
- O fechamento registra custos, comissões e o lucro estimado da OS; anexos (OS, boletos, NF, relação de peças) vão para um armazenamento compatível com S3.
- Recebíveis (boleto, cheque, Pix, cartão) e contas a pagar são baixados quando o usuário marca como recebido/pago. A planilha de Faturamento Líquido calcula Entradas − Saídas mês a mês e, no detalhe do mês, lista cada lançamento que entrou na conta e o que ficou de fora, com o motivo.

## Decisões técnicas

- **Uma conta só, em um lugar só** — fechamento, custo operacional, insumos e faturamento líquido usam o mesmo módulo (`app/utils/financeiro_consolidado.py`), com toda a aritmética em `Decimal` sobre colunas `Numeric`. As funções devolvem os itens junto com os totais, e um teste confere por igualdade exata que a soma dos itens do detalhe do mês bate com cada total da planilha.
- **Migrações aditivas e repetíveis** — o sistema já estava em uso quando cada módulo chegou; cada mudança de banco é um script (`*_migration.py`) que só acrescenta colunas/tabelas, verifica o que já existe e pode rodar duas vezes sem alterar dados antigos.
- **Reabertura de OS atômica** — a reabertura devolve ao estoque exatamente o que saiu, numa única transação, com trava contra estorno duplicado; se a auditoria ou o commit falhar, nada muda (há testes para os dois casos).
- **Aviso de duplicidade validado no servidor** — confirmar "é outro registro" gera um token assinado que vale 10 minutos, só para aquele usuário e aquele conteúdo; trocar os dados depois de confirmar exige nova confirmação.
- **Regras contra contar duas vezes** — conta marcada como gasto fixo e como insumo entra uma vez só; recebível ainda não recebido aparece riscado, fora da soma. As regras estão no código e numa nota de rodapé da própria tela.
- **Segurança básica de aplicação pública** — Flask-Login com níveis de acesso e permissões por módulo, CSRF em todos os formulários (Flask-WTF), limite de requisições (Flask-Limiter), cookies `HttpOnly`/`Secure`/`SameSite=Strict` em produção e cabeçalhos de segurança em todas as respostas.

## Stack

- Python, Flask (9 blueprints: `auth`, `os`, `admin`, `financeiro`, `clientes`, `produtos`, `combustiveis`, `rh`, `relatorios`)
- SQLAlchemy 2 (Flask-SQLAlchemy); MySQL (PyMySQL) em produção, SQLite no desenvolvimento e nos testes
- Jinja + Bootstrap 5, jQuery + DataTables
- Flask-Login, Flask-WTF (CSRF), Flask-Limiter
- boto3 para armazenamento compatível com S3; consulta de endereço pelo CEP (ViaCEP) no navegador
- unittest (roda também com pytest)

## Como rodar

Precisa de Python 3 (testado com 3.14). Sem banco externo, roda inteiro com SQLite; só o upload/download de anexos depende de um bucket S3 configurado.

```bash
python -m venv .venv
.venv/Scripts/activate        # Windows (no Linux/macOS: source .venv/bin/activate)
pip install -r requirements.txt
cp .env.example .env          # edite SECRET_KEY; DATABASE_URL já aponta para SQLite
python setup_db.py            # APAGA e recria as tabelas, cria papéis, módulos e o admin
python run.py                 # http://localhost:5000 (porta em PORTA)
```

O `setup_db.py` cria o usuário `admin@exemplo.invalid` com a senha de `SEED_ADMIN_PASSWORD` (ou gera uma e imprime no console) e obriga a troca no primeiro acesso. Ele se recusa a rodar com `FLASK_ENV=production`.

Variáveis lidas pelo código (ver `.env.example`): `SECRET_KEY`/`FLASK_SECRET_KEY`, `DATABASE_URL`/`SQLALCHEMY_DATABASE_URI`, `FLASK_ENV`, `SEED_ADMIN_PASSWORD`, `PORTA`, `AWS_ENDPOINT_URL`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`, `AWS_REGION`, `AWS_BUCKET_NAME`.

## Testes

```bash
python -m unittest discover -s tests -v
# ou
python -m pytest tests
```

Cada teste sobe a aplicação com SQLite em memória, sem rede e sem `.env`. Cobrem: Faturamento Líquido (entradas, saídas, competência, regras de exclusão e a conferência de que os itens do detalhe somam os totais), relatórios de fechamento, gastos fixos e insumos, reabertura de OS e estoque, cadastro pendente na abertura de OS, aviso de duplicidade, precificação do catálogo e migração repetível, cartões e insumos, recebíveis, folha mensal e resumo, filtros de estoque, busca de clientes e dashboard.

## Estrutura

```
app/
  __init__.py          fábrica da aplicação, blueprints, CSRF, limiter, cabeçalhos
  models.py            modelos SQLAlchemy
  routes/              um blueprint por módulo
  utils/               regras de negócio (financeiro_consolidado, os_fluxo, duplicidade, folha_mensal, precificacao, s3_helper)
  templates/           telas Jinja por módulo
  static/              JS das telas e logotipos de exemplo
tests/                 testes unittest com SQLite em memória
*_migration.py         migrações aditivas e repetíveis
setup_db.py            criação do banco de desenvolvimento
DATABASE_SCHEMA.md     descrição das tabelas
config.py, run.py
```

---

Código publicado para avaliação técnica. Sem licença de uso. Portfólio: https://matheusggl.pages.dev
