"""Knowledge-graph schema: node labels and relationship types (each type joins one pair of labels)."""

from __future__ import annotations

# label -> (colour, what one node is)
NODE_LABELS: dict[str, tuple[str, str]] = {
    "Drug": ("#00558c", "A drug product (brand name as in SrLC, or as named on a label)"),
    "Ingredient": ("#7b1fa2", "An active ingredient (generic name)"),
    "Application": ("#455a64", "An NDA / BLA application"),
    "Supplement": ("#0097a7", "A supplement of an application (S-052 ...)"),
    "SafetyChange": ("#e65100", "An SrLC safety-related labeling change (application + date)"),
    "LabelVersion": ("#2e7d32", "One label PDF version"),
    "Letter": ("#f9a825", "An FDA approval letter"),
    "Section": ("#81c784", "A label section (or a letter's text), with its embedding vector"),
}

# relationship type -> (from label, to label)
REL_TYPES: dict[str, tuple[str, str]] = {
    "HAS_INGREDIENT": ("Drug", "Ingredient"),
    "UNDER_APPLICATION": ("Drug", "Application"),
    "RENAMED_TO": ("Drug", "Drug"),
    "HAS_LABEL_VERSION": ("Drug", "LabelVersion"),
    "HAS_SUPPLEMENT": ("Application", "Supplement"),
    "ON_APPLICATION": ("SafetyChange", "Application"),
    "CHANGED": ("SafetyChange", "Drug"),
    "EVIDENCED_BY": ("SafetyChange", "Letter"),
    "APPROVES": ("Letter", "Supplement"),
    "HAS_TEXT": ("Letter", "Section"),
    "FOR_SUPPLEMENT": ("LabelVersion", "Supplement"),
    "NEXT_VERSION": ("LabelVersion", "LabelVersion"),
    "HAS_SECTION": ("LabelVersion", "Section"),
    "PREVIOUS_VERSION": ("Section", "Section"),
}

VECTOR_LABEL, VECTOR_FIELD = "Section", "embedding"
HIDDEN_PROPS = {"embedding"}  # too big to show or diff


def caption(n: dict) -> str:
    """Short display name of a node."""
    lab = n.get("label", "")
    if lab in ("Drug", "Ingredient"):
        return n.get("name", n["id"])
    if lab == "Application":
        return f"{n.get('app_type') or 'APP'} {n.get('number', '')}"
    if lab == "Supplement":
        return f"{n.get('application', '')}/{n.get('number', '')}"
    if lab == "SafetyChange":
        return f"SrLC {n.get('supplement_date', '')}"
    if lab == "LabelVersion":
        return f"Label v{n.get('version_no', '?')} ({n.get('date') or n.get('revised') or '?'})"
    if lab == "Letter":
        return f"Letter {n.get('letter_date') or n.get('file', '')}"
    if lab == "Section":
        return f"§{n.get('section_key', '')} {n.get('title', '')[:28]}" if n.get("kind") == "label" else "Letter text"
    return n["id"]
