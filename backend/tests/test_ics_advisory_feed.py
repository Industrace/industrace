"""Parser tests for the ICS Advisory Project CSV feed."""
import pytest

from app.services.ics_advisory_feed import (
    ICS_ADVISORY_MASTER_CSV,
    fetch_ics_advisory_csv,
    parse_ics_advisory_csv,
    resolve_ics_advisory_feed_url,
)
from app.services.url_safety import (
    UnsafeURLError,
    validate_ics_advisory_feed_url,
    validate_public_http_url,
)


SAMPLE_CSV = """icsad_ID,Original_Release_Date,Last_Updated,Year,ICS-CERT_Number,ICS-CERT_Advisory_Title,Vendor,Product,Products_Affected,CVE_Number,Cumulative_CVSS,CVSS_Severity,CWE_Number,Critical_Infrastructure_Sector,Product_Distribution,Company_Headquarters,License
4104,11/3/2026,11/5/2026,2026,ICSA-26-307-01,Subnet Solutions PowerSYSTEM Center,Subnet Solutions,Subnet Solutions PowerSYSTEM Center,PowerSYSTEM Center 2020 <=5.29.x | PowerSYSTEM Center 2024 >=6.0.x|<=6.2.x | PowerSYSTEM Center 2026 >=7.0.x|<=7.1.x,"CVE-2026-63017, CVE-2026-63774",9.0,Critical,"CWE-863, CWE-89",Critical Manufacturing; Energy,Worldwide,Canada,Open Database License (ODbL) v1.0
4103,10/29/2026,10/29/2026,2026,ICSA-26-302-01,Siemens Mendix SAML Module,Siemens,Siemens Mendix SAML Module,Mendix SAML (Mendix 10 compatible),CVE-2026-89209,6.8,Medium,CWE-294,Critical Manufacturing,Worldwide,Germany,Open Database License (ODbL) v1.0
4102,1/2/2024,1/2/2024,2024,ICSMA-24-002-01,Medical Device Advisory,MedVendor,MedVendor Pump,MedVendor Pump 3.1.0,,7.5,High,CWE-79,Healthcare and Public Health,Worldwide,USA,Open Database License (ODbL) v1.0
4090,1/1/2024,6/1/2024,2024,ICSA-24-001-01,Older Siemens Notice,Siemens,Siemens Controller,SIMATIC 1.0,CVE-2026-89209,4.0,Low,CWE-200,Energy,Worldwide,Germany,Open Database License (ODbL) v1.0
"""


def test_parse_splits_cves_products_and_versions():
    records, errors, messages = parse_ics_advisory_csv(SAMPLE_CSV)

    assert errors == 0
    assert messages == []
    by_cve = {record.cve_id: record for record in records if record.cve_id}
    assert set(by_cve) == {"CVE-2026-63017", "CVE-2026-63774", "CVE-2026-89209"}

    powersystem = by_cve["CVE-2026-63017"]
    assert powersystem.advisory_id == "ICSA-26-307-01"
    assert powersystem.severity == "critical"
    assert powersystem.cvss_v3_score == 9.0
    assert powersystem.source == "ics-advisory"
    assert powersystem.affected_manufacturers == ["Subnet Solutions"]
    assert "PowerSYSTEM Center 2020" in powersystem.affected_products
    assert "PowerSYSTEM Center 2024" in powersystem.affected_products
    assert "<=5.29.x" in powersystem.affected_versions
    assert ">=6.0.x,<=6.2.x" in powersystem.affected_versions
    assert powersystem.source_url == "https://www.cisa.gov/news-events/ics-advisories/icsa-26-307-01"
    assert powersystem.published_date.year == 2026
    assert powersystem.published_date.month == 11
    assert powersystem.published_date.day == 3
    assert "Critical Manufacturing; Energy" in powersystem.description


def test_parse_advisory_without_cve_uses_medical_url():
    records, _, _ = parse_ics_advisory_csv(SAMPLE_CSV)
    medical = next(record for record in records if record.advisory_id == "ICSMA-24-002-01")

    assert medical.cve_id is None
    assert medical.title.startswith("Medical Device Advisory")
    assert medical.affected_products == ["MedVendor Pump"]
    assert medical.affected_versions == ["3.1.0"]
    assert medical.source_url == "https://www.cisa.gov/news-events/ics-medical-advisories/icsma-24-002-01"


def test_duplicate_cve_keeps_latest_advisory_and_merges_products():
    records, _, _ = parse_ics_advisory_csv(SAMPLE_CSV)
    siemens = next(record for record in records if record.cve_id == "CVE-2026-89209")

    assert siemens.advisory_id == "ICSA-26-302-01"
    assert siemens.severity == "medium"
    assert siemens.cvss_v3_score == 6.8
    assert "Siemens Mendix SAML Module" in siemens.affected_products
    assert "SIMATIC" in siemens.affected_products
    assert "1.0" in siemens.affected_versions
    assert siemens.published_date.year == 2024
    assert siemens.modified_date.month == 10


