# ADR-0000: Record architecture decisions

- **Status:** Accepted
- **Date:** 2026-12-29

## Context

Until this log was started, the project's design history lived in one long
file, `DECISIONS.md`. It mixed decisions with hardware findings, measurements,
debugging notes and status reports. At about 700 lines it was hard to tell
which decision was current, when it was made, and what it replaced. Some
passages still described plans that had been dropped.

Most of the code is written with AI coding agents (see `docs/security.md`). An agent
starts each session with no memory of earlier reasoning, and a human
contributor arriving later is in the same position. Both need a short, dated
statement of each decision and its reasons, so that they neither accept a
decision blindly nor reverse it blindly.

An architecture decision record is the established way to provide that. The
definitions this project adopts are:

- An **architectural decision** is "a justified design choice that addresses a
  functional or non-functional requirement that is architecturally
  significant" ([adr.github.io](https://adr.github.io/)).
- An **architecture decision record (ADR)** "captures a single AD and its
  rationale". The collection of ADRs in a project is its **decision log**
  (same source).
- A decision is **architecturally significant** when it affects "the structure,
  non-functional characteristics, dependencies, interfaces, or construction
  techniques" of the system (Michael Nygard, "Documenting Architecture
  Decisions", 2011).

Nygard's article also supplies the format: a short text file per decision, kept
in the repository, with a fixed set of sections.

## Decision

We will keep an architecture decision log in `docs/adr/`, using Nygard's
format.

**One decision per file.** Files are named `NNNN-short-title.md`. Numbers
are assigned in sequence starting at 0000 and are never reused.

**Every ADR has these sections:**

| Section | Contents |
|---|---|
| Title | The number and a short phrase naming the decision. |
| Status | One of the values below, plus the date the decision was made. |
| Context | The forces at play: technical facts, constraints, and what was tried. Stated neutrally. |
| Decision | What we will do, in full sentences and active voice ("We will …"). |
| Consequences | What follows from the decision: the good, the bad and the neutral. |
| Implementation | Where the decision lives in the code, which tests cover it, and any gap between the decision and the code. |

The first five sections are Nygard's. Implementation is this project's
addition.

**The Implementation section describes the code as built.** It starts with
the commit it was checked against, then lists:

- the files, functions and constants that carry out the decision, by name and
  without line numbers;
- the tests that cover it, or a statement that there are none;
- **Gaps:** places where the code does less than, more than, or something
  different from the decision.

A decision that was never built says "Not implemented". A Proposed ADR may
leave the section out until work starts.

**Status values:**

| Status | Meaning |
|---|---|
| Proposed | Written down but not yet agreed. |
| Accepted | Agreed and in force. |
| Deprecated | No longer applies, and nothing replaced it. |
| Superseded by ADR-NNNN | Replaced by a later decision. |

**ADRs are not rewritten when a decision changes.** A new ADR records the new
decision, and the old one has its status changed to "Superseded by ADR-NNNN".
The old text stays, because it is still useful to know what was once decided
and why. Corrections of fact and typos may be made in place.

**The Implementation section is the exception: it is kept current.** It
describes the code, not the decision, so it is edited in place whenever the
code it names moves, and its commit line is updated to match. Closing a gap
means changing the code and then removing the gap from the list. If the code
departs from the decision on purpose, that is a new decision and needs a new
ADR.

**ADRs are short.** One or two pages, in full sentences, written for a reader
who has none of the context the author had.

**The index is `docs/adr/README.md`.** Each new ADR adds a row to it.

**The log replaces `DECISIONS.md`.** That file was deleted on 2026-12-29, once
its decisions and the findings worth keeping had been moved into the records.
Design rationale is not kept anywhere else. Code comments and other documents
point to the record that holds it. The last committed version of the old file
can be read with `git show 4adadd6:DECISIONS.md`.

**When to write one.** Write an ADR when a change meets the significance test
above: for example a new dependency, a change to a file format or an API, a
change to how the system is deployed, or the rejection of an obvious
alternative that someone is likely to propose again. A bug fix that changes no
design does not need one.

**Retroactive records.** ADR-0001 to ADR-0022 were reconstructed on 2026-12-29
from the git history up to commit `4adadd6` and from `DECISIONS.md`. They
differ from ordinary ADRs in three ways:

- **Date** is when the decision was made, taken from the commit that
  introduced it. **Recorded** is when the ADR was written.
- **Sources** lists the commits and `DECISIONS.md` sections the ADR was
  reconstructed from. The sections are those of the file at commit `4adadd6`.
- A **History** section appears where a decision was adjusted before this log
  existed. Those adjustments are folded into one ADR instead of being split
  into a chain of superseded records.

The Implementation sections of ADR-0001 to ADR-0022 were written on the same
day and checked against the same commit, `4adadd6`.

ADRs written from now on do not need the Recorded line or a History section.

## Consequences

- A reader can find the current decision on a topic, with its reasons, in one
  short file.
- Replaced decisions stay visible, with a pointer to what replaced them.
- Writing an ADR is a small extra step for each significant change. If the
  step is skipped, the log falls behind the code and loses its value.
- The retroactive ADRs are reconstructions. Where the history records no
  reason for a change, the ADR says so and does not supply one.
- A reader can go from a decision to the code and tests that carry it out,
  and can see where the two disagree.
- An Implementation section goes stale when code changes and the section is
  not updated. Its commit line shows how old the check is. It names
  functions, not line numbers, so that small edits do not invalidate it.
- There is one design record. Measurements, findings and recipes that used
  to sit in `DECISIONS.md` now live in the Context or Consequences of the
  record they belong to. A few records are longer than two pages as a result.
- Some of the old file was not carried over: status reports, the phase plan,
  descriptions of the web UI that the code now states, and site notes with no
  decision behind them. They remain in the git history.

## Implementation

As of 2026-12-29. The log has not been committed yet.

- The log is `docs/adr/`: the index in `README.md` and one file per record.
- `DECISIONS.md` is deleted. The root `README.md` and `AGENTS.md` point to
  this directory, and the comments in the code that used to cite the old file
  cite a record instead.
- There is no tooling. Records are numbered and indexed by hand, and nothing
  checks that the index matches the files or that cross-references resolve.
- **Tests:** none.
- **Gaps:** none known.

## References

- Michael Nygard, "Documenting Architecture Decisions", 15 November 2011.
  <https://cognitect.com/blog/2011/11/15/documenting-architecture-decisions>
- ADR GitHub organization, "Architectural Decision Records".
  <https://adr.github.io/>
