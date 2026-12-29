---
name: deliver
description: Deliver approved design tasks or a bounded quick fix with fresh native agents and independent review.
---
Read `workflows/runtime.md` once through OH's resource entry. Apply its saved-work
entry and communication protocol before new work. For matching saved work, follow
`workflows/recovery.md`. A clear request from the verified owning conversation
continues the saved phase under its existing grant.

When the delivery still needs recovery after entry reconciliation, use the
shared **Continue**, **Start fresh**, and **Stop and take over** gate, including
when old native transcripts are unavailable. Present only the options returned
by the recovery helper. Do not ask the person to repair OH state.

If the subject is missing, discover relevant saved work before asking for it.

If a saved delivery from an earlier release already has a pending completed-task
review or correction, settle it in Deliver under its retained scope and remaining
allowance. Verify the actual candidate before fresh review. Complete a clean,
unchanged result without another commit, or finish a scoped correction through the
normal repair, review and completion path. Publication waits for resolution.

## 1. Select the work

Read `workflows/entry.md` and inspect its entry facts before readiness/blocker advice
or scope selection. Inspect the relevant plan on the reconciled checkout/base;
historical reports and local listing results alone are not current progress evidence.
For independent work on another branch, use its `workspace` save/switch/restore path
with the initiating request, then prepare with `keep_checkout: true` / `--keep-checkout`.
Do not carry unrelated uncommitted edits into the new task or ask a preservation question.

A number identifies a design, not a task. Name the actual task only after selection.
Interpret the requested work as follows:

- No arguments: first show relevant unfinished saved work. For matching work, read
  the recovery and decision references and prepare its Resume question before asking;
  never add a preliminary Resume question. Otherwise use `plans list` and show ready designs,
  unavailable reasons and limits. For concrete choices, call Claude `AskUserQuestion` or
  Codex Default mode `functions.request_user_input_async` to select a design or quick fix.
  Use ordinary chat for the description of a quick fix.
  For an approved-design choice, ask `Which approved design should OH deliver?`
  with design numbers as labels and names in descriptions. Keep that same question
  on its own line for the typed fallback and pass the actual answer locator.
  The empty invocation itself grants no continuation authority.
- A named approved design and optional track, given in prose or as a skill
  argument: check for matching saved work first. For a new delivery, use `scope prepare --doc NNNN
  [--track TRACK] --human <native-locator.json>` (Codex `scope_prepare`). The helper
  validates approval and selects the lowest-numbered eligible task at each step.
  Without a track, the configured batch can span the design. An explicit track
  limits selection to that track. Skip completed and explicitly blocked tasks,
  and include a dependent task only when all of its prerequisites are complete or
  earlier in the saved order. A merged earlier track does not finish the design
  while runnable work remains. Proceed under the invocation without asking again
  or building an arbitrary manifest.
- A bounded change in prose: first compare saved quick-fix scope and reports with
  the requested outcome; offer to resume the same work without requiring identical wording.
  For genuinely new work, inspect the relevant code and correct base, then prepare
  an external manifest of ordered tasks with `id`, `title`, `instructions` and optional
  `needs`. Preserve included original unreviewed edits in one coherent task; do not
  split an existing dirty change across partially completed repair tasks. Call
  `scope prepare <manifest.json>`. If it reports `execution_branch_required`, resolve
  the safe execution branch and reprepare there, preserving the included edits, before
  presenting approval; that preview has no approval offer. `keep_checkout` does not
  waive the base-branch guard. Then show
  the executable scope preview and finite task/review limits; do not spend a human
  answer on a preview that cannot enter delivery. Difficulty and model selection stay
  outside that manifest.
- Existing work: read its saved phase with `resume` and follow the current-owner
  or recovery path in `workflows/recovery.md`. Preserve the retained scope and
  remaining allowance. Never convert a preparation ID or agent text into human
  approval. A complete saved batch proceeds to its pending decision or publication step.

### Fixes from a review receipt

Only when the person asks Deliver to fix review findings, use the completed
standalone receipt they identify. For “my last review”, find the saved review in
`status --saved` and inspect its report with `resume --run ID` (Codex `resume`
with `run`, no human locator). Reading a receipt requires no transfer of ownership.
Clarify a genuinely ambiguous subject. Never start another review to locate one.

Check the requested findings against current code. Explain obsolete findings and
omit them. If nothing applicable remains, report that and finish. Otherwise use
the quick-fix path above, including any original changes that will be committed.
Describe only the requested applicable fixes in the manifest. After selecting the
execution branch, use the plugin launcher on either host with
`prepare <manifest.json> --review <review-run-id>` in place of ordinary scope
preparation. This binds the original evidence. If the working changes have drifted,
explain the mismatch and what needs a new review. Never silently substitute a
different receipt. Present one normal scope preview and wait for approval.
The receipt grants no edits and cannot replace fresh checks and workflow review.

## 2. Bind the required scope approval

