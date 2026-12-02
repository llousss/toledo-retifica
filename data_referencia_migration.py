from app import create_app, db
from app.models import OrdensServico, FechamentoOS
from sqlalchemy import text

app = create_app()

def run_migration():
    with app.app_context():
        print("Iniciando migração de Data de Referência Financeira...")
        
        # 1. Adicionar coluna na tabela fechamento_os se não existir
        with db.engine.connect() as conn:
            print("Verificando coluna na tabela 'fechamento_os'...")
            
            try:
                conn.execute(text("ALTER TABLE fechamento_os ADD COLUMN data_referencia DATE NULL"))
                print("Coluna 'data_referencia' adicionada com sucesso.")
            except Exception as e:
                if 'Duplicate column name' in str(e) or 'already exists' in str(e) or 'OperationalError' in str(e):
                    print("Coluna 'data_referencia' já existe.")
                else:
                    print(f"Aviso ao adicionar data_referencia: {e}")
            conn.commit()
            
        # 2. Migrar dados antigos (OS já finalizadas)
        print("Preenchendo datas de referência antigas baseado na OS original...")
        fechamentos = FechamentoOS.query.filter(FechamentoOS.data_referencia == None).all()
        atualizados = 0
        
        for f in fechamentos:
            os = f.ordem  # relationship backref
            if os:
                # O fallback será data_saida_veiculo ou data_emissao.
                data_base = os.data_saida_veiculo or os.data_emissao.date()
                f.data_referencia = data_base
                atualizados += 1
                
        if atualizados > 0:
            db.session.commit()
            print(f"Sucesso! {atualizados} registros atualizados com data_referencia.")
        else:
            print("Nenhum registro precisou ser atualizado.")
            
        print("Migração concluída com sucesso!")

if __name__ == '__main__':
    run_migration()
