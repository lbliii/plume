"""Read GitHub review evidence. This job never checks out or runs the application."""

import json
import os
import re
import subprocess
import sys


def github(path, *, pages=False):
    options = ["--paginate", "--slurp"] if pages else []
    return json.loads(subprocess.check_output(["gh", "api", *options, path], text=True))


def reviewer(repo, pr, command, api=github):
    comments = api(f"repos/{repo}/issues/{pr}/comments?per_page=100", pages=True)
    for page in reversed(comments):
        for comment in reversed(page):
            user = comment.get("user") or {}
            if user.get("type") != "User" or (comment.get("body") or "").strip() != command:
                continue
            login = user["login"]
            permission = api(f"repos/{repo}/collaborators/{login}/permission")
            if permission["permission"] in {"write", "admin", "maintain"}:
                return login
    return None


def decide(env, summary, api=github):
    if env["CAPTURE"] != "success" or env["VERDICT"] not in {"matched", "changed"}:
        print(
            "Visual capture failed. Check the comparison logs. Approval cannot waive this.",
            file=summary,
        )
        return False
    if env["VERDICT"] == "matched":
        print("The captured screens match the pull request base.", file=summary)
        return True

    repo = env["GITHUB_REPOSITORY"]
    head = env["HEAD_SHA"]
    pr, artifact, run = (int(env[k]) for k in ("PR_NUMBER", "ARTIFACT_ID", "GITHUB_RUN_ID"))
    if not re.fullmatch(r"[a-f0-9]{40}", head) or min(pr, artifact, run) < 1:
        raise ValueError("Missing review identity")
    # A new capture creates a different immutable artifact, even on the same commit.
    command = f"/approve-theme {head} {artifact}"
    link = f"https://github.com/{repo}/actions/runs/{run}/artifacts/{artifact}"
    print(f"## [Download visual changes]({link})\n", file=summary)
    print(
        "Extract the archive and open **index.html**. Review each marked screen and its difference view.\n",
        file=summary,
    )
    if login := reviewer(repo, pr, command, api):
        print(f"@{login} accepted these screenshots for this revision.", file=summary)
        return True

    print(
        "If intentional, a maintainer with write access can comment the following line on this PR, "
        "then choose **Re-run failed jobs**. A new capture needs fresh approval.\n",
        file=summary,
    )
    print(f"`{command}`\n", file=summary)
    print("Or run this after reviewing the report.\n", file=summary)
    print(
        f"```sh\ngh pr comment {pr} -R {repo} --body '{command}' && gh run rerun {run} -R {repo} --failed\n```",
        file=summary,
    )
    return False


if __name__ == "__main__":
    with open(os.environ["GITHUB_STEP_SUMMARY"], "a") as summary:
        if not decide(os.environ, summary):
            sys.exit("Visual review required. See the job summary.")
