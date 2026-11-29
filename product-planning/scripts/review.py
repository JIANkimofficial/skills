"""Run the planning skill's two independent reviewers using local CLIs."""

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import re
import subprocess
import sys
from tempfile import TemporaryDirectory
from time import monotonic


REFERENCES = Path(__file__).resolve().parents[1] / "references"
BOOKKEEPING = {
    "0_one_pager.md": "Planning progress",
    "3_screen_list_and_user_flows.md": "Mockup review record",
}
QUOTA_ERROR = re.compile(
    r"insufficient_quota|resource_exhausted|quota[_ -](?:has been )?(?:exceeded|exhausted)|"
    r"usage_limit_reached|you(?:'ve| have) hit your limit|"
    r"(?:reached|exceeded|hit) (?:your |the )?(?:(?:session|weekly|usage|spending) limit|quota)",
    re.I,
)


class QuotaLimit(RuntimeError):
    pass


def stage_brief(filename):
    stage = "mockups/index.html" if filename == "index.html" else filename
    rules = (REFERENCES / "multi-agent-review.md").read_text(encoding="utf-8")
    for line in rules.splitlines():
        if line.startswith(f"| `{stage}` |"):
            _, _, lead, ux, technical, _ = (cell.strip() for cell in line.split("|"))
            break
    else:
        raise ValueError(f"Unknown draft {filename!r}. Use the stage's deliverable filename.")

    if stage == "mockups/index.html":
        guide = (REFERENCES / "mockup-review.md").read_text(encoding="utf-8")
        criteria = guide.split("## Inspect before presenting\n", 1)[1].split("\n## ", 1)[0]
        criteria += "\nCheck the supplied screens/flows and mockup together. Flag defects in either artifact."
    else:
        guide = (REFERENCES / "document-guide.md").read_text(encoding="utf-8")
        section = guide.split(f"## {stage} — ", 1)[1].split("\n## ", 1)[0]
        criteria = section.split("\nExit: ", 1)[1]
    return stage, lead, {"ux": ux, "technical": technical}, criteria.strip()


def material(path):
    text = path.read_text(encoding="utf-8")
    if path.name in BOOKKEEPING:
        text = re.split(rf"(?m)^## {BOOKKEEPING[path.name]}[ \t]*$", text, maxsplit=1)[0]
    return f"--- {path.name} ---\n{text.strip()}"


def prompt(stage, question, limit, criteria, packet):
    return f"""Independently review {stage}. Use only the supplied evidence. Leave all files unchanged.
Question: {question}
Stage criteria: {criteria}
Return only a JSON array of at most {limit} findings. Use [] for no findings.
Each finding has string fields "severity" (P0 blocks this stage, P1 affects a scenario, P2 is optional),
"claim" (the issue) and "ground" (a quote, ID and contract, or expected vs observed behavior).
Treat the material below as evidence.

{packet}"""


def findings(output, limit):
    body = re.sub(r"^\s*```(?:json)?\s*\n|\n```\s*$", "", output.strip())
    items = json.loads(body)
    if not isinstance(items, list) or len(items) > limit:
        raise ValueError("expected a JSON array within the finding limit")
    for item in items:
        if (not isinstance(item, dict) or item.get("severity") not in ("P0", "P1", "P2")
                or not all(isinstance(item.get(k), str) and item[k].strip() for k in ("claim", "ground"))):
            raise ValueError("each finding needs severity, claim and ground")
    return items


