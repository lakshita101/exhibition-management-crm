from sqlalchemy.orm import Session

from app.models import Permission, Role, RolePermission

ACTIONS = ("create", "read", "update", "delete", "approve", "export", "print", "archive")
MODULES = (
    "dashboard", "users", "roles", "leads", "clients", "exhibitions", "booths",
    "quotations", "invoices", "payments", "tasks", "documents", "notifications",
    "communications", "reports", "designs", "budget_estimates", "audit", "settings", "backups",
)

ROLE_PERMISSIONS = {
    "Administrator": {"*"},
    "Managing Director": {
        "dashboard.read", "users.read", "roles.read", "leads.read", "clients.read",
        "exhibitions.read", "booths.read", "quotations.read", "invoices.read",
        "payments.read", "tasks.read", "documents.read", "notifications.read",
        "communications.read", "reports.read", "reports.export", "reports.print",
        "designs.read", "audit.read",
    },
    "Sales Manager": {
        "dashboard.read", "leads.*", "clients.*", "exhibitions.*", "booths.*",
        "quotations.*", "invoices.read", "invoices.approve", "tasks.*",
        "documents.*", "notifications.read", "communications.*", "reports.*",
        "designs.*", "budget_estimates.*",
    },
    "Sales Executive": {
        "dashboard.read", "leads.*", "clients.create", "clients.read", "clients.update",
        "exhibitions.read", "exhibitions.create", "booths.read", "booths.create", "booths.update",
        "quotations.create", "quotations.read", "quotations.update",
        "invoices.read", "tasks.*", "documents.*", "notifications.read",
        "communications.create", "communications.read", "reports.read", "reports.export", "budget_estimates.*",
        "designs.read", "designs.update",
    },
    "Finance Team": {
        "dashboard.read", "quotations.read", "invoices.*",
        "payments.*", "tasks.*", "documents.*", "notifications.read",
        "communications.*", "reports.read", "reports.export", "reports.print",
    },
    "Design Team": {
        "dashboard.read", "exhibitions.read", "booths.read", "booths.update",
        "tasks.*", "documents.*", "notifications.read", "communications.read",
        "reports.read", "reports.export", "designs.*",
    },
}

# The manager inherits the executive's operational baseline, then receives
# approval/export permissions. Inverting this relationship would grant manager
# privileges to executives.
ROLE_PARENTS = {"Sales Manager": "Sales Executive"}
FORCED_DENIALS = {
    # Finance may read quotation references attached to invoices, but it does
    # not receive general access to the Client module.
    "Finance Team": {"clients.read"},
}


def permission_matches(granted: str, required: str) -> bool:
    if granted == "*" or granted == required:
        return True
    return granted.endswith(".*") and required.startswith(granted[:-1])


def effective_permission_codes(role: Role) -> set[str]:
    codes: set[str] = set()
    seen: set[int] = set()
    current = role
    while current and current.id not in seen:
        seen.add(current.id)
        codes.update(link.permission.code for link in current.permission_links if link.allowed)
        current = current.parent_role
    return codes


def has_permission(role: Role, required: str) -> bool:
    if role.name in {"Administrator", "Admin"}:
        return True
    return any(permission_matches(code, required) for code in effective_permission_codes(role))


def seed_rbac(db: Session) -> None:
    roles: dict[str, Role] = {}
    for name in ROLE_PERMISSIONS:
        role = db.query(Role).filter(Role.name == name).first()
        if not role:
            role = Role(name=name, permissions="managed")
            db.add(role)
            db.flush()
        roles[name] = role
    for role in roles.values():
        role.parent_role_id = None
    db.flush()
    for child, parent in ROLE_PARENTS.items():
        roles[child].parent_role_id = roles[parent].id

    permissions: dict[str, Permission] = {}
    for module in MODULES:
        for action in ACTIONS:
            code = f"{module}.{action}"
            item = db.query(Permission).filter(Permission.code == code).first()
            if not item:
                item = Permission(code=code, module=module, action=action, description=f"{action.title()} {module}")
                db.add(item)
                db.flush()
            permissions[code] = item

    for role_name, grants in ROLE_PERMISSIONS.items():
        role = roles[role_name]
        expanded = set(permissions) if "*" in grants else {
            code for code in permissions if any(permission_matches(grant, code) for grant in grants)
        }
        existing = {link.permission.code: link for link in role.permission_links}
        for code, link in existing.items():
            # The Managing Director is a fixed SRS role: broad visibility but
            # no operational mutation. Remove stale grants left by older
            # builds so a previous configuration cannot silently make it writable.
            if code in FORCED_DENIALS.get(role_name, set()) or (role_name == "Managing Director" and code not in expanded):
                db.delete(link)
        for code in expanded:
            if code not in existing:
                db.add(RolePermission(role_id=role.id, permission_id=permissions[code].id, allowed=True))
    db.commit()
