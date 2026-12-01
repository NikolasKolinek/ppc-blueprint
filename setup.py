#!/usr/bin/env python3
"""Onboard a client: client.json + secrets → .mcp.json, CLAUDE.md, CLIENT.md, .claude/skills.

    python3 setup.py              interactive: asks for missing secrets/values, writes everything
    python3 setup.py --check      no writes, no questions: what is enabled, what is missing, does the code compile
    python3 setup.py --print-mcp  print the .mcp.json that would be written, with secret values masked
    python3 setup.py --render-mcp non-interactive: only (re)write .mcp.json from client.json + secrets/ (server use)

Only the standard library is used, so it runs before the venv exists. Re-run it whenever client.json changes.
"""
import getpass
import glob
import json
import os
import re
import shutil
import stat
import sys

ROOT = os.path.dirname(os.path.abspath(__file__))
SEC = os.path.join(ROOT, "secrets")
PY = os.path.join(ROOT, ".venv", "bin", "python")
# Google ADC: per-client login in secrets/adc.json if present (server, several clients), else the machine default
ADC = os.path.join(SEC, "adc.json") if os.path.exists(os.path.join(SEC, "adc.json")) \
    else os.path.expanduser("~/.config/gcloud/application_default_credentials.json")
ALWAYS_SKILLS = ["onboarding", "reporting"]
LANG = {"cs": "Czech", "sk": "Slovak", "en": "English", "de": "German", "pl": "Polish", "hu": "Hungarian"}
ASKED = os.path.join(SEC, "answers.json")  # values marked @ask (not secret, but not in client.json either)


def load(path):
    with open(path) as f:
        return json.load(f)


def lookup(cfg, dotted):
    cur = cfg
    for part in dotted.split("."):
        cur = cur[int(part)] if isinstance(cur, list) else cur.get(part, "")
        if cur in ("", None):
            return ""
    return cur


def enabled(cfg, reg):
    """[(connector_id, option or None, spec)] for every connector switched on in client.json."""
    out = []
    for cid, spec in reg["connectors"].items():
        val = cfg.get("connectors", {}).get(cid, False)
        if spec.get("choose_one"):
            if val and val != "none":
                if val not in spec["options"]:
                    sys.exit(f"client.json connectors.{cid} = {val!r}; choose one of {sorted(spec['options'])}")
                out.append((cid, val, {**spec, **spec["options"][val]}))
        elif val is True:
            out.append((cid, None, spec))
    return out


class Ctx:
    def __init__(self, cfg, interactive):
        self.cfg, self.interactive, self.missing = cfg, interactive, []
        self.answers = load(ASKED) if os.path.exists(ASKED) else {}

    def secret(self, name):
        path = os.path.join(SEC, name)
        if os.path.exists(path):
            return open(path).read().strip()
        if not self.interactive:
            self.missing.append(f"secrets/{name}")
            return "<missing>"
        val = getpass.getpass(f"  {name} (hidden input, empty = skip): ").strip()
        if not val:
            self.missing.append(f"secrets/{name}")
            return "<missing>"
        write_secret(name, val)
        return val

    def ask(self, key):
        if key in self.answers:
            return self.answers[key]
        if not self.interactive:
            self.missing.append(f"value {key} (asked by setup.py)")
            return "<missing>"
        val = input(f"  {key}: ").strip()
        if val:
            self.answers[key] = val
            os.makedirs(SEC, exist_ok=True)
            json.dump(self.answers, open(ASKED, "w"), indent=1)
        else:
            self.missing.append(f"value {key}")
        return val or "<missing>"

    def render(self, s, env_key=""):
        if s.startswith("@secret:"):
            return self.secret(s.split(":", 1)[1])
        if s == "@ask":
            return self.ask(env_key)
        slug = self.cfg["client"]["slug"]
        s = s.replace("{root}", ROOT).replace("{py}", PY).replace("{slug}", slug).replace("{secrets}", SEC).replace("{adc}", ADC)
        s = re.sub(r"\{client\.([\w.]+)\}", lambda m: str(lookup(self.cfg, m.group(1))), s)
        return os.path.expanduser(s) if s.startswith("~") else s


