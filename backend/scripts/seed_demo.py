"""Seed idempotent du compte démo jury (concours).

Crée ou met à jour :
  - une organisation identifiée par DEMO_ORG_SLUG (utilisé comme id stable),
  - un compte admin DEMO_USER_EMAIL / DEMO_USER_PASSWORD (hash scrypt,
    jamais affiché),
  - optionnellement un compte employee DEMO_EMPLOYEE_EMAIL /
    DEMO_EMPLOYEE_PASSWORD (pour tester le 403 sur /approve).

Toutes les valeurs sensibles viennent de l'environnement — rien n'est codé
en dur ni commité. Le mot de passe n'est JAMAIS écrit dans stdout/logs.

Usage :
    cd backend
    DATABASE_URL=postgresql+psycopg://... \
    DEMO_ORG_NAME="SOMA Jury" DEMO_ORG_SLUG="soma-jury" \
    DEMO_USER_EMAIL="jury@soma.demo" DEMO_USER_PASSWORD="<choisir>" \
    python scripts/seed_demo.py

Relancer le script est sans effet de bord : même slug => même org,
même email => même compte mis à jour (pas de doublon).
"""

import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import db, demo  # noqa: E402
from app.db import Organization, User, db_session  # noqa: E402
from app.security import hash_password  # noqa: E402

_ENV_FILE = Path(__file__).resolve().parents[1] / ".env"


def _load_dotenv() -> None:
    """Charge backend/.env (gitignored) pour les clés absentes de l'env.

    Permet `python scripts/seed_demo.py` sans exporter les variables à la
    main. Les vraies variables d'environnement restent prioritaires.
    """
    if not _ENV_FILE.exists():
        return
    for line in _ENV_FILE.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def seed(env: dict[str, str] | None = None) -> dict:
    """Upsert the demo org + accounts. Returns a summary (no secrets)."""
    _load_dotenv()
    e = env if env is not None else os.environ
    org_name = (e.get("DEMO_ORG_NAME") or "SOMA — Organisation Démo").strip()
    slug = (e.get("DEMO_ORG_SLUG") or "soma-demo").strip() or "soma-demo"
    admin_email = (e.get("DEMO_USER_EMAIL") or "").strip().lower()
    admin_password = e.get("DEMO_USER_PASSWORD") or ""
    admin_name = (e.get("DEMO_USER_NAME") or "Demo Admin").strip()
    emp_email = (e.get("DEMO_EMPLOYEE_EMAIL") or "").strip().lower()
    emp_password = e.get("DEMO_EMPLOYEE_PASSWORD") or ""
    emp_name = (e.get("DEMO_EMPLOYEE_NAME") or "Demo Employee").strip()

    if not admin_email:
        raise SystemExit("DEMO_USER_EMAIL est requis (aucune valeur par défaut).")
    if len(admin_password) < 8:
        raise SystemExit("DEMO_USER_PASSWORD requis (8 caractères minimum).")

    with db_session() as s:
        # --- Organisation : id = slug => identité stable et idempotente ---
        org = s.query(Organization).filter(Organization.id == slug).one_or_none()
        if org is None:
            org = Organization(id=slug, name=org_name)
            s.add(org)
            s.flush()
            org_created = True
        else:
            org.name = org_name  # met à jour le nom si la config change
            org_created = False

        def _upsert_user(email: str, name: str, password: str, role: str) -> str:
            user = s.query(User).filter(User.email == email).one_or_none()
            if user is None:
                s.add(
                    User(
                        org_id=org.id, name=name, email=email,
                        password_hash=hash_password(password), role=role,
                    )
                )
                return "created"
            # Mise à jour : rattache à l'org démo, force le rôle et le
            # hash du mot de passe courant (compte démo reproductible).
            user.org_id = org.id
            user.name = name
            user.role = role
            user.password_hash = hash_password(password)
            return "updated"

        admin_status = _upsert_user(admin_email, admin_name, admin_password, "admin")

        emp_status = "skipped"
        if emp_email:
            if emp_password:
                emp_status = _upsert_user(emp_email, emp_name, emp_password, "employee")
            else:
                print(
                    "⚠ DEMO_EMPLOYEE_EMAIL fourni sans DEMO_EMPLOYEE_PASSWORD "
                    "— compte employee ignoré (pas de secret en dur)."
                )

        s.commit()
        org_id = org.id

    demo.prepare(org_id, admin_email)

    return {
        "org_id": org_id,
        "org_name": org_name,
        "org_created": org_created,
        "admin_email": admin_email,
        "admin_status": admin_status,
        "employee_email": emp_email or None,
        "employee_status": emp_status,
    }


def main() -> None:
    summary = seed()
    print("Seed démo terminé :")
    print(f"  Organisation : {summary['org_name']} (id={summary['org_id']})"
          f"{' [créée]' if summary['org_created'] else ' [existante]'}")
    print(f"  Admin       : {summary['admin_email']} [{summary['admin_status']}]")
    if summary["employee_email"]:
        print(f"  Employee    : {summary['employee_email']} [{summary['employee_status']}]")
    else:
        print("  Employee    : non créé (DEMO_EMPLOYEE_EMAIL absent)")
    print("  Mot de passe : jamais affiché (hash scrypt en base).")


if __name__ == "__main__":
    main()
