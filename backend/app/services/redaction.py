"""Deterministic redaction shared by ingestion and model transports."""

import re
from typing import Dict, List, Tuple

_JWT_RE = re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{12,}\b")
_PRIVATE_KEY_RE = re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.DOTALL)

# Entity names used by the deterministic credential pass.
CREDENTIAL_ENTITIES = {
    "PASSWORD",
    "DB_URL_CREDENTIALS",
    "BEARER_TOKEN",
    "AWS_ACCESS_KEY",
    "AWS_SECRET_KEY",
    "GCP_KEY",
    "GITHUB_TOKEN",
    "SLACK_TOKEN",
    "API_KEY",
}

_DB_URL_RE = re.compile(
    r"(?i)\b(postgres(?:ql)?|mysql|mariadb|mongodb(?:\+srv)?|redis|rediss|amqp|amqps|mssql)://"
    r"[^\s:/@]+:([^\s@/]+)@"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9\-._~+/]{8,}=*")
_PASSWORD_RE = re.compile(
    # Env-var style names count: DB_PASSWORD=..., MYSQL_ROOT_PASSWORD: ...
    r"(?i)(?<![\w-])([a-z0-9_.-]*(?:pass(?:word|wd|phrase)?|pwd|secret)[a-z0-9_.-]*)\s*[:=]\s*"
    r"(\"[^\"]*\"|'[^']*'|[^\s,;]+)"
)
_AWS_ACCESS_RE = re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")
_AWS_SECRET_RE = re.compile(r"(?i)aws_?secret_?access_?key\s*[:=]\s*\S+")
_GCP_KEY_RE = re.compile(r"\bAIza[0-9A-Za-z\-_]{35}\b")
_GITHUB_TOKEN_RE = re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}\b")
_SLACK_TOKEN_RE = re.compile(r"\bxox[abprs]-[A-Za-z0-9-]{10,}\b")
_OPENAI_KEY_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{16,}\b")
_GENERIC_KEY_RE = re.compile(
    r"(?i)\b(api[_-]?key|apikey|access[_-]?token|client[_-]?secret|private[_-]?key)"
    r"\s*[:=]\s*(\"[^\"]*\"|'[^']*'|[A-Za-z0-9_\-./+=]{8,})"
)

def _credential_redactions(text: str) -> Tuple[str, List[Dict]]:
    """Redact credentials that must never reach a model, deterministically."""
    hits: List[Dict] = []

    def apply(pattern: re.Pattern, entity: str, repl) -> None:
        nonlocal text

        def _sub(match: re.Match) -> str:
            hits.append({
                "entity_type": entity,
                "start": match.start(),
                "end": match.end(),
                "score": 1.0,
            })
            return repl(match)

        text = pattern.sub(_sub, text)

    apply(_DB_URL_RE, "DB_URL_CREDENTIALS", lambda m: f"{m.group(1)}://[CREDENTIALS]@")
    apply(_BEARER_RE, "BEARER_TOKEN", lambda m: "Bearer [TOKEN]")
    apply(_PASSWORD_RE, "PASSWORD", lambda m: f"{m.group(1)}=[PASSWORD]")
    apply(_AWS_SECRET_RE, "AWS_SECRET_KEY", lambda m: "aws_secret_access_key=[AWS_SECRET]")
    apply(_AWS_ACCESS_RE, "AWS_ACCESS_KEY", lambda m: "[AWS_KEY]")
    apply(_GCP_KEY_RE, "GCP_KEY", lambda m: "[GCP_KEY]")
    apply(_GITHUB_TOKEN_RE, "GITHUB_TOKEN", lambda m: "[GITHUB_TOKEN]")
    apply(_SLACK_TOKEN_RE, "SLACK_TOKEN", lambda m: "[SLACK_TOKEN]")
    apply(_OPENAI_KEY_RE, "API_KEY", lambda m: "[API_KEY]")
    apply(_GENERIC_KEY_RE, "API_KEY", lambda m: f"{m.group(1)}=[API_KEY]")

    apply(_JWT_RE, "BEARER_TOKEN", lambda m: "[TOKEN]")
    apply(_PRIVATE_KEY_RE, "API_KEY", lambda m: "[PRIVATE_KEY]")
    return text, hits


_CONTACT_RE = re.compile(r"\b[\w.+-]+@[\w-]+\.[\w.-]+\b")
_ADDRESS_RE = re.compile(r"\b(?:\d{1,3}\.){3}\d{1,3}\b")


def redact_model_input(text: str) -> str:
    cleaned, _ = _credential_redactions(text)
    return _ADDRESS_RE.sub("[IP]", _CONTACT_RE.sub("[EMAIL]", cleaned))
