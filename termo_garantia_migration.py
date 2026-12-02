from app import create_app, db
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        try:
            db.session.execute(text("""
                CREATE TABLE IF NOT EXISTS termos_garantia (
                    id INT AUTO_INCREMENT PRIMARY KEY,
                    os_id INT NOT NULL UNIQUE,
                    cliente_nome VARCHAR(150),
                    cliente_documento VARCHAR(20),
                    cliente_telefone VARCHAR(20),
                    cliente_endereco VARCHAR(255),
                    veiculo_motor VARCHAR(200),
                    veiculo_placa VARCHAR(10),
                    km_atual INT,
                    data_emissao DATE,
                    data_saida DATE,
                    responsavel_nome VARCHAR(100),
                    descricao_cobertura TEXT NOT NULL,
                    prazo_garantia VARCHAR(100) NOT NULL,
                    data_inicio DATE NOT NULL,
                    data_termino DATE NOT NULL,
                    condicoes TEXT,
                    exclusoes TEXT,
                    observacoes TEXT,
                    emissor_nome VARCHAR(100) NOT NULL,
                    emissor_cargo VARCHAR(100),
                    criado_em DATETIME,
                    atualizado_em DATETIME,
                    FOREIGN KEY (os_id) REFERENCES ordens_servico(id)
                );
            """))
            print("Tabela 'termos_garantia' verificada/criada com sucesso.")

            db.session.commit()
            print("=======================================")
            print("Migração finalizada com sucesso!")
            print("=======================================")

        except Exception as e:
            db.session.rollback()
            print(f"Erro crítico ao rodar migração: {e}")

if __name__ == '__main__':
    run_migration()
