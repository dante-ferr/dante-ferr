"""Rewrites the marked blocks of README.md from public GitHub data."""
import base64, html, json, os, re, sys, urllib.error, urllib.parse, urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CFG = json.loads((ROOT / "scripts/config.json").read_text())
USER = CFG["user"]


def request(url, method="GET"):
    headers = {"User-Agent": "profile-readme"}
    token = os.environ.get("GITHUB_TOKEN")
    if token and url.startswith("https://api.github.com/"):
        headers["Authorization"] = f"Bearer {token}"
    return urllib.request.urlopen(urllib.request.Request(url, headers=headers, method=method), timeout=30)


def api(path):
    with request("https://api.github.com/" + path) as r:
        return json.load(r)


def repos():
    found, page = [], 1
    while batch := api(f"users/{USER}/repos?per_page=100&page={page}"):
        found += batch
        page += 1
    return found


def image(repo):
    """.github/preview.* in the project repo, else assets/<repo>.jpg here."""
    for ext in ("png", "jpg", "gif"):
        url = f"https://raw.githubusercontent.com/{USER}/{repo['name']}/{repo['default_branch']}/.github/preview.{ext}"
        try:
            request(url, "HEAD").close()
            return url
        except urllib.error.HTTPError as e:
            if e.code != 404:
                raise
    local = f"assets/{repo['name']}.jpg"
    return local if (ROOT / local).exists() else None


def projects(all_repos):
    order = CFG["order"]
    chosen = [r for r in all_repos if CFG["topic"] in r.get("topics", []) and not r["private"]]
    chosen.sort(key=lambda r: (order.index(r["name"]) if r["name"] in order else len(order), r["name"]))
    cells = []
    for r in chosen[: CFG["max_projects"]]:
        title = html.escape(CFG["titles"].get(r["name"], r["name"]))
        url = html.escape(r["html_url"])
        lines = ['<td width="50%" valign="top">']
        if src := image(r):
            lines.append(f'<a href="{url}"><img src="{html.escape(src)}" alt="{title} screenshot" width="100%"></a>')
        lines.append(f'<h3><a href="{url}">{title}</a></h3>')
        if r["description"]:
            lines.append(f"<p>{html.escape(r['description'])}</p>")
        if (home := r["homepage"] or "").startswith("https://"):
            label = "crates.io" if "crates.io" in home else "Try it online"
            lines.append(f'<p><a href="{html.escape(home)}">{label}</a></p>')
        cells.append("\n".join(lines + ["</td>"]))
    if not cells:
        return None
    rows = ["<tr>\n" + "\n".join(cells[i : i + 2]) + "\n</tr>" for i in range(0, len(cells), 2)]
    return "<table>\n" + "\n".join(rows) + "\n</table>"


def pull_requests():
    items = api(f"search/issues?q=is:pr+is:merged+is:public+author:{USER}+-user:{USER}&per_page=100")["items"]
    found = {}
    for item in items:
        name = item["repository_url"].split("/repos/")[1]
        if name not in CFG["exclude_prs_from"]:
            found.setdefault(name, []).append(item["number"])
    links = []
    for name, numbers in sorted(found.items()):
        refs = ", ".join(f"[#{n}](https://github.com/{name}/pull/{n})" for n in sorted(numbers))
        links.append(f"[{name.split('/')[1]}](https://github.com/{name}) ({refs})")
    return "- Merged open source pull requests: " + "; ".join(links) if links else None


