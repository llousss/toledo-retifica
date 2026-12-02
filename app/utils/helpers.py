from app.models import LogSistema, db
from flask_login import current_user
from flask import request
from datetime import datetime
import pytz

def registrar_log(tabela, registro_id, acao, descricao):
    # Define o fuso horário de Brasília
    fuso_br = pytz.timezone('America/Sao_Paulo')
    # Captura a data/hora atual já convertida para o horário de Brasília
    # .replace(tzinfo=None) é usado para evitar conflitos de fuso horário no MySQL
    agora_br = datetime.now(fuso_br).replace(tzinfo=None)

    # getattr evita erro se não houver usuário logado (ex: no setup)
    user_id = getattr(current_user, 'id', None)
    
    novo_log = LogSistema(
        usuario_id=user_id,
        tabela_afetada=tabela,
        registro_id=registro_id,
        acao=acao,
        descricao=descricao,
        data_hora=agora_br, # Define explicitamente a hora local de Brasília
        ip_address=request.remote_addr if request else None
    )
    db.session.add(novo_log)
    try:
        db.session.commit()
    except Exception:
        db.session.rollback()

def limpar_moeda_segura(valor):
    """Converte string de moeda de forma segura para float."""
    if not valor:
        return 0.0
    
    try:
        if isinstance(valor, (int, float)):
            return float(valor)
            
        v_str = str(valor).replace('R$', '').replace(' ', '').strip()
        
        # Padrão Brasileiro: 1.234,56
        if ',' in v_str and '.' in v_str:
            v_str = v_str.replace('.', '').replace(',', '.')
        # Só tem vírgula: 1234,56
        elif ',' in v_str:
            v_str = v_str.replace(',', '.')
            
        return float(v_str)
    except ValueError:
        return 0.0

def int_seguro(valor, default=None):
    """
    Converte um valor para inteiro de forma segura, evitando que o 
    servidor quebre (Erro 500) se receber letras ao invés de números.
    """
    if valor is None:
        return default
    try:
        return int(str(valor).strip())
    except (ValueError, TypeError):
        return default