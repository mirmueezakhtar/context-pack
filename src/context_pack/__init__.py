"""See and control what goes into an LLM's context window."""
from .pack import build, rank, strip_comments
from .scan import File, scan
from .tokens import estimate

__version__ = "1.0.0"
__all__ = ["File", "build", "estimate", "rank", "scan", "strip_comments"]
