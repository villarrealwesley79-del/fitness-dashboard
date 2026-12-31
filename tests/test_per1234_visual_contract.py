"""PER-1838: control feedback, responsive layout and accessible palette."""
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CSS = (ROOT / "static/css/style.css").read_text() + (ROOT / "static/css/app.css").read_text()
INDEX = (ROOT / "templates/index.html").read_text()
LOGIN = (ROOT / "templates/login.html").read_text()


def test_texture_is_limited_to_the_physical_switch():
    textured_rules = re.findall(r"([^{}]+)\{[^{}]*radial-gradient\(", CSS)
    assert [rule.strip() for rule in textured_rules] == [".switch-track::before"]
    for source in (CSS, LOGIN):
        for banned in ("linear-gradient(", "backdrop-filter", "background-clip: text", "text-fill-color"):
            assert banned not in source, banned


def test_duo_tokens_are_defined():
    root = CSS[CSS.index(":root {"):CSS.index("}", CSS.index(":root {"))]
    for token in ("--paper: #f2f4f3", "--card: #ffffff", "--ink: #151b1e", "--stone: #505d62", "--forest: #096e69", "--action: #ff773f", "--hairline: #dce2df"):
        assert token in root, token


def test_workout_fill_is_reserved_for_training_actions():
    rules = re.findall(r"([^{}]+)\{[^}]*var\(--action\)", re.sub(r"/\*.*?\*/", "", CSS, flags=re.S))
    assert rules
    for selector in rules:
        names = {s.strip().split(":")[0] for s in selector.split(",")}
        assert names <= {"#btn-start-workout", "#btn-start-workout-2", "#btn-adjust-start-workout", "#btn-complete-workout"}, selector


def test_focus_motion_and_hit_area_rules_exist():
    assert ":focus-visible { outline: 2px solid var(--ink)" in CSS
    assert "@media (prefers-reduced-motion: reduce)" in CSS
    assert re.search(r"button, select, summary, input[^{]*\{ min-height: 44px; \}", CSS)
    assert ":focus-visible" in LOGIN


def test_navigation_pairs_icons_and_labels_and_keeps_its_hooks():
    assert 'aria-controls="more-tabs"' in INDEX
    for tab in ("dashboard", "vitals", "workout", "log", "history", "body", "stats", "settings"):
        assert f'id="tab-btn-{tab}"' in INDEX and f'data-tab="tab-{tab}"' in INDEX
        tab_button = INDEX.split(f'id="tab-btn-{tab}"', 1)[1].split("</button>", 1)[0]
        assert "{{ icon(" in tab_button and 'class="tab-lbl"' in tab_button
    assert 'role="tablist"' in INDEX


def test_muscle_recovery_levels_stay_distinct():
    backgrounds = [re.search(rf"\.mr-{level}\s*\{{[^}}]*background:\s*([^;]+);", CSS).group(1) for level in ("recovered", "mild", "moderate", "high", "severe")]
    assert len(set(backgrounds)) == 5, backgrounds


def test_selected_wearable_provider_stands_out():
    selected = re.search(r"\.open-wearables-provider-btn\.is-selected\s*\{([^}]*)\}", CSS).group(1)
    assert "border-color: var(--ink)" in selected and "box-shadow: inset 0 0 0 1px var(--ink)" in selected

def test_text_contrast_on_new_solid_surfaces():
    def luminance(token):
        color = re.search(rf"--{token}: #([0-9a-f]{{6}});", CSS)[1]
        def linear(index):
            channel = int(color[index:index + 2], 16) / 255
            return channel / 12.92 if channel <= .04045 else ((channel + .055) / 1.055) ** 2.4
        return sum(weight * linear(i * 2) for i, weight in enumerate((.2126, .7152, .0722)))

    pairs = [(fg, bg) for fg in ("ink", "stone", "forest", "error", "warn", "good", "signal-ink")
             for bg in ("card", "paper")] + [("ink", "action"), ("card", "ink")]
    for fg, bg in pairs:
        low, high = sorted([luminance(fg), luminance(bg)])
        assert (high + .05) / (low + .05) >= 4.5, (fg, bg)
