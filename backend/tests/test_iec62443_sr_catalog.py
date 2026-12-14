"""Catalog completeness for IEC 62443-3-3 security requirements seed."""
from app.init_data.init_security_requirements import SECURITY_REQUIREMENTS_DATA
from app.init_data.iec62443_re_texts import RE_TEXTS


def _sr_ids():
    return [
        r["requirement_id"]
        for r in SECURITY_REQUIREMENTS_DATA
        if r.get("requirement_category") == "SR"
    ]


def test_security_requirements_seed_has_52_srs():
    ids = _sr_ids()
    assert len(ids) == 52
    assert len(set(ids)) == 52


def test_sr_2_13_present_in_seed():
    assert "SR 2.13" in _sr_ids()


def test_sr_1_10_and_fr4_titles_match_iec_62443_3_3():
    by_id = {r["requirement_id"]: r for r in SECURITY_REQUIREMENTS_DATA}
    assert by_id["SR 1.10"]["title"] == "Authenticator feedback"
    assert by_id["SR 1.10"]["min_security_level"] == 1
    assert by_id["SR 4.2"]["title"] == "Information persistence"
    assert by_id["SR 4.2"]["applies_to_assets"] is True
    assert by_id["SR 4.2"]["applies_to_conduits"] is False
    assert by_id["SR 4.3"]["title"] == "Use of cryptography"
    joined_1_10 = " ".join(RE_TEXTS["SR 1.10"].values()).lower()
    joined_4_2 = " ".join(RE_TEXTS["SR 4.2"].values()).lower()
    joined_4_3 = " ".join(RE_TEXTS["SR 4.3"].values()).lower()
    assert "biometr" not in joined_1_10
    assert "cryptograph" not in joined_4_2
    assert "purge" in joined_4_2
    assert "cryptograph" in joined_4_3


def test_re_texts_cover_all_52_srs():
    """Every SR in the seed has RE levels 1–4 with normative-style texts."""
    sr_ids = set(_sr_ids())
    assert set(RE_TEXTS.keys()) == sr_ids
    for sr_id in sr_ids:
        assert set(RE_TEXTS[sr_id].keys()) == {1, 2, 3, 4}
        for level in range(1, 5):
            assert RE_TEXTS[sr_id][level].strip()
