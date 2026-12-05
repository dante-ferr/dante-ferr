"""Rewrites the marked blocks of README.md from public GitHub data."""
import html, json, os, re, sys, urllib.error, urllib.request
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
    readme.write_text(text)


if __name__ == "__main__":
    main()