Read `workflows/decisions.md` before presenting scope. For a quick fix, use Claude's
native plan viewer **Accept** or Codex Plan mode's native **Implement** when that plan
surface is available. Show the complete unchanged scope preview there and bind the
actual acceptance with `scope approve`. For a menu or chat reply, present the scope and its returned
`approval` choices using **Show the decision material** in `workflows/decisions.md`.
Retain the same decision identity. An initiating
human locator identifies the request and does not replace this scope acceptance.
For quick-fix menus, the returned **Approve fix** action accepts the shown scope; **Stop and take over**
records the refusal and ends the handoff. Bind approval with `scope approve`; bind refusal with `decision stop` using the original scope decision ID and no run argument.
Honor the saved labels of older prepared questions. For CI corrections, first complete
the authorized investigation described in `workflows/publication.md`; a preliminary
failure summary is not an established repair plan.
Revisions replace the unapproved preview and receive approval of the
new contents. Inspect original user edits and branch ownership; do not reset, stash,
rebase or switch branches to bypass a refusal. An explicit existing-PR correction
keeps that destination and original edits in scope rather than creating another PR.
If approval binding fails, repair the cause within this workflow; never substitute a
parent-authored fix or direct commit for the requested OH delivery.

## 3. Implement one task through its review loop

1. Admit and retain one assessment agent (`assessment`) for a newly selected task.
   Reuse its retained assessment for repairs; do not reassess to obtain another profile.
   A blocked or unfinished assessment does not select a profile. Repair recoverable
   execution prerequisites, retain the failed attempt and retry assessment within the
   existing scope; do not launch implementation from a source inspection failure.
2. Admit a fresh implementation agent (`implementation`) using that admission's actual
   model and effort. Launch, bind and await it through the shared native protocol.
   It owns implementation, self-review, `candidate`, `verify` and scoped check repairs.
3. Retain its terminal result. If the candidate and checks are ready, admit a fresh
   invariant reviewer agent (`review`), bind it, await it and retain its complete report.
   If required checks failed, apply "Failed required checks" in `workflows/runtime.md`.
   Continue useful authorized diagnosis and repairs with a fresh implementation agent,
   passing the retained evidence and specific next step. A worker finishing or suggesting
   an outside-scope repair is not itself a reason to ask for approval. At a concrete
   boundary, use the additional-repair decision below.
   An unfinished report after native cleanup follows this same fresh-author path.
   Preserve the candidate, usable checks and original report; the current authorized
   coordinator does not ask for Continue again merely to retain or finish its work.
4. Repair blocking families and accompanying concerns within scope, preserving every
   finding. Concern-only outcomes use the person's fix/accept decision. Reverify changes
   and use a fresh reviewer within the remaining allowance. Read the new implementation
   admission on each repair; repeated families can escalate its profile.
5. Complete only the exact reviewed candidate through `complete`, then select the next
   externally pending task inside the finite batch. No parallel implementation or
   parent-authored completion. A completed design admits no further implementation.

Read `workflows/findings.md` for outside-scope tracking in repo and private designs; a follow-up note
never becomes an executable task in the current approved batch. Preserve a successful
review when retaining notes externally; an actual design edit needs checks and fresh review.

### A required repair exceeds the task

Ordinary supporting repairs that preserve the approved outcome and acceptance coverage
belong to implementation, including repairs to tests or environment needed to verify it.
A pre-existing failure, an untouched file or a worker's scope opinion does not by itself
require another approval. Judge the necessary change against the actual project rules
and human authorization.

When a specific supporting repair genuinely needs additional authority, explain its
evidence, bounded change and why approval is needed. Prepare `decision-request approve-repair
--repair "<change, reason and limits>"` (MCP `decision_request`, kind `approve-repair`,
`repair` text). Present its returned **Approve repair and continue / Stop and take over** choices
with the repair contents using `workflows/decisions.md`. Bind the returned action with `decision`. Retain an active worker before presenting the decision.

After approval, admit a fresh implementation agent and continue the same task through
required checks, fresh review and completion. The original design, task list, dependencies
and remaining allowances stay intact; the approved repair accompanies the original scope
in author and reviewer packets. Earlier readiness remains in history. Stop and take
over stops the run and preserves local work and grants.

This decision cannot authorize a new product initiative, change project policy, waive
checks, add tasks, renew reviews or publish. A different product outcome belongs in the
project's planning process. An unavailable external prerequisite needs a precise remedy.
Offer a handoff only when requested or when progress is genuinely unavailable; never make
Stop the only route simply because OH needs additional repair approval. Do not replace an
active design with a combined quick-fix manifest: that starts separate work.

## 4. Continue or hand off

At a real batch, allowance or concern boundary, call Claude `AskUserQuestion`
or Codex Default mode `functions.request_user_input_async` once, following the
shared single-action and direct-reply paths. Follow
the shared completion checkpoint in `workflows/runtime.md` and the `continuation`
returned by `complete`, including its `next_action` for local-only work.
If PR preparation fails, repair it within the approved scope
or report the concrete unresolved step; never hide it behind a completion claim.
Continue approved work automatically inside its scope; routine failures need repair, not a
Retry menu. After a completed batch, use the complete Continue / Open PR / Stop and take
over checkpoint from `workflows/decisions.md`, keeping all available returned options.
At an exhausted review window, prepare `decision-request grant-review` without
`--rounds` unless the person explicitly requested another count. Follow
`workflows/decisions.md`; publication follows `workflows/publication.md`.
Report the actual review outcome and checks before the commit or publication decision.
