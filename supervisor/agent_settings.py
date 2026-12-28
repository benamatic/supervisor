"""Operator-owned model presets, read afresh before each Codex invocation."""
import json
from pathlib import Path
import re

import governance


DEFAULT = {"model": "gpt-6-luna", "reasoning_effort": "medium"}
EFFORTS = ("none", "minimal", "low", "medium", "high", "xhigh", "max", "ultra", "persistent")
MODELS = ("gpt-6-luna", "gpt-6-sol", "gpt-6-astra", "gpt-6.1-sol", "gpt-6.1-terra",
          "gpt-6.2-sol", "gpt-6.2-astra", "gpt-6.3-astra", "gpt-5.6-luna",
          "gpt-5.6-sol", "gpt-5.6-terra")
# Each area shares a preset across its related execution phases.
AREAS = {
    "onboarding": ("Conversational intake", ("onboarding",)),
    "investigation": ("Source investigation", ("investigation",)),
    "engineering": ("Sprint Engineering", ("engineering",)),
    "qa": ("Independent functional QA", ("qa", "routed_qa")),
    "recovery": ("Blocker recovery", ("recovery",)),
}
PHASE_AREAS = {phase: area for area, (_, phases) in AREAS.items() for phase in phases}
LEGACY_AREAS = {"planning": "onboarding", "research": "investigation",
                "integration": "engineering", "break-fix": "engineering", "review": "engineering",
                "oversight_qa": "qa", "policy_propose": None, "policy_critic": None}


def migrate_areas(areas):
    """Map compatible old presets; conflicting overrides defer to default."""
    grouped = {}
    for name, preset in areas.items():
        if name not in AREAS and name not in LEGACY_AREAS:
            raise ValueError("Unknown agent area")
        area = LEGACY_AREAS.get(name, name)
        if area is not None:
            grouped.setdefault(area, []).append(preset)
    conflicts = [area for area, presets in grouped.items() if any(preset != presets[0] for preset in presets)]
    return {area: presets[0] for area, presets in grouped.items() if area not in conflicts}, conflicts



def path_for(profile):
    profile = Path(profile).resolve()
    return profile.with_name(profile.name + ".agent-settings.json")


def validate_preset(value):
    if not isinstance(value, dict) or set(value) != set(DEFAULT):
        raise ValueError("Each preset requires a model and reasoning effort")
    model, effort = value["model"], value["reasoning_effort"]
    if not isinstance(model, str) or not re.fullmatch(r"[a-zA-Z0-9][a-zA-Z0-9_.:-]{0,127}", model):
        raise ValueError("Enter a valid Codex model ID")
    if effort not in EFFORTS:
        raise ValueError("Invalid reasoning effort")
    return dict(value)


def validate(value):
    if not isinstance(value, dict) or set(value) != {"default", "areas"}:
        raise ValueError("Agent settings require a default preset and area overrides")
    areas = value["areas"]
    if not isinstance(areas, dict):
        raise ValueError("Unknown agent area")
    mapped, _ = migrate_areas(areas)
    return {"default": validate_preset(value["default"]),
            "areas": {area: validate_preset(preset) for area, preset in mapped.items()}}


def load(profile=None):
    if profile:
        try:
            with path_for(profile).open(encoding="utf-8") as file:
                return validate(json.load(file))
        except FileNotFoundError:
            pass
    return {"default": dict(DEFAULT), "areas": {}}


def save(profile, value):
    settings = validate(value)
    governance.atomic(path_for(profile), settings)
    return settings


def select(config, phase=None):
    settings = load(config.get("_config_path"))
    return settings["areas"].get(PHASE_AREAS.get(phase), settings["default"])


def view(settings):
    return {"settings": settings, "revision": governance.digest(settings),
            "recommended": DEFAULT, "models": MODELS, "efforts": EFFORTS,
            "areas": [{"id": area, "name": name, "phases": phases}
                      for area, (name, phases) in AREAS.items()]}
