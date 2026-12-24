"""Connector catalog + grant logic (lot 04 — point 4).

Providers: email (Gmail / Outlook), calendar (Google Calendar / Outlook
Calendar), file storage (Google Drive / OneDrive) — then Slack / Teams.

`CONNECTOR_MODE=mock` (default) simulates the OAuth consent with demo data so
the platform stays fully offline for demos and tests. `CONNECTOR_MODE=oauth`
is reserved for the real authorization-code flow — it currently answers 501
because provider app credentials (Google Cloud / Slack / Azure) are a paid
choice that must be validated first (rule 9).

Reads via `connector_read` need no HITL; every write goes through
`connector_write` which is declared irreversible -> forced HITL pause.
"""

from typing import Any

from . import db
from .config import get_settings

# provider -> display metadata. `category` drives the demo payload shape.
PROVIDERS: dict[str, dict[str, Any]] = {
    "gmail": {
        "label": "Gmail",
        "category": "email",
        "scopes": ["gmail.readonly"],
        "write_scopes": ["gmail.send"],
    },
    "outlook_mail": {
        "label": "Outlook (e-mail)",
        "category": "email",
        "scopes": ["Mail.Read"],
        "write_scopes": ["Mail.Send"],
    },
    "google_calendar": {
        "label": "Google Agenda",
        "category": "calendar",
        "scopes": ["calendar.readonly"],
        "write_scopes": ["calendar.events"],
    },
    "outlook_calendar": {
        "label": "Outlook Agenda",
        "category": "calendar",
        "scopes": ["Calendars.Read"],
        "write_scopes": ["Calendars.ReadWrite"],
    },
    "google_drive": {
        "label": "Google Drive",
        "category": "storage",
        "scopes": ["drive.readonly"],
        "write_scopes": ["drive.file"],
    },
    "onedrive": {
        "label": "OneDrive",
        "category": "storage",
        "scopes": ["Files.Read"],
        "write_scopes": ["Files.ReadWrite"],
    },
    "slack": {
        "label": "Slack",
        "category": "chat",
        "scopes": ["channels:history", "chat:write"],
        "write_scopes": ["chat:write"],
    },
    "microsoft_teams": {
        "label": "Microsoft Teams",
        "category": "chat",
        "scopes": ["ChannelMessage.Read.All"],
        "write_scopes": ["ChannelMessage.Send"],
    },
}


def catalog() -> list[dict[str, Any]]:
    """Provider catalog for the UI — includes which are already connected."""
    return [
        {
            "provider": key,
            "label": meta["label"],
            "category": meta["category"],
            "scopes": meta["scopes"],
            "oauth_available": get_settings().connector_mode == "oauth",
        }
        for key, meta in PROVIDERS.items()
    ]


def connect(org_id: str, provider: str, created_by: str) -> dict[str, Any]:
    """Grant a connector. Mock mode records a demo grant immediately;
    oauth mode is reserved and answers 501 until provider apps exist."""
    meta = PROVIDERS.get(provider)
    if meta is None:
        raise KeyError(provider)
    mode = get_settings().connector_mode
    if mode == "oauth":
        raise NotImplementedError(
            "Flux OAuth réel non encore câblé — enregistrez une app provider "
            "(Google Cloud / Slack / Azure) puis implémentez le callback."
        )
    row = db.create_connector(
        org_id=org_id,
        provider=provider,
        label=meta["label"],
        scopes=list(meta["scopes"]),
        mode="mock",
        created_by=created_by,
    )
    return {
        "id": row.id,
        "provider": row.provider,
        "label": row.label,
        "scopes": row.scopes,
        "status": row.status,
        "mode": row.mode,
        "created_at": row.created_at.isoformat() if row.created_at else None,
    }


def list_connected(org_id: str) -> list[dict[str, Any]]:
    return [
        {
            "id": c.id,
            "provider": c.provider,
            "label": c.label,
            "scopes": c.scopes,
            "status": c.status,
            "mode": c.mode,
            "created_at": c.created_at.isoformat() if c.created_at else None,
        }
        for c in db.list_connectors(org_id)
        if c.status == "connected"
    ]