def test_resolve_feed_url():
    assert resolve_ics_advisory_feed_url("") == ICS_ADVISORY_MASTER_CSV
    assert resolve_ics_advisory_feed_url(
        "https://github.com/icsadvprj/ICS-Advisory-Project"
    ) == ICS_ADVISORY_MASTER_CSV
    assert resolve_ics_advisory_feed_url(
        "https://github.com/icsadvprj/ICS-Advisory-Project/blob/main/ICS-CERT_ADV/CISA_ICS_ADV_2026_11_5_26.csv"
    ) == (
        "https://raw.githubusercontent.com/icsadvprj/ICS-Advisory-Project/main/"
        "ICS-CERT_ADV/CISA_ICS_ADV_2026_11_5_26.csv"
    )


def test_reject_unrelated_csv():
    try:
        parse_ics_advisory_csv("name,value\nfoo,bar\n")
    except ValueError as exc:
        assert "ICS Advisory Project" in str(exc)
    else:
        raise AssertionError("expected ValueError")


def test_validate_ics_advisory_allows_official_raw_csv():
    assert (
        validate_ics_advisory_feed_url(ICS_ADVISORY_MASTER_CSV)
        == ICS_ADVISORY_MASTER_CSV
    )
    resolved = resolve_ics_advisory_feed_url(
        "https://github.com/icsadvprj/ICS-Advisory-Project/blob/main/"
        "ICS-CERT_ADV/CISA_ICS_ADV_2026_11_5_26.csv"
    )
    assert validate_ics_advisory_feed_url(resolved) == resolved


@pytest.mark.parametrize(
    "url",
    [
        "http://169.254.169.254/latest/meta-data/",
        "https://169.254.169.254/latest/meta-data/",
        "file:///etc/passwd",
        "https://localhost/secret.csv",
        "https://127.0.0.1/secret.csv",
        "https://192.168.1.10/feed.csv",
        "https://10.0.0.5/feed.csv",
        "https://evil.example.com/feed.csv",
        "https://raw.githubusercontent.com/other/repo/main/file.csv",
    ],
)
def test_validate_ics_advisory_rejects_unsafe_urls(url):
    with pytest.raises(UnsafeURLError):
        validate_ics_advisory_feed_url(url)


@pytest.mark.parametrize(
    "url",
    [
        "file:///etc/passwd",
        "ftp://example.com/feed.csv",
        "http://127.0.0.1/feed.json",
        "http://169.254.169.254/latest/meta-data/",
        "https://192.168.0.1/feed.json",
        "https://localhost/feed.json",
    ],
)
def test_validate_public_http_url_rejects_unsafe(url):
    with pytest.raises(UnsafeURLError):
        validate_public_http_url(url)


def test_fetch_ics_advisory_csv_rejects_ssrf(monkeypatch):
    def _should_not_get(*_args, **_kwargs):
        raise AssertionError("requests.get must not be called for unsafe URLs")

    monkeypatch.setattr("app.services.ics_advisory_feed.requests.get", _should_not_get)
    monkeypatch.setattr("app.services.url_safety.requests.get", _should_not_get)

    with pytest.raises(Exception, match="Unsafe ICS Advisory Project feed URL"):
        fetch_ics_advisory_csv("http://169.254.169.254/latest/meta-data/")


def test_safe_get_rejects_redirect_to_private_address(monkeypatch):
    import ipaddress

    from app.services.url_safety import safe_get

    calls = []

    class _Response:
        def __init__(self, status_code, location=None):
            self.status_code = status_code
            self.headers = {"Location": location} if location else {}
            self.content = b"ok"
            self.text = "ok"

    def _fake_get(url, **kwargs):
        calls.append((url, kwargs.get("allow_redirects"), kwargs.get("headers")))
        return _Response(302, "http://127.0.0.1/latest/meta-data/")

    def _resolve(hostname):
        if hostname == "evil.example":
            return [ipaddress.ip_address("1.2.3.4")]
        return [ipaddress.ip_address("127.0.0.1")]

    monkeypatch.setattr("app.services.url_safety.requests.get", _fake_get)
    monkeypatch.setattr("app.services.url_safety._resolve_host_ips", _resolve)

    with pytest.raises(UnsafeURLError):
        safe_get("https://evil.example/feed.json", headers={"X-Api-Key": "secret"})

    assert len(calls) == 1
    assert calls[0][1] is False
    assert calls[0][2]["X-Api-Key"] == "secret"


def test_uploaded_feed_path_rejects_files_outside_temp(tmp_path, monkeypatch):
    import tempfile

    from app.services.vulnerability_feed import assert_uploaded_feed_path

    monkeypatch.setattr(tempfile, "gettempdir", lambda: str(tmp_path))
    allowed = tmp_path / "vuln_feed_demo.csv"
    allowed.write_text("a,b\n", encoding="utf-8")

    assert assert_uploaded_feed_path(str(allowed)) == str(allowed.resolve())
    with pytest.raises(ValueError, match="not allowed"):
        assert_uploaded_feed_path("/etc/passwd")
    outside = tmp_path / "notes.csv"
    outside.write_text("x", encoding="utf-8")
    with pytest.raises(ValueError, match="not allowed"):
        assert_uploaded_feed_path(str(outside))
