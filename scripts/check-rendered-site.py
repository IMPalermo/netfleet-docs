"""Check rendered NetFleet content without contacting external sites."""

import json
import sys
from dataclasses import dataclass, field
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote, urlsplit


@dataclass
class Page(HTMLParser):
    anchors: set[str] = field(default_factory=set)
    links: set[str] = field(default_factory=set)
    quizzes: list[str] = field(default_factory=list)
    quiz_widgets: int = 0
    captured: list[str] | None = None

    def __post_init__(self):
        super().__init__(convert_charrefs=True)

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if values.get("id"):
            self.anchors.add(values["id"])
        if tag == "a":
            if values.get("name"):
                self.anchors.add(values["name"])
            if values.get("href"):
                self.links.add(values["href"])
        if "data-nf-quiz" in values:
            self.quiz_widgets += 1
        if tag == "script" and "data-quiz-questions" in values:
            self.captured = []

    def handle_endtag(self, tag):
        if tag == "script" and self.captured is not None:
            self.quizzes.append("".join(self.captured))
            self.captured = None

    def handle_data(self, data):
        if self.captured is not None:
            self.captured.append(data)


def quiz_count(content):
    items = json.loads(content)
    if not isinstance(items, list) or not items:
        raise ValueError("quiz must be a non-empty list")
    for number, item in enumerate(items, 1):
        if not isinstance(item, dict):
            raise ValueError(f"question {number}: expected an object")
        options, answer = item.get("options"), item.get("answer")
        if (
            not all(isinstance(item.get(key), str) and item[key].strip()
                    for key in ("question", "explanation"))
            or not isinstance(options, list)
            or len(options) < 2
            or not all(isinstance(option, str) and option.strip() for option in options)
            or type(answer) is not int
            or not 0 <= answer < len(options)
        ):
            raise ValueError(f"question {number}: invalid question, options, answer or explanation")
    return len(items)


def check_site(root):
    pages, problems = {}, []
    quiz_total = question_total = link_total = 0
    for path in sorted(root.rglob("*.html")):
        if path.relative_to(root).parts[0] == "site_libs":
            continue
        page = Page()
        page.feed(path.read_text(encoding="utf-8"))
        page.close()
        pages[path.resolve()] = page
        if page.quiz_widgets != len(page.quizzes):
            problems.append(f"{path.relative_to(root)}: interactive quiz container/data mismatch")
        for raw in page.quizzes:
            try:
                question_total += quiz_count(raw)
                quiz_total += 1
            except ValueError as exc:
                problems.append(f"{path.relative_to(root)}: {exc}")

    for path, page in pages.items():
        for link in sorted(page.links):
            try:
                parsed = urlsplit(link)
            except ValueError:
                problems.append(f"{path.relative_to(root)}: malformed URL {link!r}")
                continue
            if parsed.scheme or parsed.netloc:
                continue
            name = unquote(parsed.path)
            # Absolute links across the GitHub Pages origin belong to other sites
            # unless they explicitly target this repository's hosted subpath.
            if name in ("/netfleet-docs", "/netfleet-docs/"):
                target = root / "index.html"
            elif name.startswith("/netfleet-docs/"):
                target = root / name.removeprefix("/netfleet-docs/")
            elif name.startswith("/"):
                continue
            else:
                target = path.parent / name if name else path
            target = target.resolve()
            if target.is_dir():
                target /= "index.html"
            link_total += 1
            fragment = unquote(parsed.fragment)
            if not target.is_relative_to(root) or not target.is_file():
                problems.append(f"{path.relative_to(root)}: missing local target {link!r}")
            elif fragment and target in pages and fragment not in pages[target].anchors:
                problems.append(f"{path.relative_to(root)}: missing anchor {link!r}")

    if root / "index.html" not in pages:
        problems.append("Rendered site homepage is missing.")
    if not quiz_total:
        problems.append("No embedded interactive quizzes survived rendering.")
    print(f"Rendered: {len(pages)} HTML pages, {link_total} internal link references, "
          f"{quiz_total} quizzes and {question_total} questions.")
    for problem in problems:
        print(problem, file=sys.stderr)
    return not problems


if __name__ == "__main__":
    if len(sys.argv) != 2:
        raise SystemExit("usage: python3 scripts/check-rendered-site.py _site")
    raise SystemExit(not check_site(Path(sys.argv[1]).resolve()))