def write_secret(name, val):
    os.makedirs(SEC, exist_ok=True)
    path = os.path.join(SEC, name)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, (val + "\n").encode())
    os.close(fd)


def write_mcp(servers):
    path = os.path.join(ROOT, ".mcp.json")
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    os.write(fd, json.dumps({"mcpServers": servers}, indent=1, ensure_ascii=False).encode())
    os.close(fd)


def build_mcp(cfg, reg, ctx):
    servers, rows = {}, []
    for cid, opt, spec in enabled(cfg, reg):
        label = f"{cid}:{opt}" if opt else cid
        name = ctx.render(spec["server"]) if spec.get("server") else None
        rows.append((label, spec.get("status", "?"), name or "– (no MCP server)", spec.get("secrets", [])))
        if not name:
            continue
        if spec.get("kind") == "http":
            servers[name] = {"type": "http", "url": spec["url"]}
        else:
            env = {k: ctx.render(v, f"{label}.{k}") for k, v in spec.get("env", {}).items()}
            servers[name] = {"command": ctx.render(spec["command"]), "args": [ctx.render(a) for a in spec.get("args", [])], "env": env}
        for s in spec.get("secrets", []):  # file secrets named first in the description, e.g. "sklik_token" or "x.json (login: …)"
            fname = s.split(" ")[0]
            if re.fullmatch(r"[\w.]+", fname) and fname != "OAuth" and not os.path.exists(os.path.join(SEC, fname)) \
                    and not any(m.startswith(f"secrets/{fname}") for m in ctx.missing):
                ctx.missing.append(f"secrets/{fname} – {s}")
    return servers, rows


def skills_for(cfg, reg):
    names = list(ALWAYS_SKILLS)
    for _, _, spec in enabled(cfg, reg):
        names += [s for s in spec.get("skills", []) if s not in names]
    return names


def skill_desc(name):
    p = os.path.join(ROOT, "skills_library", name, "SKILL.md")
    if not os.path.exists(p):
        return None
    m = re.search(r"^description:\s*(.+)$", open(p).read(), re.M)
    return (m.group(1).strip().strip('"') if m else "")[:140]


def install_skills(names):
    dst = os.path.join(ROOT, ".claude", "skills")
    os.makedirs(dst, exist_ok=True)
    marker = os.path.join(dst, ".from_library")
    old = set(open(marker).read().split()) if os.path.exists(marker) else set()
    for gone in old - set(names):
        shutil.rmtree(os.path.join(dst, gone), ignore_errors=True)
    done = []
    for n in names:
        src = os.path.join(ROOT, "skills_library", n)
        if os.path.isdir(src):
            shutil.rmtree(os.path.join(dst, n), ignore_errors=True)
            shutil.copytree(src, os.path.join(dst, n))
            done.append(n)
    open(marker, "w").write("\n".join(done) + "\n")
    return done


def render_claude_md(cfg, rows, skills):
    t = open(os.path.join(ROOT, "CLAUDE.md.template")).read()
    c = cfg["client"]
    conn = "| System | Status | MCP server |\n|---|---|---|\n" + "\n".join(f"| {l} | {s} | `{n}` |" for l, s, n, _ in rows)
    sk = "| Skill | When |\n|---|---|\n" + "\n".join(f"| `{n}` | {skill_desc(n) or ''} |" for n in skills)
    tasks = cfg.get("connectors", {}).get("tasks", "none")
    rep = {"{{client.name}}": c["name"], "{{client.operator}}": c.get("operator", "the operator"),
           "{{client.link_marker}}": c.get("link_marker") or c["slug"], "{{language_name}}": LANG.get(c.get("language", "en"), c.get("language", "English")),
           "{{approvers}}": " or ".join(c.get("approvers") or [c.get("operator", "the operator")]),
           "{{currencies}}": ", ".join(f"{m['code']} {m['currency']}" for m in cfg.get("markets", [])),
           "{{tasks_tool}}": f"{tasks} (server tasks-{c['slug']})" if tasks != "none" else "– (no task tool)",
           "{{connectors_table}}": conn, "{{skills_table}}": sk}
    for k, v in rep.items():
        t = t.replace(k, v)
    return t


