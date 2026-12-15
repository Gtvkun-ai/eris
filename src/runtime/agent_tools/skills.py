# -*- coding: utf-8 -*-
"""Modern Markdown SKILL.md discovery & loader (teach Eris new workflows without writing bloat)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class SkillSpec:
    name: str
    description: str
    path: Path


def _parse_frontmatter(text: str) -> tuple[dict[str, str], str]:
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}, text
    meta: dict[str, str] = {}
    end_idx = 0
    for idx in range(1, min(len(lines), 40)):
        if lines[idx].strip() == "---":
            end_idx = idx + 1
            break
        if ":" in lines[idx]:
            k, v = lines[idx].split(":", 1)
            meta[k.strip().lower()] = v.strip().strip('"').strip("'")
    body = "\n".join(lines[end_idx:]).strip()
    return meta, body


class SkillManager:
    def __init__(self, skills_dir: Path) -> None:
        self.skills_dir = skills_dir
        self._skills: dict[str, SkillSpec] = {}
        self.reload()

    def reload(self) -> list[SkillSpec]:
        self._skills.clear()
        if not self.skills_dir.is_dir():
            return []
        for skill_file in sorted(self.skills_dir.glob("*/SKILL.md")):
            try:
                meta, _ = _parse_frontmatter(skill_file.read_text(encoding="utf-8"))
                name = meta.get("name") or skill_file.parent.name
                desc = meta.get("description") or f"Skill workflow in {skill_file.parent.name}"
                self._skills[name] = SkillSpec(name=name, description=desc, path=skill_file)
            except Exception:
                continue
        return list(self._skills.values())

    def list_skills(self) -> list[SkillSpec]:
        return list(self._skills.values())

    def read_skill(self, name: str) -> str:
        spec = self._skills.get(name.strip())
        if not spec:
            return f"Skill '{name}' not found. Available: {', '.join(self._skills) or 'none'}."
        return spec.path.read_text(encoding="utf-8")

    def prompt_index(self) -> str:
        if not self._skills:
            return ""
        lines = ["Kỹ năng (Skills) có thể đọc bằng tool `read_skill`:"]
        for s in self._skills.values():
            lines.append(f"- `{s.name}`: {s.description}")
        return "\n".join(lines)
