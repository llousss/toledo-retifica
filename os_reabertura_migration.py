"""Migração aditiva e repetível. Executar com a aplicação parada e backup validado."""
from sqlalchemy import inspect, text
from app import create_app, db


def run_migration():
    """Requer app_context; nunca recria tabelas nem altera saldos/status antigos."""
    dialect = db.engine.dialect.name
    if dialect not in ('sqlite', 'mysql'):
        raise RuntimeError(f'Banco não suportado: {dialect}')
    for tabela in ('ordens_servico', 'movimentacoes_estoque'):
        if not inspect(db.engine).has_table(tabela):
            raise RuntimeError(f'Tabela obrigatória ausente: {tabela}')
    try:
        colunas = {
            'ordens_servico': {
                'data_finalizacao_anterior': 'DATE NULL',
                'reaberta_em': 'DATETIME NULL',
                'estoque_controlado': 'BOOLEAN NOT NULL DEFAULT 0',
            },
            'movimentacoes_estoque': {
                'os_id': ('INTEGER NULL REFERENCES ordens_servico(id)' if dialect == 'sqlite' else 'INTEGER NULL'),
                'estorno_de_id': ('INTEGER NULL REFERENCES movimentacoes_estoque(id)' if dialect == 'sqlite' else 'INTEGER NULL'),
            },
        }
        for tabela, campos in colunas.items():
            existentes = {c['name'] for c in inspect(db.engine).get_columns(tabela)}
            for nome, ddl in campos.items():
                if nome not in existentes:
                    db.session.execute(text(f'ALTER TABLE {tabela} ADD COLUMN {nome} {ddl}'))
                    db.session.commit()
                    print(f'Adicionada: {tabela}.{nome}')
        tabela = 'movimentacoes_estoque'
        if dialect == 'mysql':
            fks = inspect(db.engine).get_foreign_keys(tabela)
            for coluna, destino, nome in (
                ('os_id', 'ordens_servico', 'fk_mov_os_reabertura'),
                ('estorno_de_id', tabela, 'fk_mov_estorno_reabertura'),
            ):
                if not any(f['constrained_columns'] == [coluna] and f['referred_table'] == destino for f in fks):
                    db.session.execute(text(f'ALTER TABLE {tabela} ADD CONSTRAINT {nome} '
                                            f'FOREIGN KEY ({coluna}) REFERENCES {destino}(id)'))
                    db.session.commit()
        indexes = inspect(db.engine).get_indexes(tabela)
        uniques = inspect(db.engine).get_unique_constraints(tabela)
        if not any(i['column_names'] == ['os_id'] for i in indexes):
            db.session.execute(text('CREATE INDEX ix_movimentacoes_estoque_os_id ON movimentacoes_estoque (os_id)'))
            db.session.commit()
        if not any(i['column_names'] == ['estorno_de_id'] and i.get('unique', True)
                   for i in indexes + uniques):
            db.session.execute(text('CREATE UNIQUE INDEX uq_mov_estorno_reabertura ON movimentacoes_estoque (estorno_de_id)'))
            db.session.commit()
        print('Migração concluída. Saldos, status e datas existentes foram preservados.')
    except Exception:
        db.session.rollback()
        # MySQL confirma DDL implicitamente. Uma repetição retoma etapas faltantes.
        print('Migração interrompida. Mantenha a aplicação parada e corrija o erro antes de repetir.')
        raise


if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        run_migration()
