from app import create_app, db
from app.models import Modulo
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        print("Iniciando migração do Módulo de Feedback de Clientes...")
        
        # 1. Adicionar colunas na tabela Clientes se não existirem
        with db.engine.connect() as conn:
            print("Verificando colunas na tabela 'clientes'...")
            
            # Tentar adicionar data_ultimo_contato
            try:
                conn.execute(text("ALTER TABLE clientes ADD COLUMN data_ultimo_contato DATE NULL"))
                print("Coluna 'data_ultimo_contato' adicionada com sucesso.")
            except Exception as e:
                if 'Duplicate column name' in str(e) or 'already exists' in str(e) or 'OperationalError' in str(e):
                    print("Coluna 'data_ultimo_contato' já existe.")
                else:
                    print(f"Aviso ao adicionar data_ultimo_contato: {e}")
                    
            # Tentar adicionar quantidade_contatos_sem_os
            try:
                conn.execute(text("ALTER TABLE clientes ADD COLUMN quantidade_contatos_sem_os INTEGER DEFAULT 0"))
                print("Coluna 'quantidade_contatos_sem_os' adicionada com sucesso.")
            except Exception as e:
                if 'Duplicate column name' in str(e) or 'already exists' in str(e) or 'OperationalError' in str(e):
                    print("Coluna 'quantidade_contatos_sem_os' já existe.")
                else:
                    print(f"Aviso ao adicionar quantidade_contatos_sem_os: {e}")
            conn.commit()
                    
        # 2. Inserir o novo módulo na tabela Modulo
        print("Verificando se o módulo 'feedback_clientes' existe...")
        modulo_feedback = Modulo.query.filter_by(chave='feedback_clientes').first()
        
        if not modulo_feedback:
            modulo_feedback = Modulo(nome='Feedback de Clientes', chave='feedback_clientes')
            db.session.add(modulo_feedback)
            db.session.commit()
            print("Módulo 'Feedback de Clientes' criado e registrado com sucesso!")
        else:
            print("Módulo 'Feedback de Clientes' já existe.")
            
        print("Migração concluída com sucesso! Atualização completa.")

if __name__ == '__main__':
    run_migration()
