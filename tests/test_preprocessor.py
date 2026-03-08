from app.schemas import ChatMessage, SessionContext, ToolTraceItem
from app.services.preprocessor import build_clues, heuristic_card


def _ctx(question: str, project_id: str = "p1") -> SessionContext:
    return SessionContext(
        tenant_id="default",
        user_id="u1",
        project_id=project_id,
        session_id="s1",
        conversation_window=[
            ChatMessage(role="user", content=question),
            ChatMessage(role="assistant", content="ok, let's fix it"),
        ],
        tool_trace=[ToolTraceItem(command="pytest -q")],
    )


def test_scenario_key_changes_for_different_questions() -> None:
    clues_a = build_clues(_ctx("npm install permission denied in cache directory"))
    clues_b = build_clues(_ctx("module not found for fooext during unit tests"))
    assert clues_a["scenario_key"] != clues_b["scenario_key"]


def test_heuristic_card_title_uses_question_content() -> None:
    clues = build_clues(_ctx("pnpm install fails with EACCES on Linux"))
    card = heuristic_card(clues)
    assert card.title
    assert "Unknown issue troubleshooting" not in card.title
    assert "pnpm" in card.title.lower() or "eacces" in card.title.lower()
