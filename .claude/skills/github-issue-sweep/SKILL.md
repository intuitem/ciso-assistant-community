---
name: github-issue-sweep
description: Sweep the open GitHub issues of intuitem/ciso-assistant-community and sort them into three code-grounded clusters - (1) quick wins with the exact file:line to change, (2) already fixed on main and closable, with evidence and a closing-comment draft, (3) shared root causes/topics where one fix closes several issues. Use when the user asks to "sweep / triage / cluster the GitHub issues", "what issues can we close", "find quick wins in the issues", "which issues share a root cause", or to refresh a previous sweep.
---

# GitHub issue sweep

Read-only analysis. Never comment on, label or close issues unless the user asks in that turn.

## 1. Pull

```bash
S=<scratchpad>
gh issue list --state open --limit 500 \
  --json number,title,labels,createdAt,updatedAt,comments,body > $S/issues.json
```

Split into N batches (N = ceil(count/21), max 4), round-robin so old and new issues mix:

```bash
python3 - "$S" N <<'EOF'
import json,sys
S,N=sys.argv[1],int(sys.argv[2]); iss=json.load(open(f"{S}/issues.json"))
for k in range(N):
    with open(f"{S}/batch{k}.txt","w") as f:
        for i in iss[k::N]:
            f.write(f"=== #{i['number']} | {i['title']} | labels={','.join(l['name'] for l in i['labels'])} | created={i['createdAt'][:10]}\n{(i['body'] or '')[:2500]}\n--- comments:\n")
            for c in i['comments']: f.write(f"[{c['author']['login']} {c['createdAt'][:10]}] {c['body'][:800]}\n")
            f.write("\n")
EOF
```

If a previous sweep exists (`.backlog/github_issue_sweep_*.md`), diff issue numbers against it: report what closed since, and only re-ground issues that are new or had activity (`updatedAt` after the last sweep date). Carry the rest forward.

## 2. Ground (parallel agents, one per batch)

Spawn one `general-purpose` agent per batch in a single message. Brief (adapt the path):

> Triage open GitHub issues for CISO Assistant (cwd = repo root; backend/, frontend/, backend/library/libraries/). READ-ONLY. Input: `<batch file>`. For EACH issue, ground it in code (grep/read) and history (`git log --oneline -S<symbol>`, `git log --grep`, `gh pr list --state merged --search "<keywords>"`, `gh pr list --state merged --search "#NNN"`). Classify:
> - FIXED: resolved on main. Needs a merged PR/commit and/or current code (file:line). Draft a one-line closing comment.
> - QUICK_WIN: ≲50 lines, 1-3 files, no real migration, no design decision. Give file:line and the change in 1-2 sentences.
> - PUSHBACK: cheap to build but should not be built as asked (adds a control to a shared screen for one requester, duplicates info shown elsewhere, conflicts with an existing pattern, or the ask is a workaround for a real need). Give the one-line product reason and the alternative (existing feature to point to, or a reshaped fix). Check every would-be QUICK_WIN for this first.
> - THEME: shares a root cause/topic with others. Name the cause and the shared code location.
> - OTHER: big feature / product decision / needs reporter info / not reproducible. One-line reason.
> An issue can be QUICK_WIN plus a theme tag. No FIXED without concrete evidence; no QUICK_WIN without the code location. Framework requests: check `ls backend/library/libraries | grep`.
> Output one line per issue: `#NNN | CLASS | theme | evidence | action`, then candidate themes with issue numbers.

## 3. Consolidate

- Merge themes across batches. Same root cause = same theme even when the surface differs (e.g. assets list vs incidents list losing filters → one table-state fix). Keep a theme only if it holds ≥2 issues and has a nameable shared fix point; otherwise fold the issue back into QUICK_WIN or OTHER.
- Spot-check every FIXED claim yourself (open the PR or the cited line) before reporting. A wrong close costs more than a missed one.
- Spot-check the top quick wins' file:line too.
- Rank themes by issue count × user pain (bugs > requests), then by how central the shared fix point is.

## 4. Report

Save to `.backlog/github_issue_sweep_<YYYY-MM-DD>.md` (untracked; never commit it) with:

1. **Quick wins** table: issue, title, file:line, fix sketch.
2. **Already fixed → close** table: issue, evidence (PR#/commit/file:line), closing comment draft.
3. **Push back** table: issue, ask, product reason, suggested reply or reshaped fix. The user decides these; never build them unasked.
4. **Shared root causes** sections: theme name, issues, root cause, shared fix point, rough size.
4. **Other**: one line each, grouped by reason (feature, needs info, library request, deployment support).
5. Footer: sweep date, open-issue count, issues carried forward without re-grounding.

In chat, give the three clusters briefly with `file:line` citations. Offer to close the FIXED ones (post the comment + close) only after the user confirms each batch.
