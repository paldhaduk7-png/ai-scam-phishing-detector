"""
Pre-Analysis URL Validation & Normalization Service.
Validates user-submitted URLs before invoking ML detection or persisting to history.
Blocks malformed strings, unsupported/dangerous schemes, control characters,
oversized inputs, invalid ports, and non-domain text while allowing valid HTTP/HTTPS
URLs, bare domains, IPv4/IPv6 addresses, punycode (IDN), and localhost.
"""

import ipaddress
import re
import socket
from typing import Tuple
from urllib.parse import urlparse

import httpx

MAX_URL_LENGTH = 2048
ALLOWED_SCHEMES = {"http", "https"}
LOCAL_HOSTNAMES = {"localhost", "127.0.0.1", "0.0.0.0", "::1"}
DEFAULT_ACCESSIBILITY_TIMEOUT = 4.0

# Matches scheme prefixes like "http://", "javascript:", "data:", "ftp://", etc.
_SCHEME_PATTERN = re.compile(r"^([a-zA-Z][a-zA-Z0-9+.-]*):")
_CONTROL_CHAR_PATTERN = re.compile(r"[\x00-\x1f\x7f]")
_DOMAIN_LABEL_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
_TLD_PATTERN = re.compile(r"^(?:[a-z]{2,63}|xn--[a-z0-9-]{2,59})$")


def _is_valid_ip(host: str) -> bool:
    """Returns True if host is a valid IPv4 or IPv6 literal."""
    cleaned = host.strip("[]")
    try:
        ipaddress.ip_address(cleaned)
        return True
    except ValueError:
        return False


def _is_valid_domain(host: str) -> Tuple[bool, str]:
    """
    Validates hostname labels and TLD structure.
    Returns (is_valid, error_message).
    """
    if len(host) > 253:
        return False, "Domain name is too long (maximum 253 characters)."

    if host.startswith(".") or host.endswith(".") or ".." in host:
        return False, "Invalid URL domain format. Please check for misplaced or repeated dots."

    if "." not in host:
        return False, "Please enter a complete domain name (e.g. example.com or https://example.com)."

    labels = host.split(".")
    for label in labels:
        if not label:
            return False, "Invalid URL domain format."
        if len(label) > 63:
            return False, "Domain label exceeds maximum length of 63 characters."
        if not _DOMAIN_LABEL_PATTERN.match(label):
            return False, "URL domain contains invalid characters or misplaced hyphens."

    tld = labels[-1]
    if not _TLD_PATTERN.match(tld):
        return False, "Invalid top-level domain (TLD). Please enter a valid web address (e.g. example.com)."

    return True, ""


def validate_url_for_analysis(raw_url: str) -> str:
    """
    Validates and normalizes a URL string prior to phishing analysis.

    Args:
        raw_url: Raw user-supplied URL or bare domain string.

    Returns:
        Normalized URL string (whitespace stripped, scheme/host lowercased).

    Raises:
        ValueError: With a clear, user-facing message when validation fails.
    """
    if not isinstance(raw_url, str):
        raise ValueError("URL must be a valid text string.")

    cleaned = raw_url.strip()
    if not cleaned:
        raise ValueError("URL must not be empty.")

    if len(cleaned) > MAX_URL_LENGTH:
        raise ValueError(f"URL is too long. Maximum allowed length is {MAX_URL_LENGTH} characters.")

    if _CONTROL_CHAR_PATTERN.search(cleaned):
        raise ValueError("URL contains invalid control characters.")

    if any(ch.isspace() for ch in cleaned):
        raise ValueError("URL must not contain spaces. Please enter a single valid web address.")

    # Detect explicit scheme (avoid misclassifying "localhost:8000" or "example.com:8080" as a scheme)
    scheme_match = _SCHEME_PATTERN.match(cleaned)
    has_explicit_scheme = False
    if scheme_match:
        candidate_scheme = scheme_match.group(1).lower()
        remainder = cleaned[scheme_match.end():]
        # Treat as scheme if it's followed by "//" OR it's a known non-host scheme (not a numeric port like :8080)
        is_host_port = (
            bool(re.match(r"^\d+(?:/|$|\?|#)", remainder))
            and candidate_scheme not in ALLOWED_SCHEMES
        )
        if not is_host_port:
            has_explicit_scheme = True
            if candidate_scheme not in ALLOWED_SCHEMES:
                raise ValueError(
                    f"Unsupported URL scheme '{candidate_scheme}:'. Only http:// and https:// URLs are allowed."
                )

    if has_explicit_scheme:
        candidate = cleaned
        if not (candidate.lower().startswith("http://") or candidate.lower().startswith("https://")):
            raise ValueError("Invalid URL format. Use http:// or https:// followed by a valid domain.")
    else:
        candidate = f"https://{cleaned}"

    try:
        parsed = urlparse(candidate)
    except Exception as exc:
        raise ValueError("Malformed URL. Please enter a valid web address.") from exc

    scheme = (parsed.scheme or "").lower()
    if scheme not in ALLOWED_SCHEMES:
        raise ValueError("Only http:// and https:// URLs are supported.")

    # Check port validity (raises ValueError on invalid or out-of-range port)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError("Invalid port number in URL. Port must be between 1 and 65535.") from exc

    if port is not None and not (1 <= port <= 65535):
        raise ValueError("Invalid port number in URL. Port must be between 1 and 65535.")

    hostname = (parsed.hostname or "").lower()
    if not hostname:
        raise ValueError("URL must include a valid domain name or IP address (e.g. https://example.com).")

    # Allow localhost, valid IPs, or valid domain names
    if hostname in LOCAL_HOSTNAMES or _is_valid_ip(hostname):
        pass
    else:
        is_valid_dom, err_msg = _is_valid_domain(hostname)
        if not is_valid_dom:
            raise ValueError(err_msg)

    # Preserve original string (minus outer whitespace) when it already had a scheme so
    # heuristics (like http vs https or @ credentials) still see the exact submitted URL.
    if has_explicit_scheme:
        # Reconstruct normalized scheme + lowercase host keeping any userinfo/port intact
        if "@" in parsed.netloc:
            userinfo, hostport = parsed.netloc.rsplit("@", 1)
            rebuilt_netloc = f"{userinfo}@{hostport.lower()}"
        else:
            rebuilt_netloc = parsed.netloc.lower()
        return parsed._replace(scheme=scheme, netloc=rebuilt_netloc).geturl()

    return cleaned


