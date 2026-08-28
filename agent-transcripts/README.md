# Agent transcripts

Raw Claude Code session logs (`.jsonl`) from building this project.
Not edited or curated — failures included, per the brief.

## How I worked

Phase-by-phase against a spec I wrote first (`SPEC.md`), with a
checkpoint I verified myself before the next phase started. Fresh
session per phase to control context. `CLAUDE.md` held the hard
constraints so they survived context resets.

## Four things that went wrong

**1. The corpus was A–C only.**
Ingestion took the first N episodes alphabetically. I only caught it
when a question about Superhuman returned a correct-but-useless
decline — the episode simply wasn't there. The system was right; the
corpus selection was an unconsidered default. Fixed with stride
sampling: every ⌊total/limit⌋th episode, same budget, A–Z coverage.

**2. The similarity floor was calibrated on too few samples.**
I set it at 0.60 from three queries per band. Five queries per band
moved the off-topic ceiling from 0.51 to 0.67 — the original number
was sampling luck. Re-calibrated to 0.70 and documented the thin
accept-side margin honestly rather than hiding it.

**3. An ingestion performance hypothesis, falsified twice.**
Ingest ran at ~1.5 chunks/sec. I guessed per-chunk embedding or
per-chunk commits. Profiling killed both — embedding is 98% of the
time and doesn't respond to batching or thread pinning. My second
guess was a WSL2 CPU cap; `nproc` returned 12. Both wrong. Documented
as a measured limitation with an unconfirmed int8/VNNI hypothesis
rather than a fix I couldn't verify.

**4. A verification step destroyed the demo corpus.**
Testing the startup-migration fix required wiping the schema, which
wiped a full-corpus ingest hours before the deadline. The agent
reported it clearly, which is why it was recoverable — but the
destructive step should have been flagged before it ran, not after.

## What I'd note about directing the agent

It caught things I got wrong: my Node.js warning for the Agent SDK
was based on the older package, and it verified the current one
bundles its binary rather than trusting my spec. It also flagged
that one of my rulings had lost its premise and should be revisited.
The useful pattern was making it report before changing anything —
most of the decisions above came from a report, not from code it
had already written.