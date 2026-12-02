from app import create_app, db
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        try:
            # 1. Criar a nova tabela emprestimos (se não existir)
            db.session.execute(text("""
                CREATE TABLE IF NOT EXISTS emprestimos (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    funcionario_id INT,
                    data DATE,
                    valor_total NUMERIC(10, 2) NOT NULL,
                    parcelas INT NOT NULL,
                    valor_parcela NUMERIC(10, 2) NOT NULL,
                    descricao VARCHAR(255),
                    parcelas_pagas INT DEFAULT 0,
                    status VARCHAR(50) DEFAULT 'Ativo',
                    FOREIGN KEY (funcionario_id) REFERENCES funcionarios(id)
                );
            """))
            print("Tabela 'emprestimos' verificada/criada com sucesso.")

            # 2. Criar a tabela folha_emprestimos
            db.session.execute(text("""
                CREATE TABLE IF NOT EXISTS folha_emprestimos (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    folha_id INT NOT NULL,
                    emprestimo_id INT NOT NULL,
                    valor_descontado NUMERIC(10, 2) NOT NULL,
                    FOREIGN KEY (folha_id) REFERENCES folha_pagamento(id) ON DELETE CASCADE,
                    FOREIGN KEY (emprestimo_id) REFERENCES emprestimos(id)
                );
            """))
            print("Tabela 'folha_emprestimos' verificada/criada com sucesso.")

            # 3. Alterar folha_pagamento (adicionar emprestimo_desconto se faltar)
            try:
                db.session.execute(text("ALTER TABLE folha_pagamento ADD COLUMN emprestimo_desconto NUMERIC(10, 2) DEFAULT 0;"))
                print("Coluna emprestimo_desconto adicionada.")
            except Exception as e:
                print("Coluna emprestimo_desconto possivelmente já existe.")

            # 4. Remover colunas obsoletas da tentativa anterior se existirem (pode falhar se não existir)
            try:
                db.session.execute(text("ALTER TABLE folha_pagamento DROP FOREIGN KEY fk_emprestimo_folha;"))
            except Exception:
                pass
            try:
                db.session.execute(text("ALTER TABLE folha_pagamento DROP COLUMN emprestimo_id;"))
                print("Coluna emprestimo_id removida com sucesso.")
            except Exception:
                pass
            try:
                db.session.execute(text("ALTER TABLE folha_pagamento DROP COLUMN emprestimo_obs;"))
                print("Coluna emprestimo_obs removida com sucesso.")
            except Exception:
                pass

            db.session.commit()
            print("=======================================")
            print("Migração finalizada com sucesso!")
            print("=======================================")

        except Exception as e:
            db.session.rollback()
            print(f"Erro crítico ao rodar migração: {e}")

if __name__ == '__main__':
    run_migration()
