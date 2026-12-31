"""FIT-149, PER-1838. Never imply an exercise zone from a resting pulse."""
from pathlib import Path


def test_vitals_cold_open_has_no_invented_zone_and_an_empty_weekly_average():
    # test_fit264_frontend_runtime also paints real readings then clears them.
    template = (Path(__file__).resolve().parents[1] / "templates/index.html").read_text()
    assert 'id="v-hr-zone"' not in template
    assert "Fat burn" not in template
    assert 'id="v-rhr-week">--</span>' in template
    assert 'id="v-rhr-week-sub"></div>' in template
