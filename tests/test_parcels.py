"""Tests for safe SEUR normalisation."""

from custom_components.seur.const import ParcelStatus
from custom_components.seur.parcels import (
    build_history,
    format_dimensions,
    map_event_status,
    map_parcel_status,
    normalize_parcel,
    parse_iso,
    to_iso_timestamp,
)

from .payloads import DELIVERED_CODE, shipment


def test_maps_all_observed_codes():
    assert map_parcel_status("SX010") is ParcelStatus.REGISTERED
    assert map_parcel_status("SX001") is ParcelStatus.IN_TRANSIT
    assert map_parcel_status("LI567") is ParcelStatus.IN_TRANSIT
    assert map_parcel_status("LO001") is ParcelStatus.IN_TRANSIT
    assert map_parcel_status("SW189") is ParcelStatus.IN_TRANSIT
    assert map_parcel_status("LI569") is ParcelStatus.IN_TRANSIT
    assert map_parcel_status("LI574") is ParcelStatus.AT_PICKUP_POINT
    assert map_parcel_status("LC003") is ParcelStatus.OUT_FOR_DELIVERY
    assert map_parcel_status("LL003") is ParcelStatus.DELIVERED
    assert map_parcel_status("LL010") is ParcelStatus.DELIVERED
    assert map_parcel_status("NEW") is ParcelStatus.UNKNOWN


def test_normalizes_full_raw_data_and_reverses_history():
    raw = shipment()
    raw["remitente"] = {"razon_social": "Synthetic Sender"}
    raw["destinatario"] = {
        "razon_social": "Synthetic Recipient",
        "email": "private@example.test",
    }
    parcel = normalize_parcel(raw, include_history=True)
    assert parcel["barcode"] == "SEUR-TEST-0001"
    assert parcel["url"] == (
        "https://www.seur.com/livetracking/?segOnlineIdentificador=SEUR-TEST-0001"
    )
    assert parcel["status"] is ParcelStatus.OUT_FOR_DELIVERY
    assert parcel["sender"] == "Synthetic Sender"
    assert parcel["receiver"] == "Synthetic Recipient"
    assert parcel["history"][0]["raw_status"] == "SX010"
    assert parcel["raw"] is raw
    assert parcel["raw"]["destinatario"]["email"] == "private@example.test"


def test_party_name_falls_back_and_ignores_non_names():
    raw = shipment()
    raw["remitente"] = {"razon_social": " ", "nombre_contacto": "Fallback Sender"}
    raw["destinatario"] = "not an object"
    parcel = normalize_parcel(raw)
    assert parcel["sender"] == "Fallback Sender"
    assert parcel["receiver"] is None


def test_delivered_and_pickup_point_parcels():
    delivered = normalize_parcel(shipment(DELIVERED_CODE, "LL003"))
    assert delivered["delivered"] is True
    assert delivered["delivered_at"] == "2026-09-21T09:00:00Z"
    assert delivered["pickup"] is False
    raw = shipment(status="LI574")
    raw["tipo_entrega"] = "SHOP"
    raw["destinatario"] = {
        "centro_seur": " Synthetic Shop ",
        "email_contacto": "private@example.test",
        "razon_social": None,
    }
    pickup = normalize_parcel(raw)
    assert pickup["status"] is ParcelStatus.AT_PICKUP_POINT
    assert pickup["pickup"] is True
    assert pickup["delivered"] is False
    assert pickup["pickup_point"] == "Synthetic Shop"
    assert pickup["receiver"] is None
    for destinatario in (None, {"centro_seur": " "}, {"centro_seur": 7}):
        raw["destinatario"] = destinatario
        assert normalize_parcel(raw)["pickup_point"] is None
    home = shipment()
    home["destinatario"] = {"centro_seur": "Synthetic Shop"}
    assert normalize_parcel(home)["pickup_point"] is None


def test_unmapped_status_warning_names_the_code_once(caplog):
    for _ in range(2):
        assert map_parcel_status("ZZ999") is ParcelStatus.UNKNOWN
    messages = [r.getMessage() for r in caplog.records if "ZZ999" in r.getMessage()]
    assert len(messages) == 1
    assert "status=ZZ999" in messages[0]


def test_delivery_details_ask_for_reports(caplog):
    raw = shipment()
    raw["tipo_entrega"] = "SHOP"
    raw["delivery"] = {"fecha_prevista": "2026-09-22", "tramo": {"desde": "09:00"}}
    for _ in range(2):
        normalize_parcel(raw)
    messages = [record.getMessage() for record in caplog.records]
    assert not any("issues/2" in message for message in messages)
    delivery = [message for message in messages if "issues/3" in message]
    assert len(delivery) == 1
    assert "fecha_prevista: str, tramo: dict" in delivery[0]
    assert "2026-09-22" not in delivery[0]


def test_payload_shape_warnings_are_one_shot(caplog):
    raw = shipment()
    raw["situaciones"][1]["fecha"] = 1726909200
    for _ in range(3):
        build_history(raw["situaciones"])
        normalize_parcel({"clave_envio": None})
    messages = [record.getMessage() for record in caplog.records]
    assert sum("timestamp shape" in message for message in messages) == 1
    assert sum("without a barcode" in message for message in messages) == 1


def test_history_ignores_bad_event_and_caps():
    events = [
        *shipment()["situaciones"],
        {"cod_situacion": "SX001", "fecha": "not-a-time"},
    ]
    assert len(build_history(events, max_events=2)) == 2


def test_missing_barcode_is_skipped():
    assert normalize_parcel({"situaciones": []}) is None


def test_helper_edge_cases_and_bad_payload_fields():
    assert map_event_status(None) is None
    assert to_iso_timestamp(1) is None
    assert format_dimensions(1, None, 3) is None
    assert format_dimensions(1, 2, 3)["text"] == "1 x 2 x 3 cm"
    assert parse_iso(1) is None
    assert parse_iso("bad") is None
    raw = shipment()
    raw["peso"] = True
    raw["situaciones"] = "invalid"
    assert normalize_parcel(raw)["weight"] is None
    assert build_history(None) == []
    assert build_history(["not an event"]) == []
