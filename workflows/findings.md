## Outside-scope follow-ups

Standalone Review ends with a receipt listing all findings. Never offer routing or
repairs there. Apply the following policy to Deliver, Design and Propose.
Retaining the reviewer result already saves every finding durably. Show the open
follow-ups and their actual destinations in the final report and on continuation;
use the existing run index, not a new backlog database or only a PR footnote.

Historical diagnostics keep original reports and report-local positions without
merging them into a new verdict. The fresh reviewer investigates relevant prior
blockers on the current candidate and reports unresolved current problems in its own
receipt. Its current verdict and existing human dispositions govern readiness;
none rewrites old findings or invents their acceptance. Missing optional archives
are labelled unavailable, not a reason to stop otherwise verified work.

Diagnostic-only scope observations remain visible as saved historical references.
`finding-track` continues to track the actual retained scope findings of its selected
review, with its existing attempt-wide effect. A fresh review may report a still-relevant
scope observation for that route. An old destination never automatically applies to
newly attached diagnostics from the same attempt.

Use ordinary conversation and native tools for tracking instructions. If a decision
is useful, offer context-appropriate choices such as Add a follow-up to this design,
Create or link a GitHub issue, or Keep in saved follow-ups. There is no mandatory
routing menu. Report retained follow-ups without posting an optional question that
would keep ready work waiting. Ask only when a requested tracking action needs a real
decision or missing authority. For concrete choices call Claude `AskUserQuestion`
or Codex Default mode `functions.request_user_input_async`, following the shared
waiting and direct-reply rules. Honor an existing explicit preference without asking again. GitHub
tracking may find an appropriate existing issue or create one under explicit or standing
human authority; do not require the person to predict an existing issue URL. Record the
resulting URL with `finding-track ID --destination <issue-url>` (Codex:
`finding_track` with `destination: {"issue": "<issue-url>"}`) without another routing
approval. The CLI also accepts a JSON destination file for saved-follow-up, design
or issue destinations. Recording a URL grants no permission to create an issue or fix it.

For Deliver with a mutable repo or private design, related future work can be quoted
in its `## Open review scope` section using `finding-track`. This is a follow-up note,
not a new approved task. If the work belongs to an existing future task, identify that
relationship instead of duplicating it. Adding executable tasks or expanding requirements
goes through Design/Propose and the appropriate approval; it cannot alter the admitted
task list, grant more tasks, or silently reopen a frozen design.

For a supporting repair needed to finish the current unfinished delivery task, use
the deliver skill's `approve-repair` decision only if existing authority does not cover
it. This supplements that task without adding tasks or changing its product outcome.
Retain the original finding and its classification; subsequent approval and fresh
review establish what was authorized and addressed.

During scoped blocker repair, the default tracking helper can append notes to the
mutable delivery design before the next candidate/check/review. An already successful
exact-candidate review is preserved: the default retains the follow-up externally
instead of editing its reviewed design. If the person chooses an actual document edit,
include that changed document in checks and a fresh review before completion. Explain
that effect before making the choice. Never spend another review merely to file a note
when keeping it in saved follow-ups satisfies the person's request.

Design and approved Propose additions can use a mutable design in their configured
repo/private designs folder for informational notes, within the current initiative.
Material additions still need the existing refinement/approval process. Frozen designs,
correction runs, quick fixes without a design and standalone reviews keep findings in
saved follow-ups or an authorized issue; offer a separate Design/Propose follow-up when
appropriate. No destination decision blocks an otherwise ready scoped task.

