"""Données de démonstration (mode mock uniquement), idempotentes par organisation."""

from . import connectors, db

_DOC_NAME = "brief-hebdo-demo.txt"
_DOC_TEXT = (
    "DONNÉES DE DÉMONSTRATION. Semaine : disponibilité 99,2 %, un incident "
    "résolu, 3 devis en attente, 1 facture en retard."
)
_MEMORY = [
    ("procedure", "Paiement fournisseur (démo)", "Tout changement de RIB est confirmé par téléphone à un numéro déjà connu."),
    ("preference", "Note de direction (démo)", "Une page, les décisions à prendre en premier."),
]


def prepare(org_id: str, created_by: str) -> dict[str, list[str]]:
    for provider in ("gmail", "slack"):
        connectors.connect(org_id, provider, created_by)
    titles = {m.title for m in db.list_memory(org_id)}
    for category, title, content in _MEMORY:
        if title not in titles:
            db.create_memory(org_id, category, title, content, created_by)
    if _DOC_NAME not in {d.filename for d in db.list_documents(org_id)}:
        db.create_document(org_id, _DOC_NAME, "text/plain", len(_DOC_TEXT.encode()), _DOC_TEXT, created_by)
    return {"connectors": ["gmail", "slack"], "documents": [_DOC_NAME]}
