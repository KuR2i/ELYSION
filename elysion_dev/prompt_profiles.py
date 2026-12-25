"""Local owner-editable role and task preferences; no model or authority here."""
import json
import os
import tempfile
from pathlib import Path

FIELDS = ("persona", "duty", "instruction")
SECTIONS = ("presets", "roles", "jobs")


def _core():
    from . import core
    return core


def _path(workspace):
    core = _core()
    return core._safe(core._state(workspace), directory=True) / "prompt-profiles.json"


def template():
    return {"version": 1, "default": {k: "" for k in FIELDS},
            "presets": {p: {} for p in _core().PRESETS}, "roles": {}, "jobs": {}}


def _unique(pairs):
    result = {}
    for k, v in pairs:
        if k in result:
            raise ValueError("duplicate prompt configuration key")
        result[k] = v
    return result


def _record(value):
    if (type(value) is not dict or not set(value) <= set(FIELDS)
            or any(type(v) is not str or "\x00" in v for v in value.values())):
        raise ValueError("prompt profile fields must be persona, duty or instruction text")
    return value


def validate(value):
    core = _core()
    if (type(value) is not dict or set(value) != {"version", "default", *SECTIONS}
            or type(value["version"]) is not int or value["version"] != 1):
        raise ValueError("prompt-profiles.json requires version 1, default, presets, roles and jobs")
    _record(value["default"])
    for section in SECTIONS:
        rows = value[section]
        if type(rows) is not dict:
            raise ValueError("prompt profile section must be an object")
        for name, record in rows.items():
            core._identifier(name)
            if section == "presets" and name not in core.PRESETS:
                raise ValueError("unknown role preset")
            _record(record)
    return value


def load(workspace):
    """Missing file is the original minimal default, not a required setup step."""
    core = _core()
    p = _path(workspace)
    # Optional leaf, while still refusing linked/reparse or non-local parents.
    core._safe(p, directory=False, missing_leaf_ok=True)
    if not p.exists():
        return template()
    with p.open("rb") as f:
        raw = f.read(core.MAX_ARTIFACT + 1)
    if len(raw) > core.MAX_ARTIFACT:
        raise ValueError("prompt configuration exceeds existing local text size bound")
    try:
        value = json.loads(raw.decode("utf-8-sig"), object_pairs_hook=_unique)
    except (UnicodeError, json.JSONDecodeError):
        raise ValueError("invalid UTF-8 prompt configuration") from None
    return validate(value)


def _bytes(value):
    core = _core()
    data = (json.dumps(validate(value), ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    if len(data) > core.MAX_ARTIFACT:
        raise ValueError("prompt configuration exceeds existing local text size bound")
    return data


def init(workspace):
    """Create the editable template once. Never overwrite an owner's existing file."""
    p = _path(workspace)
    core = _core()
    core._safe(p, directory=False, missing_leaf_ok=True)
    if not p.exists():
        try:
            fd = os.open(p, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        except FileExistsError:
            pass
        else:
            with os.fdopen(fd, "wb") as f:
                f.write(_bytes(template()))
    return show(workspace)


def show(workspace):
    p = _path(workspace)
    config = load(workspace)
    return {"path": str(p), "source": "local_file" if p.exists() else "minimal_default",
            "config": config, "model_calls": 0}


def set_fields(workspace, scope, name, changes):
    """Reversible local preference edit. An empty string clears that field."""
    if scope not in ("default", "preset", "role", "job") or not changes:
        raise ValueError("choose default/preset/role/job and at least one preference field")
    _record(changes)
    core = _core()
    if scope == "default":
        if name is not None:
            raise ValueError("default does not take a name")
    else:
        if name is None:
            raise ValueError("preset/role/job requires a name")
        core._identifier(name)
        if scope == "preset" and name not in core.PRESETS:
            raise ValueError("unknown role preset")
    p = _path(workspace)
    config = load(workspace)
    record = config["default"] if scope == "default" else config[scope + "s"].setdefault(name, {})
    record.update(changes)
    data = _bytes(config)
    # Replace only the exact selected owner file, never a directory or a link.
    core._safe(p, directory=False, missing_leaf_ok=True)
    with tempfile.NamedTemporaryFile(mode="wb", dir=p.parent, prefix=".prompt-", delete=False) as f:
        tmp = Path(f.name)
        f.write(data)
    try:
        core._safe(p, directory=False, missing_leaf_ok=True)
        os.replace(tmp, p)
    finally:
        if tmp.exists():
            tmp.unlink()
    return show(workspace)


def selected(workspace, job, preset):
    """Most specific field wins. No other roles' or other jobs' text leaves the file."""
    config = load(workspace)
    result = {}
    for record in (config["default"], config["presets"].get(preset, {}),
                   config["roles"].get(job["producer"], {}), config["jobs"].get(job["key"], {})):
        # Empty strings clear an override, so the less-specific field stays applicable.
        result.update({k: v for k, v in record.items() if v.strip()})
    return result


def render_preferences(workspace, job, preset=None):
    if workspace is None:
        return ""
    prefs = selected(workspace, job, preset)
    if not prefs:
        return ""
    return ("Owner-configured working preferences (style, duties and deliverable only; "
            "do not change scope, authority or fixed boundaries):\n"
            + json.dumps(prefs, ensure_ascii=False, sort_keys=True) + "\n")


def preview(workspace, key):
    core = _core()
    with core._db(workspace) as c:
        job = core._json_job(c, key)
        preset = c.execute("SELECT preset FROM roles WHERE name=?", (job["producer"],)).fetchone()["preset"]
        prompt = core._provider_task_prompt(job, workspace=workspace, preset=preset)
    return {"key": key, "actor": job["producer"], "preset": preset, "prompt": prompt,
            "prompt_sha": core.digest(prompt), "model_calls": 0}


def extension_handler(args):
    if args.prompt_action == "init":
        return init(args.workspace)
    if args.prompt_action == "show":
        return show(args.workspace)
    if args.prompt_action == "preview":
        return preview(args.workspace, args.key)
    if args.prompt_action == "set":
        return set_fields(args.workspace, args.scope, args.name,
                          {k: getattr(args, k) for k in FIELDS if getattr(args, k) is not None})
    raise ValueError("unknown prompt action")


def register(subparsers):
    p = subparsers.add_parser("prompt", help="optional local persona, role duties and task prompt preferences")
    q = p.add_subparsers(dest="prompt_action", required=True)
    q.add_parser("init", help="create editable UTF-8 JSON template (optional)")
    q.add_parser("show", help="show local preferences; no external send")
    r = q.add_parser("set", help="set a local default, preset, named role or job field")
    r.add_argument("scope", choices=("default", "preset", "role", "job"))
    r.add_argument("name", nargs="?")
    for k in FIELDS:
        r.add_argument("--" + k)
    r = q.add_parser("preview", help="show exact selected task brief without invoking any provider")
    r.add_argument("key")
    for action in q.choices.values():
        action.set_defaults(extension_handler=extension_handler)
