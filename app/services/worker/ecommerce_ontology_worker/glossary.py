from __future__ import annotations

import json
from pathlib import Path
from typing import Any

GLOSSARY_PATH = Path(__file__).resolve().parents[1] / "glossary" / "evontology_v1.json"


def load_glossary(path: Path = GLOSSARY_PATH) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8"))


def glossary_prompt_block(role: str, path: Path = GLOSSARY_PATH) -> str:
    data = load_glossary(path)
    lines = [f"Glosario EvoOntology v{data['version']} (filtrado para rol={role}):"]
    for key, entry in data["terms"].items():
        if role in entry.get("allowed_roles", []):
            lines.append(
                f"- {key} ({entry['label']}): {entry['definition']} [Fuente: {entry.get('sql_view') or entry.get('sparql_pattern')}]"
            )
    return "\n".join(lines)
