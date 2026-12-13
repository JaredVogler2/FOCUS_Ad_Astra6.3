"""Policy flags only. FOCUS reads also work with the optional league absent."""


def capabilities(settings, bundle):
    disabled = {"enabled": False, "player_cards": False}
    if not settings.gridiron_enabled:
        return disabled
    try:
        from focus.gridiron.policy import GridironPolicy
    except ModuleNotFoundError as error:
        if error.name in ("focus.gridiron", "focus.gridiron.policy"):
            return disabled
        raise
    policy = GridironPolicy.from_policy(bundle)
    fixture = settings.mode == "fixture"
    if not policy.enabled or not (fixture or policy.live_confirmed):
        return disabled
    return {
        "enabled": True,
        "player_cards": (
            policy.player_cards_fixture_synthetic_enabled
            if fixture
            else policy.player_cards_enabled and policy.player_cards_confirmed
        ),
    }
