"""Built-in Engineering team templates. The approved project keeps its adopted copy."""


def _step(phase, role, responsibility):
    return dict(phase=phase, role=role, responsibility=responsibility)


DEFAULT_TEAM = {
    "methodology": "Small working increments, simplest useful delivery first.",
    "workflow": [
        _step("plan", "Engineer", "Organize the approved criteria."),
        _step("build", "Engineer", "Implement and check the assigned behavior."),
    ],
}


def _method(name, summary, plan, build, *, planner, builder, research=None, advice=None,
            review=None, feedback=False):
    # Preserve the methodology text used by previously saved teams.
    methodology = "\n".join([name, summary, "Planning — " + plan, "Implementation — " + build])
    steps = []
    if research:
        steps.append(_step("research", *research))
    steps.append(_step("plan", planner, plan))
    if advice:
        steps.append(_step("advise", *advice))
    steps.append(_step("build", builder, build))
    if review:
        steps.append(_step("review", *review))
    return dict(name=name, summary=summary, team=dict(methodology=methodology, workflow=steps),
                feedback_each_unit=feedback)


METHODS = [
    dict(name="Default", summary=DEFAULT_TEAM["methodology"], team=DEFAULT_TEAM, feedback_each_unit=False),
    _method(
        "Agile",
        "Deliver the most valuable usable change first.",
        "Order small end-to-end features by user value and dependencies.",
        "Demonstrate each increment and use measured feedback to propose changes to remaining work.",
        planner="Feature planner", builder="Increment developer", feedback=True),
    _method(
        "Waterfall",
        "Design the solution up front and follow a dependency order.",
        "Map the full scope, interfaces and dependencies before sequencing work from foundations to integration.",
        "Settle the design before coding, verify each completed stage and trace integration results to the requirements.",
        planner="Systems architect", builder="Implementation engineer",
        review=("Integration reviewer", "Check the completed stage against its interfaces and dependencies.")),
    _method(
        "Iterative",
        "Improve a working version through successive passes.",
        "Start with a runnable baseline and group the remaining criteria into successive refinements.",
        "Measure the baseline, refine the assigned behavior and compare the result with earlier passes.",
        planner="Iteration planner", builder="Developer",
        review=("Regression reviewer", "Check that the refinement preserves earlier working behavior."), feedback=True),
    _method(
        "Scrum",
        "Organize a prioritized backlog around sprint goals.",
        "Group related criteria into small sprints. Give each sprint one goal and a demonstrable increment.",
        "Work toward the sprint goal, check the definition of done against the assigned criteria and report impediments and lessons.",
        planner="Backlog planner", builder="Developer",
        advice=("Sprint facilitator", "Surface dependencies and impediments to the sprint goal. Keep scope fixed."),
        feedback=True),
    _method(
        "Kanban",
        "Keep one item in progress and finish it before pulling another.",
        "Order small independently deliverable items by readiness, priority and dependencies.",
        "Finish the current item, surface blockers early and record what is ready for handoff. Avoid starting unrelated work.",
        planner="Flow planner", builder="Developer"),
    _method(
        "Lean",
        "Deliver value with fewer handoffs and less rework.",
        "Find the shortest delivery path for every approved outcome. Group related work to remove redundant steps.",
        "Reuse proven components, make the smallest complete change and verify it at the source. Preserve every required check.",
        planner="Value stream planner", builder="Delivery engineer"),
    _method(
        "Spiral",
        "Address the highest risks in repeated cycles.",
        "Order work by technical risk and dependencies. Name the uncertainty each cycle must resolve.",
        "Compare alternatives, test the riskiest assumption with a bounded experiment, then implement and verify the complete increment.",
        research=("Risk analyst", "Rank the uncertainties that could prevent delivery and suggest bounded experiments."),
        planner="Cycle planner", builder="Prototype engineer",
        review=("Risk reviewer", "Check whether the increment resolves the chosen risk."), feedback=True),
    _method(
        "V-Model",
        "Pair design decisions with verification at each level.",
        "Map requirements to acceptance checks, system design to integration checks and components to unit checks.",
        "Define expected results before coding. Verify from components through integration and trace each result to its criterion.",
        planner="Systems designer", builder="Implementation engineer",
        advice=("Verification designer", "Pair the assigned design with observable component and integration checks."),
        review=("Traceability reviewer", "Identify any assigned requirement lacking implementation or supporting checks.")),
    _method(
        "Extreme Programming (XP)",
        "Use test-first development and frequent integration.",
        "Split behavior into small testable stories with clear examples and minimal dependencies.",
        "Write a failing test, make it pass, then refactor. Integrate frequently and rerun the relevant checks after each change.",
        planner="Story planner", builder="Driver",
        advice=("Test designer", "Identify a small failing example for each assigned behavior."),
        review=("Navigator", "Review the change and its tests for missed cases and refactoring opportunities."),
        feedback=True),
    _method(
        "DevOps",
        "Build repeatable delivery and operational checks into each change.",
        "Pair each feature with applicable build, configuration, observability and rollback checks.",
        "Automate reproducible local builds and tests. Verify startup and recovery where applicable. Deployment and external actions require explicit authority.",
        planner="Delivery planner", builder="Build engineer",
        review=("Operations reviewer", "Check reproducibility, startup and recovery within approved local boundaries.")),
]


def feedback_each_unit(team):
    name = team["methodology"].splitlines()[0]
    return any(m["name"] == name and m["feedback_each_unit"] for m in METHODS)
