STAFF_COMMANDS = frozenset(
    {
        "/dashboard",
        "/customers",
        "/customer-inbox",
        "/conversation",
        "/assign-conversation",
        "/inbox",
        "/approve",
        "/reject",
        "/leads",
        "/lead",
        "/pipeline",
        "/followups",
        "/knowledge",
        "/propose-knowledge",
        "/verify-knowledge",
        "/archive-knowledge",
        "/propose-followup",
        "/propose-opportunity",
        "/assign-lead",
    }
)


def command_name(text: str) -> str:
    parts = text.strip().lower().split(maxsplit=1)
    return parts[0].split("@", maxsplit=1)[0] if parts else ""


def is_staff_command(text: str) -> bool:
    return command_name(text) in STAFF_COMMANDS


def is_staff_portal_request(text: str) -> bool:
    normalized = text.strip().lower()
    return (
        command_name(normalized) == "/staff"
        or normalized.startswith("staff:")
        or is_staff_command(normalized)
        or normalized in {"/admin", "/portal"}
        or "admin portal" in normalized
        or "staff portal" in normalized
        or "staff dashboard" in normalized
    )