ICONS = "https://raw.githubusercontent.com/marwin1991/profile-technology-icons/refs/heads/main/icons/"
# icon file -> (label, GitHub language names, dependency names in manifests)
TECH = {
    "python": ("Python", ["Python"], []),
    "typescript": ("TypeScript", ["TypeScript"], []),
    "javascript": ("JavaScript", ["JavaScript"], []),
    "rust": ("Rust", ["Rust"], []),
    "c": ("C", ["C"], []),
    "c++": ("C++", ["C++"], []),
    "java": ("Java", ["Java"], []),
    "php": ("PHP", ["PHP"], []),
    "solidity": ("Solidity", ["Solidity"], []),
    "bash": ("Bash", ["Shell"], []),
    "lua": ("Lua", ["Lua"], []),
    "html": ("HTML", ["HTML"], []),
    "css": ("CSS", ["CSS"], []),
    "sass": ("Sass", ["SCSS", "Sass"], ["sass"]),
    "latex": ("LaTeX", ["TeX"], []),
    "jupyter_notebook": ("Jupyter", ["Jupyter Notebook"], ["jupyter"]),
    "react": ("React", [], ["react"]),
    "next_js": ("Next.js", [], ["next"]),
    "node_js": ("Node.js", [], ["express", "@types/node"]),
    "express": ("Express", [], ["express"]),
    "tailwind_css": ("Tailwind CSS", [], ["tailwindcss"]),
    "material_ui": ("Material UI", [], ["@mui/material"]),
    "mongodb": ("MongoDB", [], ["mongoose", "mongodb"]),
    "postgresql": ("PostgreSQL", [], ["pg", "psycopg2", "psycopg2-binary"]),
    "redis": ("Redis", [], ["redis", "ioredis"]),
    "fastapi": ("FastAPI", [], ["fastapi"]),
    "tensorflow": ("TensorFlow", [], ["tensorflow"]),
    "numpy": ("NumPy", [], ["numpy"]),
    "pandas": ("pandas", [], ["pandas"]),
    "docker": ("Docker", ["Dockerfile"], []),
    "gml": ("GameMaker (GML)", ["Game Maker Language"], []),
    "assembly": ("Assembly", ["Assembly"], []),
    "git": ("Git", [], []),
    "linux": ("Linux", [], []),
    "arch_linux": ("Arch Linux", [], []),
}
MANIFESTS = re.compile(r"(^|/)(package\.json|pyproject\.toml|requirements[^/]*\.txt|environment\.ya?ml)$")


def dependencies(name, text):
    if name.endswith("package.json"):
        data = json.loads(text)
        return {*data.get("dependencies", {}), *data.get("devDependencies", {})}
    # python manifests: a name at the start of a line, list item or quoted string
    return {m.lower() for m in re.findall(r"""(?m)(?:^\s*(?:-\s*)?|["'])([A-Za-z][A-Za-z0-9_.-]*)""", text)}


def detect(all_repos):
    """Number of own public repositories in which each technology shows up."""
    count = dict.fromkeys(TECH, 0)
    for r in all_repos:
        if r["private"] or r["fork"] or not r["size"]:
            continue
        base = f"repos/{USER}/{r['name']}"
        total = api(f"{base}/languages")
        # ignore tiny leftovers (under 2% of the repository)
        langs = {k for k, v in total.items() if v >= 0.02 * sum(total.values())} | ({"Dockerfile"} & set(total))
        deps = set()
        tree = api(f"{base}/git/trees/{r['default_branch']}?recursive=1")["tree"]
        paths = [t["path"] for t in tree if "node_modules/" not in t["path"]]
        for path in [p for p in paths if MANIFESTS.search(p)][:12]:
            url = f"https://raw.githubusercontent.com/{USER}/{r['name']}/{r['default_branch']}/{urllib.parse.quote(path)}"
            try:
                with request(url) as f:
                    deps |= dependencies(path, f.read().decode("utf-8", "replace"))
            except (urllib.error.HTTPError, ValueError) as e:
                print(f"skipped {r['name']}/{path}: {e}")
        for key, (_, languages, packages) in TECH.items():
            if langs & set(languages) or deps & set(packages):
                count[key] += 1
    return count


def icon(key, size):
    label = TECH[key][0]
    return f'<img src="{ICONS}{key}.png" alt="{label}" title="{label}" width="{size}">'


NO_ICON = {"gml", "assembly"}


GROUPS = {
    "Languages": ["python", "typescript", "javascript", "rust", "c", "c++", "java", "php", "solidity", "gml",
                  "assembly", "bash", "lua", "html", "css", "sass", "latex"],
    "Frameworks and libraries": ["react", "next_js", "express", "fastapi", "tailwind_css", "material_ui",
                                 "tensorflow", "numpy", "pandas"],
    "Platforms and tools": ["node_js", "docker", "mongodb", "postgresql", "redis", "jupyter_notebook", "git",
                            "linux", "arch_linux"],
}


def icon_data(key):
    """Small local copy of the icon, so the chart stays light."""
    return "data:image/png;base64," + base64.b64encode((ROOT / f"assets/icons/{key}.png").read_bytes()).decode()


