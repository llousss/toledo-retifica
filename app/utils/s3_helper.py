import os
import boto3
from botocore.exceptions import ClientError
from botocore.client import Config
import mimetypes

def get_s3_client():
    """Retorna o cliente do Boto3 configurado para o Cloudflare R2 (ou AWS S3)"""
    return boto3.client(
        's3',
        endpoint_url=os.environ.get('AWS_ENDPOINT_URL'),
        aws_access_key_id=os.environ.get('AWS_ACCESS_KEY_ID'),
        aws_secret_access_key=os.environ.get('AWS_SECRET_ACCESS_KEY'),
        region_name=os.environ.get('AWS_REGION', 'auto'),
        config=Config(signature_version='s3v4')
    )

def upload_file_to_s3(file_obj, filename):
    """Faz o upload de um arquivo diretamente para o S3/R2"""
    bucket_name = os.environ.get('AWS_BUCKET_NAME')
    s3_client = get_s3_client()
    
    content_type = mimetypes.guess_type(filename)[0] or 'application/octet-stream'
    
    try:
        s3_client.upload_fileobj(
            file_obj,
            bucket_name,
            filename,
            ExtraArgs={'ContentType': content_type}
        )
        return filename
    except ClientError as e:
        print(f"Erro ao fazer upload no S3: {e}")
        raise e

def generate_presigned_url(filename, expiration=3600):
    """Gera um link seguro e temporário para o download do arquivo"""
    bucket_name = os.environ.get('AWS_BUCKET_NAME')
    s3_client = get_s3_client()
    
    try:
        response = s3_client.generate_presigned_url('get_object',
                                                    Params={'Bucket': bucket_name,
                                                            'Key': filename},
                                                    ExpiresIn=expiration)
        return response
    except ClientError as e:
        print(f"Erro ao gerar URL do S3: {e}")
        return None

def delete_file_from_s3(filename):
    """Remove o arquivo do Cloud Storage"""
    bucket_name = os.environ.get('AWS_BUCKET_NAME')
    s3_client = get_s3_client()
    
    try:
        s3_client.delete_object(Bucket=bucket_name, Key=filename)
        return True
    except ClientError as e:
        print(f"Erro ao excluir do S3: {e}")
        return False

def download_file_bytes_from_s3(filename):
    """Baixa o arquivo do S3 para a memória e retorna os bytes."""
    bucket_name = os.environ.get('AWS_BUCKET_NAME')
    s3_client = get_s3_client()
    try:
        response = s3_client.get_object(Bucket=bucket_name, Key=filename)
        return response['Body'].read()
    except ClientError as e:
        print(f"Erro ao baixar do S3: {e}")
        return None
