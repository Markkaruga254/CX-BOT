from app.db.models import (
    Base,
    Conversation,
    ConversationAssignmentEvent,
    StaffLoginChallenge,
    StaffMember,
    StaffSession,
    StaffTeam,
    StaffTeamMembership,
)


def test_staff_identity_supports_email_and_delayed_telegram_pairing():
    columns = StaffMember.__table__.columns

    assert columns["email"].nullable is True
    assert columns["auth_user_id"].nullable is True
    assert columns["telegram_user_id"].nullable is True
    assert columns["email"].unique is True
    assert columns["auth_user_id"].unique is True


def test_staff_portal_tables_are_part_of_metadata():
    expected = {
        "staff_teams",
        "staff_team_memberships",
        "staff_sessions",
        "staff_login_challenges",
        "conversation_assignment_events",
    }

    assert expected.issubset(Base.metadata.tables)
    assert StaffTeam.__tablename__ == "staff_teams"
    assert StaffTeamMembership.__tablename__ == "staff_team_memberships"
    assert StaffSession.__tablename__ == "staff_sessions"
    assert StaffLoginChallenge.__tablename__ == "staff_login_challenges"
    assert ConversationAssignmentEvent.__tablename__ == "conversation_assignment_events"


def test_conversations_can_be_assigned_without_changing_customer_status():
    columns = Conversation.__table__.columns

    assert "assigned_to_staff_id" in columns
    assert columns["assigned_to_staff_id"].nullable is True
    assert columns["status"].default.arg == "open"
