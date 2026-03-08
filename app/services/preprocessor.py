import hashlib
import re
from collections import Counter

from app.schemas import MemoryCard, SessionContext

ERROR_PATTERNS = {
    "dependency": r"(module not found|cannot find module|no module named|missing dependency)",
    "permission": r"(permission denied|not permitted|access denied)",
    "runtime": r"(traceback|exception|runtime error|nullpointer|segmentation fault)",
    "build": r"(build failed|compilation failed|syntax error|ts\d{4}|error:)"
}


def _tokenize(text: str) -> list[str]:
    if not text:
        return []
    # Keep both English tokens and common path-like fragments.
    return re.findall(r"[A-Za-z_][A-Za-z0-9_./-]{2,}", text)


def _keyword_from_question(question: str) -> str:
    normalized = compact_text(question, 120).strip()
    if not normalized:
        return "issue"
    if re.search(r"[A-Za-z]", normalized):
        words = re.findall(r"[A-Za-z0-9_./-]+", normalized)
        if words:
            return " ".join(words[:6]).strip().lower()
    # For CJK-heavy text, use leading phrase directly.
    return normalized[:24]


def classify_error(text: str) -> str:
    normalized = text.lower()
    for label, pattern in ERROR_PATTERNS.items():
        if re.search(pattern, normalized):
            return label
    return "unknown"


def compact_text(text: str, max_chars: int = 3000) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if len(clean) <= max_chars:
        return clean
    return clean[: max_chars - 3] + "..."


def build_clues(context: SessionContext) -> dict:
    messages = context.conversation_window[-20:]
    msg_text = "\n".join([f"{m.role}: {m.content}" for m in messages])
    errors = [t.error for t in context.tool_trace if t.error]
    commands = [t.command for t in context.tool_trace if t.command]
    files = []
    for item in context.tool_trace:
        files.extend(item.changed_files)

    combined_errors = "\n".join(errors)
    error_type = classify_error(combined_errors or msg_text)

    latest_user_question = ""
    for msg in reversed(messages):
        if msg.role == "user":
            latest_user_question = msg.content
            break

    stack_tokens = []
    for err in errors:
        stack_tokens.extend(_tokenize(err))

    question_tokens = _tokenize(latest_user_question)
    command_tokens = []
    for cmd in commands[-5:]:
        command_tokens.extend(_tokenize(cmd))
    stack_tokens.extend(question_tokens[:12])
    stack_tokens.extend(command_tokens[:8])

    token_counts = Counter(stack_tokens)
    key_tokens = [token for token, _ in token_counts.most_common(8)]

    clues = {
        "error_type": error_type,
        "errors": errors[:5],
        "commands": commands[-10:],
        "changed_files": sorted(set(files))[:30],
        "key_tokens": key_tokens,
        "latest_user_question": compact_text(latest_user_question, 400),
        "artifact_diff": compact_text(context.artifact_diff or "", 1200),
        "conversation_excerpt": compact_text(msg_text, 2400),
    }
    clues["scenario_key"] = derive_scenario_key(context, clues)
    return clues


def derive_scenario_key(context: SessionContext, clues: dict) -> str:
    question_fingerprint = _keyword_from_question(clues.get("latest_user_question", ""))
    command_fingerprint = ",".join(clues.get("commands", [])[-2:])
    error_fingerprint = ",".join(clues.get("errors", [])[:2])
    raw = "|".join(
        [
            context.project_id,
            clues.get("error_type", "unknown"),
            ",".join(clues.get("key_tokens", [])[:5]),
            ",".join(clues.get("changed_files", [])[:5]),
            question_fingerprint,
            command_fingerprint,
            error_fingerprint,
        ]
    )
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:32]


def card_to_embedding_text(card: MemoryCard) -> str:
    lines = [
        f"title: {card.title}",
        f"solutions: {card.solutions}",
        f"trouble_shooting: {card.trouble_shooting}",
    ]
    if card.applicability:
        lines.append("applicability: " + "; ".join(card.applicability))
    if card.anti_patterns:
        lines.append("anti_patterns: " + "; ".join(card.anti_patterns))
    return "\n".join(lines)


def heuristic_card(clues: dict) -> MemoryCard:
    latest_question = clues.get("latest_user_question") or ""
    err_type = clues.get("error_type", "unknown")
    if latest_question:
        if re.search(r"[A-Za-z]", latest_question):
            words = re.findall(r"[A-Za-z0-9_./-]+", latest_question)
            title_seed = " ".join(words[:7]).strip()
            title = title_seed[:72] if title_seed else f"{err_type.title()} issue troubleshooting"
        else:
            title = latest_question[:36]
    else:
        title = f"{err_type.title()} issue troubleshooting"

    steps: list[str] = []
    if clues.get("commands"):
        steps.append("Re-run the last failed command with verbose mode and capture full stderr")
    if clues.get("changed_files"):
        steps.append("Review recent file changes related to the failure path")
    if clues.get("errors"):
        steps.append("Match the top error token to corresponding dependency/configuration docs")
    steps.append("Apply fix and run targeted validation command")

    applicability = ["Same project context", f"Error type: {clues.get('error_type', 'unknown')}"]
    anti_patterns = ["Skipping reproducibility checks", "Applying broad changes without minimal validation"]

    return MemoryCard(
        title=title,
        solutions="\n".join(steps),
        trouble_shooting=latest_question or "Issue encountered during workflow",
        applicability=applicability,
        anti_patterns=anti_patterns,
        confidence=0.45,
    )
