"""Recherches suivies et decouverte des filtres."""

import lbc
import pytest

from leboncoin_mcp import watches
from leboncoin_mcp.formatting import discover_filters
from leboncoin_mcp.leboncoin import Criteria, LeboncoinError

from .conftest import make_raw_ad


@pytest.fixture(autouse=True)
def state_in_tmp(monkeypatch, tmp_path):
    """Les suivis s'ecrivent dans un dossier jetable, jamais chez l'utilisateur."""
    monkeypatch.setenv("LBC_STATE_DIR", str(tmp_path))


def ad(ad_id, price_cents=15000, published="2026-09-01 10:00:00", **extra):
    return lbc.Ad._build(
        make_raw_ad(ad_id=ad_id, price_cents=price_cents, first_publication_date=published, **extra),
        client=None,
    )


# ----------------------------------------------------------------- suivis


def test_a_remonte_ad_is_not_reported_as_new():
    """Une annonce remontee par son vendeur garde sa date de publication : elle
    ne doit pas passer pour une nouveaute."""
    watch = watches.Watch(criteria=Criteria(query="switch"), created=watches.now())
    watch.remember([ad(1, published="2026-09-01 10:00:00")])

    vieille = ad(2, published="2026-08-01 09:00:00")
    recente = ad(3, published="2026-09-02 09:00:00")

    assert not watch.is_new(vieille)
    assert watch.is_new(recente)


def test_already_seen_ad_is_not_new():
    watch = watches.Watch(criteria=Criteria(query="switch"), created=watches.now())
    connue = ad(1)
    watch.remember([connue])
    assert not watch.is_new(connue)


def test_price_drop_is_detected_once():
    watch = watches.Watch(criteria=Criteria(query="switch"), created=watches.now())
    watch.remember([ad(1, price_cents=20000)])

    drops = watch.remember([ad(1, price_cents=15000)])
    assert len(drops) == 1
    assert drops[0]["old_price"] == 200.0

    # Au second passage au meme prix, plus rien a signaler.
    assert watch.remember([ad(1, price_cents=15000)]) == []


def test_price_rise_is_not_a_drop():
    watch = watches.Watch(criteria=Criteria(query="switch"), created=watches.now())
    watch.remember([ad(1, price_cents=15000)])
    assert watch.remember([ad(1, price_cents=20000)]) == []


def test_oldest_seen_ads_are_forgotten(monkeypatch):
    monkeypatch.setattr(watches, "MAX_SEEN", 3)
    watch = watches.Watch(criteria=Criteria(query="switch"), created=watches.now())
    watch.remember([ad(i) for i in range(1, 6)])
    assert len(watch.seen) == 3
    assert "1" not in watch.seen and "5" in watch.seen


def test_watch_survives_a_save_and_reload():
    watches.create("switch", Criteria(query="switch oled"), [ad(1), ad(2)])

    rechargee = watches.get("switch")
    assert rechargee.criteria.query == "switch oled"
    assert len(rechargee.seen) == 2


def test_delete_returns_what_remains():
    for name in ("velo", "switch"):
        watches.create(name, Criteria(query=name), [])
    assert watches.delete(" switch ") == ["velo"]
    with pytest.raises(LeboncoinError, match="velo"):
        watches.delete("switch")


def test_an_existing_watch_is_never_overwritten():
    watches.create("switch", Criteria(query="switch"), [ad(1)])
    with pytest.raises(LeboncoinError, match="delete_watch"):
        watches.create(" switch ", Criteria(query="autre"), [])
    assert watches.get("switch").criteria.query == "switch"


def test_a_watch_deleted_during_a_check_stays_deleted():
    watch = watches.create("switch", Criteria(query="switch"), [])
    watches.delete("switch")
    watches.update("switch", watch)
    assert watches.load() == {}


@pytest.mark.parametrize("content", ["{", "[]", '{"watches": {"a": {}}}', '{"watches": {"a": 1}}'])
def test_corrupted_state_file_is_explained(tmp_path, content):
    (tmp_path / "watches.json").write_text(content, encoding="utf-8")
    with pytest.raises(LeboncoinError, match="illisible"):
        watches.load()


def test_unknown_watch_names_the_existing_ones():
    watches.create("switch", Criteria(query="switch"), [])
    with pytest.raises(LeboncoinError, match="switch"):
        watches.get("velo")


def test_empty_name_is_refused():
    with pytest.raises(LeboncoinError, match="vide"):
        watches.create("  ", Criteria(query="switch"), [])


def test_no_state_file_means_no_watches():
    assert watches.load() == {}


# ------------------------------------------------------- filtres avances


def attribute(key, value, label, values=None, values_label=None):
    att = {"key": key, "value": value, "value_label": label, "generic": True}
    if values is not None:
        att |= {"values": values, "values_label": values_label}
    return att


def test_quantities_become_a_range_and_codes_an_enum():
    ads = [
        lbc.Ad._build(
            make_raw_ad(
                ad_id=i,
                attributes=[
                    attribute("mileage", str(km), f"{km} km"),
                    attribute("fuel", code, label),
                ],
            ),
            client=None,
        )
        for i, (km, code, label) in enumerate(
            [(45000, "2", "Diesel"), (80000, "1", "Essence"), (120000, "2", "Diesel")]
        )
    ]
    found = discover_filters(ads)["filters"]

    assert found["mileage"]["type"] == "range"
    assert (found["mileage"]["min"], found["mileage"]["max"]) == (45000, 120000)

    assert found["fuel"]["type"] == "enum"
    assert found["fuel"]["values"] == {"2": "Diesel", "1": "Essence"}
    assert found["fuel"]["seen_in"] == 3


def test_noise_attributes_are_left_out():
    found = discover_filters([ad(1)])["filters"]
    assert "condition" in found
    assert "profile_picture_url" not in found
    assert "negotiation_cta_visible" not in found


def test_sample_size_is_reported():
    assert discover_filters([ad(1), ad(2)])["sample_size"] == 2
    assert discover_filters([])["filters"] == {}