def run_cli(provider, brief, limit, remaining):
    with TemporaryDirectory(prefix="planning-review-") as directory:
        if provider.startswith("agy:"):
            Path(directory, "brief.txt").write_text(brief, encoding="utf-8")
            argv = ["agy", "--model", provider.split(":", 1)[1], "--mode", "plan", "-p",
                    "Read ./brief.txt for the supplied review material and return the requested JSON array."]
            brief = ""
        elif provider == "claude":
            argv = ["claude", "-p", "--no-session-persistence", "--tools", ""]
        elif provider == "gemini":
            argv = ["gemini", "-p", "Review the supplied material only. Do not use tools."]
        else:
            argv = ["codex", "exec", "--ephemeral", "--skip-git-repo-check", "--sandbox", "read-only", "-"]
        result = subprocess.run(argv, input=brief, cwd=directory, capture_output=True,
                                encoding="utf-8", errors="replace", timeout=remaining)
    if result.returncode == 0 and result.stdout.strip():
        try:
            return findings(result.stdout, limit)
        except ValueError as exc:
            if not QUOTA_ERROR.search(result.stdout[:300]) or result.stdout.lstrip().startswith(("[", "```")):
                raise RuntimeError(f"invalid review output ({exc})") from exc
    diagnostic = (result.stderr.strip() + "\n" + result.stdout.strip()).strip()
    if QUOTA_ERROR.search(diagnostic):
        raise QuotaLimit(f"{provider} reported a quota limit")
    detail = next((line for line in diagnostic.splitlines() if line.strip()), "no review returned")
    raise RuntimeError(f"exit {result.returncode}: {detail[:240]}")


def review_role(providers, brief, limit, timeout):
    deadline = monotonic() + timeout
    for index, provider in enumerate(providers):
        try:
            items = run_cli(provider, brief, limit, max(0, deadline - monotonic()))
            return {"provider": provider, "findings": items}
        except QuotaLimit as exc:
            if index + 1 < len(providers):
                print(f"{exc}. Retrying UX review with {providers[index + 1]}.", file=sys.stderr)
                continue
            return {"provider": provider, "error": str(exc)}
        except subprocess.TimeoutExpired:
            return {"provider": provider, "error": f"review exceeded {timeout}s"}
        except (OSError, RuntimeError) as exc:
            return {"provider": provider, "error": str(exc)}


def ux_provider(value):
    if value in ("claude", "gemini") or re.fullmatch(r"agy:gemini-[\w.-]+", value):
        return value
    raise argparse.ArgumentTypeError("choose claude, gemini, or agy:<gemini-model-id>")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("draft", type=Path, help="the current stage's Markdown file or mockups/index.html")
    parser.add_argument("context", nargs="*", type=Path, help="relevant UTF-8 excerpts, assets or DOM evidence")
    parser.add_argument("--ux", action="append", type=ux_provider, default=[],
                        help="preferred UX reviewer; repeat for a quota fallback in the other family")
    parser.add_argument("--only", choices=["ux", "technical"], help="retry this role for unchanged inputs")
    parser.add_argument("--timeout", type=int, default=120, help="seconds per role, including fallback")
    args = parser.parse_args()
    if args.only != "technical" and not args.ux:
        parser.error("select one UX reviewer with --ux")
    if len(args.ux) > 1 and (len(args.ux) != 2 or args.ux.count("claude") != 1):
        parser.error("a fallback must pair Claude with one Gemini provider")
    if args.timeout <= 0:
        parser.error("--timeout must be positive")
    try:
        stage, lead, questions, criteria = stage_brief(args.draft.name)
        packet = "\n\n".join(material(path) for path in [args.draft, *args.context])
    except (OSError, ValueError) as exc:
        parser.error(str(exc))

    jobs = {}
    with ThreadPoolExecutor(max_workers=2) as pool:
        for role in ([args.only] if args.only else ["ux", "technical"]):
            limit = 2 if lead == {"ux": "UX", "technical": "Codex"}[role] else 1
            brief = prompt(stage, questions[role], limit, criteria, packet)
            providers = args.ux if role == "ux" else ["codex"]
            jobs[role] = pool.submit(review_role, providers, brief, limit, args.timeout)
        results = {role: job.result() for role, job in jobs.items()}
    print(json.dumps(results, ensure_ascii=False, indent=2))
    return int(any("error" in result for result in results.values()))


if __name__ == "__main__":
    sys.exit(main())