def chart(count):
    """One card per group; bars are repositories per technology."""
    hide = CFG["toolbox"]["hide"]
    groups = {title: sorted((k for k in keys if count[k] and k not in hide), key=lambda k: -count[k])
              for title, keys in GROUPS.items()}
    groups = {t: keys for t, keys in groups.items() if keys}
    top = max(count.values())
    height = 100 + 30 * max(map(len, groups.values()))
    out, label = [], []
    for col, (title, keys) in enumerate(groups.items()):
        x = col * 288
        out.append(f'<rect x="{x + .5}" y=".5" width="273" height="{height - 31}" rx="12" fill="#0d1117" stroke="#30363d"/>'
                   f'<text x="{x + 18}" y="31" class="h">{title}</text>')
        for i, k in enumerate(keys):
            y, name, v = 52 + 30 * i, TECH[k][0].replace("GameMaker (GML)", "GML"), count[k]
            label.append(f"{name} {v}")
            if k in NO_ICON:
                out.append(f'<rect x="{x + 18}" y="{y}" width="20" height="20" rx="5" fill="#21262d"/>'
                           f'<text x="{x + 28}" y="{y + 14}" text-anchor="middle" class="s">{name[0]}</text>')
            else:
                out.append(f'<image x="{x + 18}" y="{y}" width="20" height="20" href="{icon_data(k)}"/>')
            out.append(f'<text x="{x + 46}" y="{y + 14}">{html.escape(name)}</text>'
                       f'<rect x="{x + 142}" y="{y + 7}" width="90" height="6" rx="3" fill="#21262d"/>'
                       f'<rect class="b" x="{x + 142}" y="{y + 7}" width="{max(6, 90 * v / top):.0f}" height="6" rx="3" fill="url(#g)"/>'
                       f'<text x="{x + 256}" y="{y + 14}" text-anchor="end" class="s">{v}</text>')
    svg = (f'<svg xmlns="http://www.w3.org/2000/svg" width="850" height="{height}" viewBox="0 0 850 {height}" role="img" '
           f'aria-label="Public repositories per technology: {html.escape(", ".join(label))}">'
           '<style>text{font:13px -apple-system,"Segoe UI",Helvetica,Arial,sans-serif;fill:#c9d1d9}'
           '.h{font-weight:700;fill:#f0f6fc}.s{font-size:12px;fill:#8b949e}'
           '.b{transform-box:fill-box;transform-origin:left;animation:g 1s ease-out}@keyframes g{from{transform:scaleX(0)}}'
           '@media (prefers-reduced-motion:reduce){.b{animation:none}}</style>'
           '<defs><linearGradient id="g"><stop stop-color="#1f6feb"/><stop offset="1" stop-color="#79c0ff"/></linearGradient></defs>'
           + "".join(out)
           + f'<text x="425" y="{height - 9}" text-anchor="middle" class="s">Number of my public repositories using each technology · updated weekly</text></svg>')
    (ROOT / "assets/tech-chart.svg").write_text(svg + "\n")


def toolbox(all_repos):
    cfg = CFG["toolbox"]
    count = detect(all_repos)
    print("detected:", {k: v for k, v in count.items() if v})
    main = [k for k in cfg["main"] if k not in cfg["hide"]]
    chart(count)
    other = sorted((k for k in TECH if (count[k] or k in cfg["extra"]) and k not in main + cfg["hide"] and k not in NO_ICON),
                   key=lambda k: -count[k])
    lines = ['<div align="center">', "<p><b>Main stack</b></p>", "<p>"] + [icon(k, 48) for k in main] + ["</p>"]
    if other:
        lines += ["<p><sub>Also used</sub></p>", "<p>"] + [icon(k, 28) for k in other] + ["</p>"]
    lines += ['<img src="assets/tech-chart.svg" alt="Chart of public repositories per technology" width="100%">', "</div>"]
    return "\n".join(lines)


def replace(text, key, block):
    pattern = rf"(<!-- {key}:start -->\n).*?(\n<!-- {key}:end -->)"
    if not re.search(pattern, text, re.S):
        sys.exit(f"marker '{key}' not found in README.md")
    if block is None:  # nothing found: keep what is already there
        print(f"{key}: no data, left unchanged")
        return text
    return re.sub(pattern, lambda m: m[1] + block + m[2], text, flags=re.S)


def main():
    all_repos = repos()
    if len(sys.argv) > 1:  # local preview: simulate repo fields from a JSON file
        fake = json.loads(Path(sys.argv[1]).read_text())
        for r in all_repos:
            r.update(fake.get(r["name"], {}))
    readme = ROOT / "README.md"
    text = readme.read_text()
    text = replace(text, "projects", projects(all_repos))
    text = replace(text, "prs", pull_requests())
    text = replace(text, "toolbox", toolbox(all_repos))
    readme.write_text(text)


if __name__ == "__main__":
    main()
