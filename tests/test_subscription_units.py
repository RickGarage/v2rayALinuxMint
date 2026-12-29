"""Unit tests for subscription metadata, validation, formatting, and server view persistence."""
from __future__ import annotations

import json
import sys
from datetime import timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from v2raya_desktop.backend.models import parse_subscription_info
from v2raya_desktop.services.controller import validate_subscription_name, validate_subscription_url
from v2raya_desktop.services.settings import AppSettings, SettingsStore
from v2raya_desktop.utils.formatting import format_quota_gb


STANDARD_INFO = "download: 8.42 GB; upload: 1.37 GB; total: 100 GB; expire: 2027-01-15 00:00 UTC"


def test_standard_userinfo_parses_traffic_and_expiration():
    usage = parse_subscription_info(STANDARD_INFO)
    assert usage is not None
    assert usage.download_gb == pytest.approx(8.42)
    assert usage.upload_gb == pytest.approx(1.37)
    assert usage.total_gb == pytest.approx(100.0)
    assert usage.used_gb == pytest.approx(9.79)
    assert usage.remaining_gb == pytest.approx(90.21)
    assert usage.percent == pytest.approx(9.79)
    assert usage.expired is False
    dt = usage.expire_dt
    assert dt is not None and dt.tzinfo is not None
    assert dt.astimezone(timezone.utc).year == 2027
    assert "2027" in usage.expire_local_text()


def test_expired_subscription_is_flagged():
    usage = parse_subscription_info("download: 1 GB; upload: 1 GB; total: 10 GB; expire: 2020-01-01 00:00 UTC")
    assert usage is not None
    assert usage.expired is True
    assert usage.remaining_gb == pytest.approx(8.0)


def test_quota_exhausted_and_zero_remaining_are_real_values():
    usage = parse_subscription_info("download: 9 GB; upload: 1 GB; total: 10 GB")
    assert usage is not None
    assert usage.remaining_gb == pytest.approx(0.0)
    assert usage.percent == pytest.approx(100.0)
    assert usage.has_data is True


def test_sip008_used_and_remaining_are_not_converted_to_fake_total():
    usage = parse_subscription_info("Used: 13.7 GiB | Remaining: 20 GiB")
    assert usage is not None
    assert usage.total_gb is None
    assert usage.download_gb is None and usage.upload_gb is None
    assert usage.used_gb == pytest.approx(13.7 * 1024**3 / 1e9)
    assert usage.remaining_gb == pytest.approx(20 * 1024**3 / 1e9)
    assert usage.percent is None
    assert usage.expire == ""


def test_missing_or_malformed_metadata_returns_none():
    assert parse_subscription_info("") is None
    assert parse_subscription_info("   ") is None
    assert parse_subscription_info("no quota here") is None
    assert parse_subscription_info("expire: not-a-date; download: nope; total: nope") is None
    # Traffic survives when only the date is malformed; the date stays empty.
    usage = parse_subscription_info("download: 1 GB; expire: nope")
    assert usage is not None and usage.used_gb == pytest.approx(1.0) and usage.expire == ""


def test_quota_formatter_uses_readable_units():
    assert format_quota_gb(None) == "—"
    assert format_quota_gb(0) == "0 GB"
    assert format_quota_gb(0.5) == "500.0 MB"
    assert format_quota_gb(0.0005) == "500 KB"
    assert format_quota_gb(8.42) == "8.42 GB"
    assert format_quota_gb(100) == "100 GB"
    assert format_quota_gb(1500) == "1.50 TB"


@pytest.mark.parametrize(
    "url",
    [
        "https://provider.example/subscription",
        "http://127.0.0.1:8080/sub?token=abc",
        "  https://provider.example/feed  ",
    ],
)
def test_valid_subscription_urls(url):
    assert validate_subscription_url(url) == url.strip()


@pytest.mark.parametrize(
    "url, needle",
    [
        ("", "Enter a subscription URL"),
        ("not-a-url", "http:// or https://"),
        ("ftp://provider.example/sub", "http:// or https://"),
        ("https://", "complete subscription URL"),
        ("https://provider.example/sub with space", "spaces"),
        ("https://provider.example/sub\nhttps://other.example", "spaces"),
        ("vless://uuid@host:443", "http:// or https://"),
    ],
)
def test_invalid_subscription_urls(url, needle):
    with pytest.raises(ValueError, match=needle):
        validate_subscription_url(url)


def test_subscription_name_validation_trims_and_limits():
    assert validate_subscription_name("  Personal  ") == "Personal"
    with pytest.raises(ValueError, match="name"):
        validate_subscription_name("   ")
    with pytest.raises(ValueError, match="80"):
        validate_subscription_name("x" * 81)


def test_server_view_preferences_persist(tmp_path):
    store = SettingsStore(tmp_path / "config")
    assert store.settings.servers_view_mode == "list"
    assert store.settings.servers_grid_columns == 2
    store.update(servers_view_mode="grid", servers_grid_columns=3)
    raw = json.loads((tmp_path / "config" / "settings.json").read_text(encoding="utf-8"))
    assert raw["servers_view_mode"] == "grid" and raw["servers_grid_columns"] == 3
    reloaded = SettingsStore(tmp_path / "config")
    assert reloaded.settings.servers_view_mode == "grid"
    assert reloaded.settings.servers_grid_columns == 3


def test_invalid_server_view_preferences_fall_back_safely():
    assert AppSettings(servers_view_mode="mosaic", servers_grid_columns=99).validate().servers_view_mode == "list"
    assert AppSettings(servers_view_mode="grid", servers_grid_columns=99).validate().servers_grid_columns == 3
    assert AppSettings(servers_view_mode="grid", servers_grid_columns=0).validate().servers_grid_columns == 1
    assert AppSettings(servers_view_mode="grid", servers_grid_columns="bad").validate().servers_grid_columns == 2
