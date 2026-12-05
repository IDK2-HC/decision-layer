"""Request identity inherited by async execution jobs, never a process-global role."""
from contextvars import ContextVar
from ..core.models import CallerInfo

METHOD_CALLER: ContextVar[CallerInfo | None] = ContextVar('method_caller', default=None)
