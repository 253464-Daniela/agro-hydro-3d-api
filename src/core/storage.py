"""Cliente S3/MinIO para almacenamiento privado de rasters COG y reportes."""

import boto3
from botocore.exceptions import ClientError

from src.core.config import get_settings

settings = get_settings()


def get_s3_client():
    return boto3.client(
        "s3",
        endpoint_url=settings.MINIO_ENDPOINT,
        aws_access_key_id=settings.MINIO_ROOT_USER,
        aws_secret_access_key=settings.MINIO_ROOT_PASSWORD,
        region_name="us-east-1",
    )


def ensure_bucket(bucket_name: str) -> None:
    client = get_s3_client()
    try:
        client.head_bucket(Bucket=bucket_name)
    except ClientError:
        client.create_bucket(Bucket=bucket_name)


def upload_bytes(bucket_name: str, object_key: str, data: bytes, content_type: str) -> str:
    """Sube bytes a MinIO y devuelve la URI s3://bucket/key."""
    ensure_bucket(bucket_name)
    client = get_s3_client()
    client.put_object(
        Bucket=bucket_name,
        Key=object_key,
        Body=data,
        ContentType=content_type,
    )
    return f"s3://{bucket_name}/{object_key}"
