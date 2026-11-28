"""Template library: versioned JSON files in a local folder.

Layout::

    <root>/templates/<id>.v<N>.json

Every save writes a new version; old versions are kept. Pure Python.
"""

import json
import os
import re
import time

from . import model

ENV_VAR = "FUSION_BLOCKS_LIBRARY"
_FILE_RE = re.compile(r"^(?P<id>[a-z0-9][a-z0-9-]*)\.v(?P<version>\d+)\.json$")


def default_root():
    env = os.environ.get(ENV_VAR)
    if env:
        return env
    return os.path.join(os.path.expanduser("~"), "Documents", "FusionBlocks", "library")


def slugify(name):
    slug = re.sub(r"[^a-z0-9]+", "-", (name or "").lower()).strip("-")
    return slug or "template"


class LibraryError(Exception):
    pass


class Library:
    def __init__(self, root=None):
        self.root = root or default_root()

    @property
    def templates_dir(self):
        return os.path.join(self.root, "templates")

    def info(self):
        return {"root": self.root, "templatesDir": self.templates_dir}

    # -- reading -----------------------------------------------------------
    def _scan(self):
        """{id: [versions sorted]}"""
        found = {}
        if not os.path.isdir(self.templates_dir):
            return found
        for fname in os.listdir(self.templates_dir):
            m = _FILE_RE.match(fname)
            if m:
                found.setdefault(m.group("id"), []).append(int(m.group("version")))
        for versions in found.values():
            versions.sort()
        return found

    def _path(self, template_id, version):
        return os.path.join(self.templates_dir, "{}.v{}.json".format(template_id, version))

    def resolve(self, template_id, version=None):
        """Resolver for nested templates (model.expand / compiler)."""
        return self.load(template_id, version)

    def list_templates(self):
        out = []
        for template_id, versions in sorted(self._scan().items()):
            latest = versions[-1]
            try:
                data = self._read(template_id, latest)
            except LibraryError:
                continue
            out.append({
                "id": template_id,
                "name": data.get("name", template_id),
                "latestVersion": latest,
                "versions": versions,
                "mode": model.template_mode(data, self.resolve),
                "blockCount": sum(1 for _ in model.iter_blocks(data)),
                "savedAt": data.get("savedAt"),
            })
        out.sort(key=lambda d: d["name"].lower())
        return out

    def _read(self, template_id, version):
        path = self._path(template_id, version)
        try:
            with open(path, "r", encoding="utf-8") as f:
                return json.load(f)
        except FileNotFoundError:
            raise LibraryError("Template '{}' v{} not found.".format(template_id, version))
        except ValueError as e:
            raise LibraryError("Template file {} is not valid JSON: {}".format(path, e))

    def load(self, template_id, version=None):
        versions = self._scan().get(template_id)
        if not versions:
            raise LibraryError("Template '{}' not found.".format(template_id))
        return self._read(template_id, version if version is not None else versions[-1])

    # -- writing -----------------------------------------------------------
    def save(self, template):
        """Save as the next version. Returns the saved template."""
        norm = model.normalize(template, self.resolve)
        if norm["conflicts"]:
            raise LibraryError("Can't save: " + "; ".join(norm["conflicts"]))
        data = norm["template"]
        template_id = data.get("id") or slugify(data.get("name"))
        if not _FILE_RE.match("{}.v1.json".format(template_id)):
            template_id = slugify(template_id)
        versions = self._scan().get(template_id, [])
        version = (versions[-1] if versions else 0) + 1
        data["id"] = template_id
        data["version"] = version
        data["schema"] = model.SCHEMA
        data["savedAt"] = time.strftime("%Y-%m-%dT%H:%M:%S")
        os.makedirs(self.templates_dir, exist_ok=True)
        path = self._path(template_id, version)
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=2)
            f.write("\n")
        os.replace(tmp, path)
        return data
