"""Adiciona custo e percentual sem modificar preços ou registros existentes.

Executar no ambiente da aplicação: python catalogo_precificacao_migration.py
Compatível com SQLite e MySQL; pode ser executado novamente.
"""
from sqlalchemy import inspect, text
from app import create_app, db


def migrar_precificacao():
    try:
        conexao = db.session.connection()
        inspetor = inspect(conexao)
        if not inspetor.has_table('produtos_servicos'):
            raise RuntimeError('Tabela produtos_servicos não encontrada; confira o banco configurado.')
        colunas = {coluna['name'] for coluna in inspetor.get_columns('produtos_servicos')}
        for nome, tipo in [('valor_custo', 'NUMERIC(10, 2)'), ('percentual_venda', 'NUMERIC(7, 2)')]:
            if nome not in colunas:
                db.session.execute(text(f'ALTER TABLE produtos_servicos ADD COLUMN {nome} {tipo} NULL'))
                print(f'Coluna {nome} adicionada.')
            else:
                print(f'Coluna {nome} já existe.')
        db.session.commit()
        print('Migração concluída. Preços de venda existentes preservados.')
    except Exception:
        db.session.rollback()
        raise


if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        migrar_precificacao()
