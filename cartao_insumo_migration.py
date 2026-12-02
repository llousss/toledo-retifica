"""Migração aditiva e repetível: compras_cartao.is_insumo. Executar com backup validado."""
from sqlalchemy import inspect, text
from app import create_app, db


def run_migration():
    """Requer app_context; só adiciona a coluna, sem alterar lançamentos existentes."""
    dialect = db.engine.dialect.name
    if dialect not in ('sqlite', 'mysql'):
        raise RuntimeError(f'Banco não suportado: {dialect}')
    tabela = 'compras_cartao'
    if not inspect(db.engine).has_table(tabela):
        raise RuntimeError(f'Tabela obrigatória ausente: {tabela}')
    try:
        existentes = {c['name'] for c in inspect(db.engine).get_columns(tabela)}
        if 'is_insumo' not in existentes:
            db.session.execute(text(f'ALTER TABLE {tabela} ADD COLUMN is_insumo BOOLEAN NOT NULL DEFAULT 0'))
            db.session.commit()
            print(f'Adicionada: {tabela}.is_insumo')
        else:
            print(f'{tabela}.is_insumo já existe. Nenhuma alteração necessária.')
        print('Migração concluída. Compras existentes ficam como não-insumo (is_insumo = 0).')
    except Exception:
        db.session.rollback()
        print('Migração interrompida. Corrija o erro antes de repetir.')
        raise


if __name__ == '__main__':
    app = create_app()
    with app.app_context():
        run_migration()