def compile_all():
    bad = []
    for f in glob.glob(os.path.join(ROOT, "mcp", "*", "*.py")) + glob.glob(os.path.join(ROOT, "tools", "**", "*.py"), recursive=True):
        try:
            compile(open(f, encoding="utf-8").read(), f, "exec")
        except SyntaxError as e:
            bad.append(f"{os.path.relpath(f, ROOT)}:{e.lineno}: {e.msg}")
    return bad


def main():
    check, printing, render_only = "--check" in sys.argv, "--print-mcp" in sys.argv, "--render-mcp" in sys.argv
    cpath = os.path.join(ROOT, "client.json")
    if not os.path.exists(cpath):
        shutil.copy(os.path.join(ROOT, "client.example.json"), cpath)
        sys.exit("client.json created from client.example.json – fill it in and run setup.py again.")
    cfg, reg = load(cpath), load(os.path.join(ROOT, "connectors", "registry.json"))
    slug = cfg["client"]["slug"]
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]{1,30}", slug or "") or slug == "acme" and not (check or printing or render_only):
        sys.exit("client.json → client.slug must be the client's own short id (a-z, 0-9, -), not the example 'acme'.")
    ctx = Ctx(cfg, interactive=not (check or printing or render_only))
    servers, rows = build_mcp(cfg, reg, ctx)
    skills = skills_for(cfg, reg)

    if printing:
        masked = json.loads(json.dumps(servers))
        for s in masked.values():
            for k in s.get("env", {}):
                if re.search(r"TOKEN(?!_FILE)|SECRET|PASSWORD", k):
                    s["env"][k] = "<secret>"
        print(json.dumps({"mcpServers": masked}, indent=1, ensure_ascii=False))
        return

    print(f"\n{cfg['client']['name']} ({slug})\n")
    print(f"{'connector':24} {'status':11} server")
    for label, status, name, _ in rows:
        print(f"{label:24} {status:11} {name}")
    print("\nskills:", ", ".join(skills))

    if render_only:
        write_mcp(servers)
        print(f".mcp.json written ({len(servers)} servers)" + (f"; missing: {', '.join(dict.fromkeys(ctx.missing))}" if ctx.missing else ""))
        return

    if not check:
        write_mcp(servers)
        if os.path.isdir(os.path.join(ROOT, ".git")):
            os.system(f"git -C '{ROOT}' config core.hooksPath tools/git-hooks")
        open(os.path.join(ROOT, "CLAUDE.md"), "w").write(render_claude_md(cfg, rows, skills))
        if not os.path.exists(os.path.join(ROOT, "CLIENT.md")):
            t = open(os.path.join(ROOT, "CLIENT.md.template")).read()
            for k, v in {"{{client.name}}": cfg["client"]["name"], "{{client.slug}}": slug,
                         "{{client.operator}}": cfg["client"].get("operator", "")}.items():
                t = t.replace(k, v)
            open(os.path.join(ROOT, "CLIENT.md"), "w").write(t)
        done = install_skills(skills)
        print(f"\nwritten: .mcp.json ({len(servers)} servers, 0600), CLAUDE.md, CLIENT.md (kept if present), .claude/skills ({len(done)})")

    problems = list(dict.fromkeys(ctx.missing))
    if not os.path.exists(PY):
        problems.append("venv: python3 -m venv .venv && .venv/bin/pip install -r requirements.txt")
    if not os.path.exists(ADC) and any(c in cfg.get("connectors", {}) and cfg["connectors"][c] is True for c in ("google_ads", "ga4", "merchant_center", "bigquery")):
        problems.append("Google login: see docs/auth/google.md (gcloud auth application-default login …)")
    if os.path.isdir(SEC):
        loose = [f for f in os.listdir(SEC) if os.stat(os.path.join(SEC, f)).st_mode & (stat.S_IRGRP | stat.S_IROTH)]
        if loose:
            problems.append(f"secrets readable by others – chmod 600 secrets/{{{','.join(loose)}}}")
    problems += [f"does not compile: {b}" for b in compile_all()]
    print("\n" + ("All set. Open the folder in Claude Code and run /mcp to sign in to the hosted servers." if not problems
                  else "To do:\n  - " + "\n  - ".join(problems)))
    if check and problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
