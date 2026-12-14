"""NVD CVE public API collector (no key required, 5 req/30s public limit).

https://nvd.nist.gov/developers/vulnerabilities
"""
from __future__ import annotations

import logging
from datetime import datetime, timedelta, timezone

from .base import safe_get, utcnow_iso

logger = logging.getLogger("signalping.collector.nvd")

NVD_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"
SEVERITY_TIER = {"CRITICAL": 2, "HIGH": 2, "MEDIUM": 2, "LOW": 3, "NONE": 3}


def collect_nvd(keyword: str) -> list[dict]:
    """Query NVD for recent CVEs matching keyword."""
    now = datetime.now(timezone.utc)
    start = (now - timedelta(days=14)).strftime("%Y-%m-%dT%H:%M:%S.000")
    end = now.strftime("%Y-%m-%dT%H:%M:%S.000")
    params_str = (
        f"?keywordSearch={keyword}"
        f"&pubStartDate={start}%2B00%3A00"
        f"&pubEndDate={end}%2B00%3A00"
        f"&resultsPerPage=10"
    )
    resp = safe_get(NVD_API + params_str, timeout=8.0)
    if resp is None:
        return []

    items: list[dict] = []
    try:
        data = resp.json()
        for vuln in data.get("vulnerabilities", []):
            cve = vuln.get("cve", {})
            cve_id = cve.get("id", "")
            descs = cve.get("descriptions", [])
            desc = next((d["value"] for d in descs if d.get("lang") == "en"), "")
            published = cve.get("published", utcnow_iso())
            # Severity
            metrics = cve.get("metrics", {})
            severity = "MEDIUM"
            for key in ("cvssMetricV31", "cvssMetricV30", "cvssMetricV2"):
                ms = metrics.get(key, [])
                if ms:
                    severity = ms[0].get("cvssData", {}).get("baseSeverity", "MEDIUM")
                    break
            tier = SEVERITY_TIER.get(severity.upper(), 3)
            items.append({
                "title": f"[{severity}] {cve_id}: {desc[:120]}",
                "url": f"https://nvd.nist.gov/vuln/detail/{cve_id}",
                "domain": "nvd.nist.gov",
                "source_tier": tier,
                "published_at": published,
                "collected_at": utcnow_iso(),
                "raw_text": desc[:500],
                "signal_type": "security",
            })
    except Exception as e:
        logger.warning("NVD parse error for %s: %s", keyword, e)

    return items
