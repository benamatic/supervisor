# Live guest QA guide

Use this guide for any provider. Read the candidate-bound live environment
report before inspecting the application or choosing an observer. The report
records observations from the restricted session that will execute the test;
configuration and provider claims alone do not establish that a capability
works.

## Inspect and choose

1. Confirm the report's candidate and lease match the supplied acceptance
   requirement. Read the working launch method, verified inspection and input
   tools, observed actions, and unavailable capabilities.
2. Inspect the running application through the methods the report verified.
   Record the visible or accessible controls, their roles and current values,
   and any relevant application output. Use a screenshot or another verified
   inspection method when it adds evidence. For a non-text interface, use
   the suitable verified observation and input capability. For a CLI criterion,
   use a real invocation of the installed executable and observe its output,
   exit status or resulting application state.
3. Choose the smallest meaningful interaction that distinguishes the required
   behavior from a failure. State the initial state, intended action, expected
   result, and how you will measure it before authoring the observer.
4. Use only verified launch, inspection and input methods. The observer must
   operate the actual app and independently read its resulting state. A launch
   alone or a command that bypasses the interface does not prove GUI behavior.

## Measure and recover

Record the input, before state, action, after state, elapsed time and candidate
and lease identities. Keep the approved outcome fixed. If an action or locator
fails, capture the error and obtain a fresh live accessibility tree or screen
view before deciding what to try next. Use that new evidence to select a
supported action, retry in the same running app and lease, and record the new
observation and measured outcome. Do not preload a recovery locator or action
before the failure. Separate an observer/tool failure from a measured product
mismatch; route only a measured mismatch through the approved engineering
repair path.

Report any required capability absent from the environment report as a
blocker. Preserve the report, selection, observer, raw receipt and measured
result so a reviewer can inspect each record directly.

When `observer_isolation` is `host_qmp`, use the host visual job format: empty
`files` and `argv`, `mode: interactive`, and bounded `visual_actions` containing
visible-text clicks, supported typing and screen assertions. The final screen
assertion must match the observation. The host readiness report contains an
actual OCR screen after restricted launch. The click operation waits for the
unique visible word and retains its pre-action screenshot. Use the measured
initial screen to select the action and independently assert the required
result. The readiness report alone proves observation readiness only. Do not
request an in-guest interactive observer when the report says it is unavailable.