def _is_public_ip(ip_str: str) -> bool:
    """Returns True only if ip_str is a globally routable public IP address."""
    try:
        ip = ipaddress.ip_address(ip_str.strip("[]"))
        return not (
            ip.is_private
            or ip.is_loopback
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        return False


def check_url_accessibility(url: str, timeout: float = DEFAULT_ACCESSIBILITY_TIMEOUT) -> dict:
    """
    Checks whether a syntactically valid URL resolves in DNS and its host is reachable.

    Performs:
      1. DNS resolution via socket.getaddrinfo (catches non-existent domains like https://pggggggg.com).
      2. SSRF guard: never sends outbound HTTP requests to localhost or private/internal IPs.
      3. Lightweight HEAD probe to confirm the web server accepts connections.
         Any HTTP status response (including 3xx/4xx/5xx) counts as accessible.

    Returns:
        Dict with keys:
          - is_accessible: True | False | None (None when probe is skipped)
          - status: 'accessible' | 'dns_not_found' | 'unreachable' | 'timeout' | 'skipped'
          - message: User-facing explanation or None
    """
    cleaned = url.strip()
    has_explicit_scheme = cleaned.lower().startswith(("http://", "https://"))
    probe_url = cleaned if has_explicit_scheme else f"https://{cleaned}"
    parsed = urlparse(probe_url)
    hostname = (parsed.hostname or "").lower()

    if not hostname or hostname in LOCAL_HOSTNAMES or _is_valid_ip(hostname):
        return {
            "is_accessible": None,
            "status": "skipped",
            "message": None,
        }

    port = parsed.port or (443 if parsed.scheme == "https" else 80)

    try:
        addr_info = socket.getaddrinfo(hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        return {
            "is_accessible": False,
            "status": "dns_not_found",
            "message": (
                f"Website '{hostname}' could not be found in DNS. "
                "The domain does not exist, may be a typo, or could be a taken-down phishing link."
            ),
        }
    except OSError:
        return {
            "is_accessible": False,
            "status": "unreachable",
            "message": (
                f"Website '{hostname}' is not accessible. "
                "The host could not be reached."
            ),
        }

    resolved_ips = {entry[4][0] for entry in addr_info if entry[4]}
    if not resolved_ips:
        return {
            "is_accessible": False,
            "status": "dns_not_found",
            "message": (
                f"Website '{hostname}' could not be resolved in DNS. "
                "The domain does not exist or may be inactive."
            ),
        }

    # SSRF protection: do not send HTTP probes to private/internal/loopback addresses
    if not all(_is_public_ip(ip) for ip in resolved_ips):
        return {
            "is_accessible": None,
            "status": "skipped",
            "message": None,
        }

    urls_to_try = [probe_url]
    if not has_explicit_scheme:
        urls_to_try.append(f"http://{cleaned}")

    last_status = None
    last_message = None
    with httpx.Client(
        timeout=timeout,
        follow_redirects=False,
        verify=False,
        headers={"User-Agent": "ScamShield-URL-Checker/1.0"},
    ) as client:
        for candidate_url in urls_to_try:
            try:
                client.head(candidate_url)
                return {
                    "is_accessible": True,
                    "status": "accessible",
                    "message": None,
                }
            except httpx.ConnectTimeout:
                last_status = "timeout"
                last_message = (
                    f"Website '{hostname}' timed out and is not accessible. "
                    "The server did not respond in time."
                )
            except httpx.ReadTimeout:
                # TCP connection succeeded, server was just slow to respond
                return {
                    "is_accessible": True,
                    "status": "accessible",
                    "message": None,
                }
            except httpx.ConnectError:
                last_status = "unreachable"
                last_message = (
                    f"Website '{hostname}' is not accessible. "
                    "The server refused or dropped the connection."
                )
            except httpx.HTTPError:
                # Non-connection HTTP errors mean the server responded on the wire
                return {
                    "is_accessible": True,
                    "status": "accessible",
                    "message": None,
                }

    return {
        "is_accessible": False,
        "status": last_status or "unreachable",
        "message": last_message or f"Website '{hostname}' is not accessible.",
    }
