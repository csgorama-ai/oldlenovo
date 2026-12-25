"""IT/tech relevance filter for LinkedIn hiring posts (NVIDIA first, DeepSeek fallback)."""

from __future__ import annotations

import re
import sys
from pathlib import Path
from typing import Callable, Optional

# .../Claudes/Linkedin_List_i_n_Google_Search/shared/ai_relevance.py
# parents[0]=shared, [1]=project, [2]=Claudes
CLAUDES_ROOT = Path(__file__).resolve().parents[2]
if str(CLAUDES_ROOT) not in sys.path:
    sys.path.insert(0, str(CLAUDES_ROOT))

from nvidia_llm import nvidia_chat  # noqa: E402

SYSTEM_PROMPT = (
    "You classify LinkedIn hiring posts for a software / IT professional "
    "(program manager, project manager, delivery manager, tech director, "
    "engineering manager, software engineer, product/tech ops, etc.).\n"
    "Accept roles in IT, software, technology, SaaS, digital product, cloud, "
    "cybersecurity, data, or tech-company operations/management.\n"
    "Reject non-IT domains even when the title says Director/Manager — "
    "examples: hospitality, hotels, spa/wellness, restaurants, sports media, "
    "fashion, retail store ops, construction trades, healthcare clinical, "
    "education teaching, pure creative/agency art direction outside tech.\n"
    "Reject a role that requires US citizenship, a US green card, or GC-EAD. "
    "The applicant is in India and is not eligible for those roles.\n"
    "Reply with exactly one line starting with YES: or NO: then a short reason."
)

# Checked before the AI call, on the full title and snippet.
_INELIGIBLE_RE = re.compile(
    r"(?:"
    r"u\.?s\.?\s*citizens?"
    r"|us\s*citizenship"
    r"|green\s*cards?"
    r"|gc\s*-?\s*ead"
    r"|usc\s*/\s*gc"
    r"|usc\s+gc"
    r"|only\s+usc\b"
    r"|citizenship\s+required"
    r"|requires\s+(?:u\.?s\.?\s+)?citizenship"
    r")",
    re.I,
)


def ineligible_reason(title: str, snippet: str) -> str:
    """Local check, with no DeepSeek or other AI call.

    The presence of "green card" anywhere in the job post is enough to reject.
    The word SAP anywhere in the job post is enough to reject.
    """
    text = f"{title or ''}\n{snippet or ''}"
    if re.search(r"green[\s-]*cards?", text, re.I):
        return "not eligible: green card is mentioned"
    if re.search(r"\bSAP\b", text, re.I):
        return "not eligible: SAP is mentioned"
    if _INELIGIBLE_RE.search(text):
        return "not eligible: requires US citizenship, a green card, or GC-EAD"
    return ""

_DECISION_RE = re.compile(r"^\s*(YES|NO)\b", re.I)


def classify_it_relevance(
    title: str,
    snippet: str,
    *,
    log_fn: Optional[Callable[[str], None]] = print,
) -> tuple[bool, str]:
    """Return (is_relevant, reason). A green-card or SAP mention is rejected locally, with no AI call.

    Otherwise uses NVIDIA NIM first; DeepSeek on failure.
    """
    title = (title or "").strip()
    snippet = (snippet or "").strip()
    blocked = ineligible_reason(title, snippet)
    if blocked:
        if log_fn:
            log_fn(f"    relevance: NO — {blocked} (no AI check)")
        return False, blocked
    if len(snippet) > 800:
        snippet = snippet[:797] + "..."

    user_prompt = (
        f"TITLE: {title or '(none)'}\n"
        f"SNIPPET: {snippet or '(none)'}\n\n"
        "Is this an IT/tech-relevant hiring post that does not require US citizenship or a green card? Reply YES: or NO: only."
    )

    try:
        text, key_id = nvidia_chat(
            user_prompt,
            system_prompt=SYSTEM_PROMPT,
            max_tokens=60,
            temperature=0.1,
            log_fn=log_fn,
            max_attempts=4,
            timeout_seconds=45,
            # Current NIM chat model; DeepSeek is used if NVIDIA fails.
            model="nvidia/nemotron-3.5-bolt-e4b",
        )
    except Exception as exc:  # noqa: BLE001
        reason = f"AI check failed ({type(exc).__name__}: {exc})"
        if log_fn:
            log_fn(f"    relevance error: {reason}")
        # Fail closed: do not send until we can classify.
        return False, reason

    match = _DECISION_RE.search(text or "")
    if not match:
        reason = f"unparsed AI reply via {key_id}: {(text or '')[:120]}"
        if log_fn:
            log_fn(f"    relevance: NO ({reason})")
        return False, reason

    yes = match.group(1).upper() == "YES"
    detail = (text or "").strip()
    if ":" in detail:
        detail = detail.split(":", 1)[1].strip() or detail
    reason = f"{detail} [{key_id}]"
    if log_fn:
        log_fn(f"    relevance: {'YES' if yes else 'NO'} — {reason}")
    return yes, reason
