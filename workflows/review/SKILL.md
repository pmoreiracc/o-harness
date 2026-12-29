---
name: review
description: Independently inspect work from any source and return a read-only review receipt.
---
Read `workflows/runtime.md` once through OH's resource entry. Apply its saved-work
entry and communication protocol before new work. For a matching unfinished run,
follow `workflows/recovery.md` and continue from the phase returned by the selected action.
In a new conversation, offer that choice before resuming an unfinished review.
A saved delivery alone requires no Resume choice for review.
If the subject is missing, discover relevant saved work before asking for it.
When Start fresh is selected, bind that menu answer with `decision restart` on
the saved review run. Use the returned review phase to admit a fresh reviewer;
do not call the new-review entry or `prepare` again. The old attempt remains
history, and OH settles it before the new reviewer starts.
If the person says Stop while a reviewer is running, cancel that child and bind
the same native Stop input with `decision stop` on the saved review run. Check
that OH reports `stopped` before saying the review is stopped. Stopping the
child alone leaves the OH run open; never treat it as the completed Stop.

Terminal feedback is a completed report. An explicit new review uses a fresh agent;
preserve underlying workflow work when selecting standalone feedback or returning to it.

## 1. Resolve the review subject

Resolve the person’s subject with targeted reads. If several concrete subjects match,
call Claude `AskUserQuestion` or Codex Default mode `functions.request_user_input_async`
with those choices. Selectors are `changes`,
`tree`, `paths <relative paths>`, `commit <ref>`, `range <base> <head>` or
`task <id>` for completed unpublished delivery work. A design number is not a task
number. For a task, inspect its recorded commit and task requirements, excluding
later work. Review a merged change as a commit or range. All selectors use the same
standalone path. No prior OH work is required for non-task selectors.

Keep the checkout as found, including on restart and resume. Inspect the bound
snapshot and Git objects without switching branches or restoring parked edits.
Never require plans, a delivery scope or configured project checks to start review.

## 2. Bind, launch and retain

Call `review --human <locator.json> [-- <selector...>]` as one direct Claude OH
launcher call after writing the native locator with a file tool; do not prepend
shell aliases or another command. In Codex use `review` with selector arguments
and the native locator. A host permission denial is technical: retry the direct
call under the same request and check saved status before reporting a blocker.
Next call `attempt admit review` and inspect its attempt ID, configured
profile and bounded request packet. Only then launch the native invariant reviewer
with that packet; bind its child identity with `attempt bind`, wait and retain its
complete original report. A reviewer launched before OH admission cannot produce
an OH review receipt; do not report its output as the saved review.
Inspect the supplied subject without running project checks or changing files.

## 3. Return the receipt and finish

Read the retained result and link the Markdown file in `review_receipt`
(`review.md` in the attempt's evidence directory). Keep `result.json` as
machine-readable evidence. Report the exact
subject and revision, the verdict, each finding's severity, evidence and recommended
correction, and any limits. Distinguish incomplete evidence from a clean result.

This is the end of every standalone review, including blockers and concerns.
Do not offer repairs, prepare scope, request a disposition, route findings, edit,
commit, publish or return to a delivery checkpoint. Never count this receipt as
a workflow review round or as authorization for further work.
