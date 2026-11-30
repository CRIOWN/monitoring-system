"""页面保存的模型配置。完整文件优先于环境变量，保存后下一次分析生效。"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Optional

from pydantic import BaseModel

from llm_client import LlmConfig, LlmError

logger = logging.getLogger(__name__)


class LlmSettingsError(Exception):
    """配置不完整，或地址、模型、超时不合法。"""


class LlmSettingsUpdate(BaseModel):
    base_url: str = ""
    model: str = ""
    timeout_seconds: float = 60
    # 空字符串表示沿用已保存或环境变量里的密钥，调用方不必每次重填。
    api_key: Optional[str] = None


def settings_path() -> Path:
    """默认写到仓库 data/llm.json。测试可用 LLM_SETTINGS_PATH 指到临时文件。"""
    configured = os.environ.get("LLM_SETTINGS_PATH", "").strip()
    if configured:
        return Path(configured)
    root = Path(__file__).resolve().parents[3]
    return root / "data" / "llm.json"


def llm_key_configured() -> bool:
    """文件或环境变量里有密钥即可，启动时用来决定要不要报警。"""
    stored = read_stored()
    if stored and str(stored.get("api_key") or "").strip():
        return True
    return bool(os.environ.get("LLM_API_KEY", "").strip())


def read_stored() -> Optional[dict]:
    """读配置文件。文件不存在返回 None；损坏时打 warning，不当成空密钥。"""
    path = settings_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        logger.warning("llm settings file unreadable path=%s err=%s", path, exc)
        return None
    if not isinstance(data, dict):
        logger.warning("llm settings file is not an object path=%s", path)
        return None
    return data


def resolve_config() -> LlmConfig:
    """分析前取配置。文件三项齐全就用文件，否则退回环境变量。"""
    stored = read_stored()
    if stored is not None:
        config = _config_from_mapping(stored)
        if config is not None:
            return config
        logger.warning("llm settings file incomplete, fallback to environment path=%s", settings_path())
    return LlmConfig.from_env()


def public_view() -> dict:
    """给页面看的字段。响应里不放密钥明文。"""
    stored = read_stored()
    config = _config_from_mapping(stored) if stored else None
    if config is not None:
        return {
            "base_url": config.base_url,
            "model": config.model,
            "timeout_seconds": config.timeout_seconds,
            "api_key_set": True,
            "source": "file",
        }
    base_url = os.environ.get("LLM_BASE_URL", "").strip()
    model = os.environ.get("LLM_MODEL", "").strip()
    key_set = bool(os.environ.get("LLM_API_KEY", "").strip())
    timeout_raw = os.environ.get("LLM_TIMEOUT_SECONDS", "60").strip() or "60"
    try:
        timeout = float(timeout_raw)
    except ValueError:
        timeout = 60.0
    source = "env" if (base_url or model or key_set) else "none"
    return {
        "base_url": base_url,
        "model": model,
        "timeout_seconds": timeout,
        "api_key_set": key_set,
        "source": source,
    }


def save_settings(update: LlmSettingsUpdate) -> dict:
    """写入文件。密钥留空时保留文件或环境变量里的旧值。"""
    base_url = update.base_url.strip()
    if not (base_url.startswith("http://") or base_url.startswith("https://")):
        raise LlmSettingsError("base_url must start with http:// or https://")
    model = update.model.strip()
    if not model:
        raise LlmSettingsError("model is required")
    try:
        timeout = float(update.timeout_seconds)
    except (TypeError, ValueError) as exc:
        raise LlmSettingsError("timeout_seconds must be a number") from exc
    if timeout < 1 or timeout > 300:
        raise LlmSettingsError("timeout_seconds must be between 1 and 300")
    api_key = (update.api_key or "").strip()
    if not api_key:
        stored = read_stored() or {}
        api_key = str(stored.get("api_key") or "").strip() or os.environ.get("LLM_API_KEY", "").strip()
    if not api_key:
        raise LlmSettingsError("api_key is required")
    payload = {
        "base_url": base_url,
        "api_key": api_key,
        "model": model,
        "timeout_seconds": timeout,
    }
    path = settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".json.tmp")
    try:
        temporary.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        if temporary.exists():
            temporary.unlink(missing_ok=True)
        raise
    return public_view()


def _config_from_mapping(data: dict) -> Optional[LlmConfig]:
    """三项都有才算一份可用配置，避免半截文件盖掉环境变量。"""
    base_url = str(data.get("base_url") or "").strip()
    model = str(data.get("model") or "").strip()
    api_key = str(data.get("api_key") or "").strip()
    if not base_url or not model or not api_key:
        return None
    try:
        timeout = float(data.get("timeout_seconds") or 60)
    except (TypeError, ValueError):
        return None
    if timeout <= 0:
        return None
    try:
        return LlmConfig(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_seconds=timeout,
        )
    except LlmError:
        return None
