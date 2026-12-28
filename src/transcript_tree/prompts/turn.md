Distill this single bounded turn window for fast human scanning (e.g. commit
context cards) and FTS search:

- Start with 1 crisp lead sentence stating what was asked and what changed or
  was decided, naming key files or tools.
- If multiple distinct changes or findings occurred, add a blank line followed
  by 1–3 short `- ` bullets (one concrete outcome per bullet). No headings,
  preamble, or backticks around tags.
- If — and only if — the window contains a concrete decision, rejection,
  correction, hypothesis, or open question worth carrying forward, add a blank
  line and append at most 2 claim lines using one of the statuses observed,
  decided, rejected, inferred, tentative, superseded, or open, naming why we
  hold that stance (test, file, commit, operator statement, or unverified):
Claim decided: keep the shared journal instead of splitting per agent — basis: graph_journal_lock_edges.py serializes writes.
Skip routine tool output and mundane edits.
