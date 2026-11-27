from types import SimpleNamespace

import pytest

from agent import rag


def test_loaded_guide_corpus_is_explicitly_synthetic():
    rag.load_synthetic_documents.cache_clear()
    documents = rag.load_synthetic_documents()

    assert documents
    assert all(document["synthetic"] is True for document in documents)
    assert all(
        document["source_file"] == "project/data/synthetic/rag_documents.json"
        for document in documents
    )


def test_retrieval_returns_relevant_synthetic_documents_only():
    documents = rag.retrieve_synthetic_documents(
        "What does a needs-review result mean?"
    )

    assert documents
    assert len(documents) <= rag.MAX_RETRIEVED_DOCUMENTS
    assert documents[0]["id"] == "SYN-GUIDE-002"
    assert all(document["synthetic"] for document in documents)


@pytest.mark.parametrize(
    ("question", "expected_fragment"),
    [
        (" ", "non-empty"),
        ("x" * (rag.MAX_QUESTION_LENGTH + 1), "at most"),
        ("What about DEMO-CLM-001?", "identifiers"),
        ("Contact user@example.com", "email addresses"),
        ("Call 9876543210", "email addresses or phone numbers"),
    ],
)
def test_guide_rejects_empty_oversized_or_sensitive_questions(
    question, expected_fragment
):
    assert expected_fragment in rag.validate_guide_question(question)


def test_guide_provider_configuration_prefers_openrouter_and_defaults_model(
    monkeypatch,
):
    monkeypatch.setenv("OPENROUTER_API_KEY", "rotated-key")
    monkeypatch.setenv("OPENROUTER_MODEL", " ")
    monkeypatch.setenv("OPENAI_API_KEY", "other-key")

    assert rag.model_configuration() == (
        "openai/gpt-4o-mini",
        "rotated-key",
        "https://openrouter.ai/api/v1",
    )


def test_guide_provider_configuration_supports_openai(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setenv("OPENAI_API_KEY", "rotated-key")
    monkeypatch.setenv("OPENAI_MODEL", " ")

    assert rag.model_configuration() == ("gpt-4o-mini", "rotated-key", None)


def test_answer_uses_only_question_and_retrieved_synthetic_context(monkeypatch):
    captured = {}

    class FakeChatModel:
        def __init__(self, **kwargs):
            captured["configuration"] = kwargs

        def invoke(self, messages):
            captured["messages"] = messages
            return SimpleNamespace(content="A candidate requires human review.")

    monkeypatch.setenv("OPENAI_API_KEY", "test-key")
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.setattr(rag, "ChatOpenAI", FakeChatModel)
    documents = rag.retrieve_synthetic_documents(
        "What does a needs-review result mean?"
    )

    answer = rag.generate_grounded_answer(
        "What does a needs-review result mean?", documents
    )
    serialized_messages = "\n".join(
        str(message.content) for message in captured["messages"]
    )

    assert answer == "A candidate requires human review."
    assert captured["configuration"]["api_key"] == "test-key"
    assert "DEMO-CLM-001" not in serialized_messages
    assert all(document["content"] in serialized_messages for document in documents)


def test_invalid_top_level_corpus_is_reported_as_corpus_error(monkeypatch, tmp_path):
    corpus = tmp_path / "corpus.json"
    corpus.write_text("[]", encoding="utf-8")
    monkeypatch.setattr(rag, "SYNTHETIC_CORPUS", corpus)
    rag.load_synthetic_documents.cache_clear()

    try:
        with pytest.raises(rag.SyntheticCorpusError):
            rag.load_synthetic_documents()
    finally:
        rag.load_synthetic_documents.cache_clear()
