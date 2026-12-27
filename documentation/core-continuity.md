# Core continuity

The coordinator owns dispatch, canonical promotion and durable state. Engineering
and research workers operate on owned stages. Independent QA owns observed user
acceptance. A successful ordinary engineering task does not require a semantic
Independent QA call.

## Task decisions

`agency.continuation_decision` projects the next action from the approved task,
current evidence, blockers and repair budget. `eligible` uses that decision for
dispatch and exposes it in the inspection packet. Dependencies and resource
readiness remain inputs to the existing task preparation path. The coordinator
records the projection with its queue. Stop and reconciliation retain ownership
of in-flight effects.

`behavior_redesign.history` verifies failure evidence and task lineage.
Architectural recovery uses the existing research, review, synthesis and design
review roles. An exhausted task can receive a reviewed bounded strategy before
another engineering attempt. A task in an approved plan may also declare
`maintenance` with `kind` set to `architecture` and a substantive `rationale`.
This schedules a proactive architectural review within the same approved scope,
dependencies and acceptance obligations. Ordinary tasks do not recursively create
maintenance assignments.

The functional contract is reconstructed from actual callers, observations,
requirements and security boundaries. A reviewed design must map each assigned
requirement and criterion, preserve scope and dependencies, and identify proof,
compatibility and failure handling. The coordinator binds identity metadata.
Engineering must implement the design and the applicable checks must pass.
Changing authority requires the reviewed plan migration path.

## Responsibility review

Previously task eligibility and packet preparation both enforced repair limits,
and dispatch could leave exhausted work waiting for an operator. The shared
decision removes the second limit check. Failure evidence and architectural
review remain separate from execution authority. The QA coverage owner filters
only compiler-derived internal engineering obligations from user scenarios while
retaining confirmed and platform-derived obligations. Final release revalidates
the exact candidate and independent observations. The inspection projection
derives requirement proof from that gate without a second approval ledger.

Review the matched measurements and remaining hotspot dispositions in the
v0.3.13 proof ledger. Full S315-19 review remains a v0.3.15 obligation.
