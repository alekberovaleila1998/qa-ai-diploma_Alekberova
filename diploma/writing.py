"""Trusted local writing guidance shared by real workflow and Judge prompts."""
from pathlib import Path

SKILL = (Path(__file__).resolve().parents[1] /
         'profiles/diploma/.opencode/skills/diploma-natural-writing')


def writing_instructions():
    # Roles cannot read files directly; include the linked reference as well.
    return ('\nTrusted project writing skill (format/contracts take precedence):\n'
            + (SKILL/'SKILL.md').read_text(encoding='utf-8')
            + '\nLinked editorial reference:\n'
            + (SKILL/'references/wikipedia-signs.md').read_text(encoding='utf-8') + '\n')
