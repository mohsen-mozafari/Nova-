"""Typed operational errors and structured logging helpers for NOVA."""
from __future__ import annotations
from dataclasses import dataclass
import json, logging

class NovaError(RuntimeError):
    code = "NOVA_ERROR"
    retryable = False
    fail_closed = True

class DataUnavailable(NovaError):
    code="DATA_UNAVAILABLE"; retryable=True
class DataStale(NovaError):
    code="DATA_STALE"
class DataCorrupt(NovaError):
    code="DATA_CORRUPT"
class ProviderRateLimited(NovaError):
    code="PROVIDER_RATE_LIMITED"; retryable=True
class ProviderTimeout(NovaError):
    code="PROVIDER_TIMEOUT"; retryable=True
class CalendarUnknown(NovaError):
    code="CALENDAR_UNKNOWN"
class ModelUnavailable(NovaError):
    code="MODEL_UNAVAILABLE"
class ModelUncalibrated(NovaError):
    code="MODEL_UNCALIBRATED"
class ExecutionUnknown(NovaError):
    code="EXECUTION_UNKNOWN"

@dataclass(frozen=True)
class ErrorEvent:
    code: str
    message: str
    retryable: bool = False
    fail_closed: bool = True
    context: dict | None = None
    def as_dict(self):
        return {"code":self.code,"message":self.message,"retryable":self.retryable,"fail_closed":self.fail_closed,"context":self.context or {}}

def error_event(exc: Exception, **context):
    return ErrorEvent(getattr(exc,"code","NOVA_ERROR"), str(exc), bool(getattr(exc,"retryable",False)), bool(getattr(exc,"fail_closed",True)), context)

def log_event(logger: logging.Logger, event: str, level=logging.INFO, **context):
    logger.log(level, json.dumps({"event":event, **context}, ensure_ascii=False, sort_keys=True, default=str))
