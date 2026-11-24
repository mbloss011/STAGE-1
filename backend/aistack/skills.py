"""Agent Skills (agentskills.io layout): a folder with SKILL.md (+ references/, scripts/, assets/).

Only name + description go in the prompt; ``load_skill`` returns the instructions and a file index.
Built-in skills ship with the package (``aistack/builtin_skills``); global skills live in
``$AISTACK_HOME/skills`` and project skills in ``<project>/.aistack/skills``. Later layers override earlier
ones by name, so a user can replace a built-in skill by saving one with the same name.
"""

from __future__ import annotations

import io
import re
import shutil
import zipfile
from dataclasses import dataclass
from pathlib import Path

import yaml

BUILTIN_DIR = Path(__file__).parent / "builtin_skills"
NAME_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,63}$")
MAX_ARCHIVE = 50 * 1024 * 1024


@dataclass
class Skill:
    name: str
    description: str
    path: Path
    scope: str  # builtin | global | project
    body: str
    meta: dict

    def files(self) -> list[str]:
        return sorted(str(p.relative_to(self.path)) for p in self.path.rglob("*") if p.is_file() and p.name != "SKILL.md")


def parse_skill_md(text: str) -> tuple[dict, str]:
    if not text.startswith("---"):
        raise ValueError("SKILL.md must start with YAML frontmatter (---)")
    _, fm, body = text.split("---", 2)
    meta = yaml.safe_load(fm) or {}
    if not isinstance(meta, dict) or not meta.get("name") or not meta.get("description"):
        raise ValueError("frontmatter needs `name` and `description`")
    if not NAME_RE.match(str(meta["name"])):
        raise ValueError("skill name must be lowercase letters, digits and dashes")
    return meta, body.strip()


class Skills:
    def __init__(self, global_dir: Path):
        self.global_dir = global_dir
        global_dir.mkdir(parents=True, exist_ok=True)

    @staticmethod
    def project_dir(project_path: str) -> Path:
        return Path(project_path) / ".aistack" / "skills"

    def _scan(self, root: Path, scope: str) -> list[Skill]:
        out = []
        if not root.is_dir():
            return out
        for md in sorted(root.glob("*/SKILL.md")):
            try:
                meta, body = parse_skill_md(md.read_text(errors="replace"))
            except Exception:  # noqa: BLE001 - invalid skills are skipped, not fatal
                continue
            out.append(Skill(str(meta["name"]), str(meta["description"]), md.parent, scope, body, meta))
        return out

    def list(self, project_path: str | None) -> list[Skill]:
        skills = {s.name: s for s in self._scan(BUILTIN_DIR, "builtin")}
        skills.update({s.name: s for s in self._scan(self.global_dir, "global")})
        if project_path:
            skills.update({s.name: s for s in self._scan(self.project_dir(project_path), "project")})
        return sorted(skills.values(), key=lambda s: s.name)

    def get(self, name: str, project_path: str | None) -> Skill | None:
        return next((s for s in self.list(project_path) if s.name == name), None)

    def prompt_index(self, project_path: str | None) -> str:
        return "\n".join(f"- {s.name}: {s.description}" for s in self.list(project_path))

    def save(self, text: str, scope: str, project_path: str | None) -> Skill:
        meta, _ = parse_skill_md(text)
        root = self.global_dir if scope == "global" or not project_path else self.project_dir(project_path)
        d = root / str(meta["name"])
        d.mkdir(parents=True, exist_ok=True)
        (d / "SKILL.md").write_text(text)
        return self.get(str(meta["name"]), project_path)  # type: ignore[return-value]

    def delete(self, name: str, project_path: str | None) -> bool:
        s = self.get(name, project_path)
        if not s:
            return False
        if s.scope == "builtin":
            raise ValueError("built-in skills can't be deleted; save a skill with the same name to override it")
        shutil.rmtree(s.path)
        return True

    def install_zip(self, data: bytes, scope: str, project_path: str | None) -> list[str]:
        if len(data) > MAX_ARCHIVE:
            raise ValueError("archive too large")
        root = self.global_dir if scope == "global" or not project_path else self.project_dir(project_path)
        root.mkdir(parents=True, exist_ok=True)
        installed = []
        with zipfile.ZipFile(io.BytesIO(data)) as z:
            names = [n for n in z.namelist() if not n.startswith("__MACOSX") and "/." not in f"/{n}"]
            total = 0
            for info in z.infolist():
                total += info.file_size
                if total > MAX_ARCHIVE * 4:
                    raise ValueError("archive expands too large")
                if info.external_attr >> 16 & 0o170000 == 0o120000:
                    raise ValueError(f"symlinks are not allowed: {info.filename}")
                if info.filename.startswith("/") or ".." in Path(info.filename).parts:
                    raise ValueError(f"unsafe path in archive: {info.filename}")
            for md in [n for n in names if n.endswith("SKILL.md")]:
                meta, _ = parse_skill_md(z.read(md).decode("utf8", "replace"))
                prefix = md[: -len("SKILL.md")]
                dest = root / str(meta["name"])
                if dest.exists():
                    shutil.rmtree(dest)
                for n in names:
                    if n.startswith(prefix) and not n.endswith("/"):
                        target = (dest / n[len(prefix):]).resolve()
                        if not str(target).startswith(str(dest.resolve())):
                            raise ValueError(f"unsafe path in archive: {n}")
                        target.parent.mkdir(parents=True, exist_ok=True)
                        target.write_bytes(z.read(n))
                installed.append(str(meta["name"]))
        if not installed:
            raise ValueError("no SKILL.md found in the archive")
        return installed

    @staticmethod
    def safe_path(skill: Skill, rel: str) -> Path:
        p = (skill.path / rel).resolve()
        if not str(p).startswith(str(skill.path.resolve()) + "/"):
            raise ValueError("path escapes the skill folder")
        return p
