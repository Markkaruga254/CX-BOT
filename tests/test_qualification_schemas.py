import pytest
from pydantic import ValidationError

from app.agent.schemas import QualificationRequest, QualificationState


def test_request_rejects_empty_message() -> None:
    with pytest.raises(ValidationError):
        QualificationRequest(conversation_id="c1", message="")


def test_state_requires_buying_intent_and_three_qualification_facts() -> None:
    state = QualificationState(
        contact_name="Amina", service_interest="SEO", timeline="next month", intent="researching"
    )
    assert state.status == "in_progress"
    assert state.missing_fields == []
