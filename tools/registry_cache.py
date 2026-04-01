"""Shared requests Session with retry logic and an in-process response cache."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry

_cache: dict[str, dict] = {}

_session: requests.Session | None = None


def get_session() -> requests.Session:
    global _session
    if _session is None:
        _session = requests.Session()
        retry = Retry(
            total=3,
            backoff_factor=1.0,
            status_forcelist=[429, 500, 502, 503, 504],
            allowed_methods=["GET", "POST"],
            raise_on_status=False,
        )
        adapter = HTTPAdapter(max_retries=retry)
        _session.mount("https://", adapter)
        _session.mount("http://", adapter)
        _session.headers.update({
            "User-Agent": "package-inspector/1.0 (supply-chain-security-scanner)"
        })
    return _session


def cached_get(url: str, **kwargs) -> dict:
    """GET with caching. Returns parsed JSON dict or an error dict."""
    cache_key = url
    if cache_key in _cache:
        return _cache[cache_key]

    try:
        resp = get_session().get(url, timeout=15, **kwargs)
        if resp.status_code == 404:
            result = {"_status": 404, "_not_found": True}
        elif not resp.ok:
            result = {"_status": resp.status_code, "error": f"HTTP {resp.status_code}"}
        else:
            result = resp.json()
            result["_status"] = resp.status_code
    except requests.exceptions.Timeout:
        result = {"error": "Request timed out", "_status": 0}
    except requests.exceptions.RequestException as exc:
        result = {"error": str(exc), "_status": 0}
    except ValueError:
        result = {"error": "Invalid JSON response", "_status": 0}

    _cache[cache_key] = result
    return result


def cached_post(url: str, payload: dict, **kwargs) -> dict:
    """POST with caching based on URL + payload. Returns parsed JSON dict or error dict."""
    import json
    cache_key = url + "|" + json.dumps(payload, sort_keys=True)
    if cache_key in _cache:
        return _cache[cache_key]

    try:
        resp = get_session().post(url, json=payload, timeout=15, **kwargs)
        if not resp.ok:
            result = {"_status": resp.status_code, "error": f"HTTP {resp.status_code}"}
        else:
            result = resp.json()
            result["_status"] = resp.status_code
    except requests.exceptions.Timeout:
        result = {"error": "Request timed out", "_status": 0}
    except requests.exceptions.RequestException as exc:
        result = {"error": str(exc), "_status": 0}
    except ValueError:
        result = {"error": "Invalid JSON response", "_status": 0}

    _cache[cache_key] = result
    return result
