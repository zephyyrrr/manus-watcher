"""Classify blocked/waiting messages. Pure functions, no I/O, easy to test."""
from __future__ import annotations

import hashlib
import re


CREDENTIAL_PATTERNS = [
    re.compile(r"\bPAT\b", re.IGNORECASE),
    re.compile(r"\b(personal access token|access token|api key|api-key|api_key)\b", re.IGNORECASE),
    re.compile(r"\bpassword\b", re.IGNORECASE),
    re.compile(r"\boauth\b", re.IGNORECASE),
    re.compile(r"\b2fa\b|\btwo[- ]factor\b|\botp\b", re.IGNORECASE),
    re.compile(r"\b(aws|stripe)\s+(access\s+)?(key|token|secret)\b", re.IGNORECASE),
    re.compile(r"\b(token|secret|credential)s?\b", re.IGNORECASE),
    re.compile(r"\b(log[- ]?in|sign[- ]?in)\b", re.IGNORECASE),
    re.compile(r"\bgithub_token\b", re.IGNORECASE),
]

BLOCKED_PATTERNS = [
    re.compile(r"\bI'?m blocked\b", re.IGNORECASE),
    re.compile(r"please (send|provide|paste|share|give)[^.\n]{0,40}(PAT|token|credentials?|key|api key|secret)", re.IGNORECASE),
    re.compile(r"no (token|pat|key|credentials?)\s+(is|are)\s+available", re.IGNORECASE),
    re.compile(r"waiting for (your|user) (input|reply|response|answer|confirmation)", re.IGNORECASE),
    re.compile(r"continue (working )?(after|once|when) (your|i receive your) reply", re.IGNORECASE),
    re.compile(r"cannot (continue|proceed) without", re.IGNORECASE),
    re.compile(r"authenticated (URL|clone url|endpoint)", re.IGNORECASE),
    re.compile(r"requires? (your|user) (input|response|confirmation|approval)", re.IGNORECASE),
    re.compile(r"need (the )?(PAT|token|credentials?)", re.IGNORECASE),
    re.compile(r"prompting for (github |)credentials", re.IGNORECASE),
]


def looks_blocked(message: str) -> tuple[bool, str | None]:
    """Return (is_blocked, matched_pattern) for a running-task assistant message."""
    if not message or not message.strip():
        return False, None
    for pattern in BLOCKED_PATTERNS:
        m = pattern.search(message)
        if m:
            return True, m.group(0)
    return False, None


def is_credential_request(message: str) -> tuple[bool, str | None]:
    """Return (is_credential, matched_pattern). Err toward credential on ambiguity."""
    if not message or not message.strip():
        # Empty messages default to credential (safest: never auto-reply with content-drafting)
        return True, "empty-message-defaults-credential"
    for pattern in CREDENTIAL_PATTERNS:
        m = pattern.search(message)
        if m:
            return True, m.group(0)
    return False, None


def message_hash(task_id: str, message: str) -> str:
    key = f"{task_id}:{(message or '')[:500]}"
    return hashlib.sha256(key.encode("utf-8")).hexdigest()[:16]


def detect_credential_name(message: str) -> str | None:
    """Best-effort identifier of WHICH credential is being requested.

    Used to look up in credentials.json. Returns a logical name like 'github_pat' or None.
    """
    msg = (message or "").lower()
    if not msg.strip():
        return None
    # Specific before generic
    if "github" in msg and ("pat" in msg or "token" in msg or "credentials" in msg):
        return "github_pat"
    if "github_token" in msg:
        return "github_pat"
    if "anthropic" in msg and ("key" in msg or "token" in msg):
        return "anthropic_api_key"
    if "openai" in msg and ("key" in msg or "token" in msg):
        return "openai_api_key"
    if "manus_api_key" in msg:
        return "manus_api_key"
    # Generic "PAT" without context usually means github
    if re.search(r"\bPAT\b", message):
        return "github_pat"
    return None
