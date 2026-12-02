"""
Shared utility functions for LLM and embedding configuration
"""
from typing import Optional

import httpx
from sqlalchemy.orm import Session
from . import models_settings
from .core import get_logger, get_settings

logger = get_logger(__name__)


def get_saved_llm_model(db: Session) -> Optional[str]:
    """
    Return the language model chosen on the Admin page (setting ``llm_model``).

    Args:
        db: Database session

    Returns:
        The saved model name, or None if none is saved
    """
    setting = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "llm_model"
    ).first()
    if setting and setting.value and setting.value.strip():
        return setting.value.strip()
    return None


async def get_available_models(llm_endpoint: str, api_key: str, ignore_tls: bool = False) -> list[str]:
    """
    Query the LLM endpoint's /v1/models for the models it serves.

    Args:
        llm_endpoint: Base URL of the OpenAI-compatible endpoint, with or without /v1
        api_key: API key for the endpoint
        ignore_tls: Skip TLS verification

    Returns:
        Model IDs in the order the endpoint lists them, or [] if the call fails
    """
    try:
        base_url = llm_endpoint.rstrip('/').removesuffix('/v1')

        async with httpx.AsyncClient(timeout=10.0, verify=not ignore_tls) as client:
            response = await client.get(
                f"{base_url}/v1/models",
                headers={
                    "Authorization": f"Bearer {api_key}",
                    "Content-Type": "application/json"
                }
            )

            if response.status_code == 200:
                result = response.json()
                if "data" in result:
                    return [model["id"] for model in result["data"]]
            return []
    except Exception as e:
        logger.error(f"Error fetching models: {e}")
        return []


def choose_llm_model(
    requested: Optional[str],
    saved: Optional[str],
    env_default: Optional[str],
    available: list[str],
) -> tuple[Optional[str], str]:
    """
    Pick the language model to use, in order of precedence.

    Order: the model the request names, then the model saved on the Admin page,
    then the LLM_MODEL environment variable, then the first model the endpoint lists.

    Args:
        requested: Model named in the request, if any
        saved: Model saved on the Admin page (setting ``llm_model``), if any
        env_default: LLM_MODEL from the environment, if any
        available: Models the endpoint lists, in its order

    Returns:
        Tuple of (model, source), where source is "request", "admin setting",
        "LLM_MODEL" or "first listed"; model is None (source "none") if nothing applies
    """
    for model, source in (
        (requested, "request"),
        (saved, "admin setting"),
        (env_default, "LLM_MODEL"),
    ):
        if model and model.strip():
            return model.strip(), source
    if available:
        return available[0], "first listed"
    return None, "none"


async def resolve_llm_model(
    db: Session,
    llm_endpoint: str,
    api_key: str,
    ignore_tls: bool = False,
    requested: Optional[str] = None,
) -> Optional[str]:
    """
    Resolve the language model for an AI feature and log which source won.

    The endpoint's model list is fetched only when no request, Admin or
    LLM_MODEL choice exists.

    Args:
        db: Database session
        llm_endpoint: Base URL of the OpenAI-compatible endpoint
        api_key: API key for the endpoint
        ignore_tls: Skip TLS verification
        requested: Model named in the request, if any

    Returns:
        The model to use, or None if none is configured and the endpoint lists none
    """
    saved = get_saved_llm_model(db)
    env_default = get_settings().LLM_MODEL
    available: list[str] = []
    if not any(m and m.strip() for m in (requested, saved, env_default)):
        available = await get_available_models(llm_endpoint, api_key, ignore_tls)

    model, source = choose_llm_model(requested, saved, env_default, available)
    if model:
        logger.info(f"Using model {model} (source: {source})")
    else:
        logger.warning("No language model configured and the endpoint lists none")
    return model


def get_llm_config(db: Session):
    """
    Retrieve LLM configuration from settings
    
    Args:
        db: Database session
        
    Returns:
        Tuple of (endpoint, api_key, ignore_tls) or (None, None, False) if not configured
    """
    endpoint = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "llm_endpoint"
    ).first()
    api_key = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "llm_api_key"
    ).first()
    ignore_tls = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "ignore_tls_verification"
    ).first()
    
    ignore_tls_val = ignore_tls.value.lower() == "true" if ignore_tls else False
    
    if not endpoint or not api_key:
        return None, None, ignore_tls_val
    
    return endpoint.value, api_key.value, ignore_tls_val


def get_embedding_config(db: Session):
    """
    Retrieve embedding API configuration from settings
    
    Args:
        db: Database session
        
    Returns:
        Tuple of (endpoint, api_key, model_name, ignore_tls) or (None, None, None, False) if not configured
    """
    endpoint = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "embedding_endpoint"
    ).first()
    api_key = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "embedding_api_key"
    ).first()
    model = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "embedding_model"
    ).first()
    ignore_tls = db.query(models_settings.SystemSetting).filter(
        models_settings.SystemSetting.key == "ignore_tls_verification"
    ).first()
    
    ignore_tls_val = ignore_tls.value.lower() == "true" if ignore_tls else False
    
    if not endpoint or not api_key:
        return None, None, None, ignore_tls_val
    
    # Model is optional, default to text-embedding-ada-002
    model_name = model.value if model else "text-embedding-ada-002"
    
    return endpoint.value, api_key.value, model_name, ignore_tls_val
