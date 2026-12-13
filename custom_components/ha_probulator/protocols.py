"""Bounded, asynchronous application-level probes."""

from __future__ import annotations

import asyncio
import json
import math
import os
import re
import secrets
import shutil
import socket
import ssl
import struct
import time
from contextlib import suppress
from datetime import UTC, datetime
from functools import lru_cache
from typing import Any

import aiohttp
import dns.asyncresolver
import dns.exception
import dns.name
import dns.resolver
from yarl import URL

from .probe import ProbeSample

PROTOCOLS = {
    "tcp": "TCP connection",
    "http": "HTTP response",
    "https": "HTTPS response",
    "tls": "TLS certificate",
    "dns": "DNS query",
    "icmp": "ICMP echo",
    "ssh": "SSH banner",
    "smtp": "SMTP greeting",
    "smtp_starttls": "SMTP STARTTLS",
    "mqtt": "MQTT 3.1.1",
    "mqtts": "MQTT 3.1.1 over TLS",
    "rtsp": "RTSP OPTIONS",
    "ws": "WebSocket handshake",
    "wss": "Secure WebSocket handshake",
    "ntp": "NTP server",
    "udp": "UDP request/response",
    "heartbeat": "Scheduled job heartbeat",
}
MAX_BODY = 256 * 1024
MAX_LINE = 8192
NTP_EPOCH = 2208988800
DEFAULT_PROTOCOL_OPTIONS: dict[str, Any] = {
    "probe_type": "tcp",
    "probe_path": "/",
    "http_status": 200,
    "http_contains": "",
    "json_pointer": "",
    "json_expected": "",
    "dns_name": "example.com",
    "dns_type": "A",
    "certificate_days": 14,
    "udp_request_hex": "",
    "udp_response_hex": "",
}


class ProtocolFailure(Exception):
    """Sanitized failure category and optional safe diagnostics."""

    def __init__(self, code: str, **details: Any) -> None:
        super().__init__(code)
        self.code = code
        self.details = details


def _text(value: Any, maximum: int) -> str:
    if not isinstance(value, str) or len(value) > maximum:
        raise ValueError("invalid text length")
    if any(ord(c) < 32 or ord(c) == 127 for c in value):
        raise ValueError("control characters")
    return value


def normalize_protocol_options(
    raw: dict[str, Any],
) -> tuple[dict[str, Any], dict[str, str]]:
    """Validate the same options for UI setup, reconfiguration and imports."""
    values = dict(DEFAULT_PROTOCOL_OPTIONS)
    errors: dict[str, str] = {}
    kind = raw.get("probe_type", "tcp")
    if not isinstance(kind, str) or kind not in PROTOCOLS:
        errors["probe_type"] = "invalid_probe_option"
        return values, errors
    values["probe_type"] = kind

    def text_field(key: str, maximum: int) -> str:
        try:
            value = _text(raw.get(key, values[key]), maximum)
            values[key] = value
            return value
        except ValueError:
            errors[key] = "invalid_probe_option"
            return str(values[key])

    def number_field(key: str, low: int, high: int) -> None:
        try:
            original = raw.get(key, values[key])
            if isinstance(original, bool):
                raise ValueError
            value = int(original)
            if float(original) != value or not low <= value <= high:
                raise ValueError
            values[key] = value
        except (ValueError, TypeError, OverflowError):
            errors[key] = "invalid_probe_option"

    if kind in {"http", "https", "ws", "wss", "rtsp"}:
        path = text_field("probe_path", 2048)
        if (
            not path.startswith("/")
            or path.startswith("//")
            or "#" in path
            or "\\" in path
            or any(c.isspace() for c in path)
        ):
            errors["probe_path"] = "invalid_probe_option"
        if kind == "rtsp" and not path.isascii():
            errors["probe_path"] = "invalid_probe_option"
    if kind in {"http", "https"}:
        number_field("http_status", 100, 599)
        text_field("http_contains", 1024)
        pointer = text_field("json_pointer", 512)
        expected = text_field("json_expected", 4096)
        if pointer and (
            not pointer.startswith("/")
            or any(
                part.count("~") != part.count("~0") + part.count("~1")
                for part in pointer.split("/")
            )
        ):
            errors["json_pointer"] = "invalid_probe_option"
        if pointer or expected:
            try:
                json.loads(expected, parse_constant=_reject_constant)
            except (ValueError, RecursionError):
                errors["json_expected"] = "invalid_probe_option"
    if kind == "dns":
        name = text_field("dns_name", 253)
        try:
            if not name or not dns.name.from_text(name).is_absolute():
                raise ValueError
        except (ValueError, dns.exception.DNSException, UnicodeError):
            errors["dns_name"] = "invalid_probe_option"
        record_type = raw.get("dns_type", "A")
        if not isinstance(record_type, str) or record_type not in {
            "A",
            "AAAA",
            "MX",
            "TXT",
            "NS",
            "CNAME",
            "SOA",
            "PTR",
            "SRV",
        }:
            errors["dns_type"] = "invalid_probe_option"
        else:
            values["dns_type"] = record_type
    if kind == "tls":
        number_field("certificate_days", 0, 365)
    if kind == "udp":
        for key in ("udp_request_hex", "udp_response_hex"):
            value = text_field(key, 1024)
            try:
                decoded = bytes.fromhex(value)
                if not decoded or len(decoded) > 512:
                    raise ValueError
                values[key] = decoded.hex()
            except ValueError:
                errors[key] = "invalid_probe_option"
    return values, errors


def _reject_constant(value: str) -> None:
    raise ValueError(value)


def _json_value(value: Any, pointer: str) -> Any:
    for token in pointer.split("/")[1:]:
        token = token.replace("~1", "/").replace("~0", "~")
        if isinstance(value, list):
            if (
                not token.isascii()
                or not token.isdigit()
                or (len(token) > 1 and token.startswith("0"))
            ):
                raise KeyError(token)
            value = value[int(token)]
        elif isinstance(value, dict):
            value = value[token]
        else:
            raise KeyError(token)
    return value


@lru_cache(maxsize=1)
def _tls_context() -> ssl.SSLContext:
    return ssl.create_default_context()


async def _open(host: str, port: int, *, tls: bool = False):
    context = await asyncio.to_thread(_tls_context) if tls else None
    return await asyncio.open_connection(
        host, port, ssl=context, limit=MAX_LINE, happy_eyeballs_delay=0.25, interleave=1
    )


async def _read_line(reader: asyncio.StreamReader) -> bytes:
    try:
        line = await reader.readline()
    except ValueError as exc:
        raise ProtocolFailure("response_too_large") from exc
    if not line:
        raise ProtocolFailure("unexpected_response")
    return line


async def _reject_redirect(_session, _context, _params):
    raise ProtocolFailure("unexpected_redirect")


async def _http(
    host: str, port: int, kind: str, options: dict[str, Any]
) -> dict[str, Any]:
    base = URL.build(scheme=kind, host=host, port=port)
    path = URL(options["probe_path"])
    if path.is_absolute() or path.host is not None or path.fragment:
        raise ProtocolFailure("invalid_target")
    url = base.join(path)
    trace = aiohttp.TraceConfig()
    trace.on_request_redirect.append(_reject_redirect)
    async with aiohttp.ClientSession(
        trace_configs=[trace],
        trust_env=False,
        auto_decompress=False,
        cookie_jar=aiohttp.DummyCookieJar(),
        headers={"Accept-Encoding": "identity"},
    ) as session:
        if kind in {"ws", "wss"}:
            async with session.ws_connect(url, max_msg_size=MAX_BODY) as ws:
                return {"http_status": 101, "websocket": not ws.closed}
        async with session.get(url, allow_redirects=False) as response:
            details = {"http_status": response.status}
            if response.status != options["http_status"]:
                raise ProtocolFailure("http_status_mismatch", **details)
            contains = options["http_contains"]
            expected = options["json_expected"]
            if not contains and not expected:
                return details
            if (
                response.headers.get("Content-Encoding", "identity").lower()
                != "identity"
            ):
                raise ProtocolFailure("unsupported_encoding", **details)
            body = bytearray()
            async for chunk in response.content.iter_chunked(8192):
                body.extend(chunk)
                if len(body) > MAX_BODY:
                    raise ProtocolFailure("response_too_large", **details)
            try:
                decoded = body.decode(response.charset or "utf-8", errors="strict")
            except (LookupError, UnicodeError) as exc:
                raise ProtocolFailure("invalid_response_encoding", **details) from exc
            if contains and contains not in decoded:
                raise ProtocolFailure("http_content_mismatch", **details)
            if expected:
                try:
                    actual = _json_value(
                        json.loads(decoded, parse_constant=_reject_constant),
                        options["json_pointer"],
                    )
                    wanted = json.loads(expected, parse_constant=_reject_constant)
                    # Canonical JSON distinguishes booleans from numbers.
                    if json.dumps(
                        actual, sort_keys=True, ensure_ascii=False
                    ) != json.dumps(wanted, sort_keys=True, ensure_ascii=False):
                        raise ValueError
                except (
                    ValueError,
                    KeyError,
                    IndexError,
                    TypeError,
                    RecursionError,
                ) as exc:
                    raise ProtocolFailure("http_json_mismatch", **details) from exc
            return details


async def _dns(host: str, port: int, options: dict[str, Any]) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    resolver = dns.asyncresolver.Resolver(configure=False)
    resolver.nameservers = list(dict.fromkeys(address[4][0] for address in addresses))
    resolver.port = port
    try:
        answer = await resolver.resolve(
            options["dns_name"], options["dns_type"], search=False
        )
    except dns.resolver.NXDOMAIN as exc:
        raise ProtocolFailure("dns_nxdomain") from exc
    except dns.resolver.NoAnswer as exc:
        raise ProtocolFailure("dns_no_answer") from exc
    except dns.exception.Timeout as exc:
        raise ProtocolFailure("timeout") from exc
    except dns.exception.DNSException as exc:
        raise ProtocolFailure("dns_query_failed") from exc
    return {"dns_answer_count": len(answer)}


async def _icmp(host: str) -> dict[str, Any]:
    binary = shutil.which("ping")
    if binary is None:
        raise ProtocolFailure("icmp_unavailable")
    try:
        proc = await asyncio.create_subprocess_exec(
            binary,
            "-n",
            "-c",
            "1",
            "--",
            host,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.DEVNULL,
            env={**os.environ, "LC_ALL": "C"},
        )
    except (PermissionError, FileNotFoundError) as exc:
        raise ProtocolFailure("icmp_unavailable") from exc
    try:
        output, _ = await proc.communicate()
        result = proc.returncode
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    if result != 0:
        raise ProtocolFailure("icmp_no_reply" if result == 1 else "icmp_unavailable")
    match = re.search(rb"time[=<]\s*([0-9]+(?:\.[0-9]+)?)\s*ms", output)
    if match is None:
        raise ProtocolFailure("icmp_unexpected_response")
    return {"echo_replies": 1, "icmp_round_trip_ms": float(match.group(1))}


def _ntp_timestamp(value: float) -> bytes:
    value += NTP_EPOCH
    return struct.pack("!II", int(value) & 0xFFFFFFFF, int(value % 1 * 2**32))


def _ntp_read(data: bytes, anchor: float) -> float:
    seconds, fraction = struct.unpack("!II", data)
    era = round((anchor + NTP_EPOCH - seconds) / 2**32)
    return seconds + era * 2**32 + fraction / 2**32 - NTP_EPOCH


async def _udp(
    host: str, port: int, kind: str, options: dict[str, Any]
) -> dict[str, Any]:
    loop = asyncio.get_running_loop()
    addresses = await loop.getaddrinfo(host, port, type=socket.SOCK_DGRAM)
    family, socktype, proto, _, address = addresses[0]
    with socket.socket(family, socktype, proto) as sock:
        sock.setblocking(False)
        await loop.sock_connect(sock, address)
        if kind == "ntp":
            t1 = time.time()
            request = b"\x23" + bytes(39) + _ntp_timestamp(t1)
        else:
            request = bytes.fromhex(options["udp_request_hex"])
        await loop.sock_sendall(sock, request)
        data = await loop.sock_recv(sock, 4096)
        if kind == "udp":
            if data != bytes.fromhex(options["udp_response_hex"]):
                raise ProtocolFailure("udp_response_mismatch")
            return {"response_bytes": len(data)}
        t4 = time.time()
        if (
            len(data) < 48
            or data[0] & 7 != 4
            or (data[0] >> 6) == 3
            or not 1 <= data[1] <= 15
            or data[24:32] != request[40:48]
            or data[32:40] == bytes(8)
            or data[40:48] == bytes(8)
        ):
            raise ProtocolFailure("ntp_invalid_response")
        t2 = _ntp_read(data[32:40], t4)
        t3 = _ntp_read(data[40:48], t4)
        return {
            "ntp_stratum": data[1],
            "clock_offset_ms": round(((t2 - t1) + (t3 - t4)) * 500, 3),
        }


async def _smtp_reply(reader: asyncio.StreamReader, code: bytes) -> list[bytes]:
    lines = []
    for _ in range(32):
        line = await _read_line(reader)
        if len(line) < 5 or line[:3] != code or line[3:4] not in {b" ", b"-"}:
            raise ProtocolFailure("smtp_unexpected_reply")
        lines.append(line)
        if line[3:4] == b" ":
            return lines
    raise ProtocolFailure("response_too_large")


async def _stream(
    host: str, port: int, kind: str, options: dict[str, Any]
) -> dict[str, Any]:
    reader, writer = await _open(host, port, tls=kind in {"tls", "mqtts"})
    try:
        if kind == "tls":
            cert = writer.get_extra_info("ssl_object").getpeercert()
            expiry = ssl.cert_time_to_seconds(cert["notAfter"])
            days = math.floor((expiry - time.time()) / 86400)
            details = {
                "certificate_days_remaining": days,
                "certificate_expires_at": datetime.fromtimestamp(
                    expiry, UTC
                ).isoformat(),
            }
            if days < options["certificate_days"]:
                raise ProtocolFailure("certificate_expiring", **details)
            return details
        if kind == "ssh":
            for _ in range(16):
                line = await _read_line(reader)
                if line.startswith((b"SSH-2.0-", b"SSH-1.99-")):
                    return {"protocol_confirmed": True}
            raise ProtocolFailure("ssh_invalid_banner")
        if kind in {"smtp", "smtp_starttls"}:
            await _smtp_reply(reader, b"220")
            if kind == "smtp_starttls":
                writer.write(b"EHLO probulator.invalid\r\n")
                await writer.drain()
                capabilities = await _smtp_reply(reader, b"250")
                if not any(
                    line[4:].strip().upper() == b"STARTTLS" for line in capabilities
                ):
                    raise ProtocolFailure("smtp_starttls_unavailable")
                writer.write(b"STARTTLS\r\n")
                await writer.drain()
                await _smtp_reply(reader, b"220")
                await writer.start_tls(
                    await asyncio.to_thread(_tls_context), server_hostname=host
                )
            return {"protocol_confirmed": True}
        if kind in {"mqtt", "mqtts"}:
            client_id = ("probulator-" + secrets.token_hex(6)).encode("ascii")
            payload = (
                b"\x00\x04MQTT\x04\x02\x00\x0a"
                + struct.pack("!H", len(client_id))
                + client_id
            )
            writer.write(b"\x10" + bytes([len(payload)]) + payload)
            await writer.drain()
            reply = await reader.readexactly(4)
            if reply[:3] != b"\x20\x02\x00" or reply[3] != 0:
                raise ProtocolFailure("mqtt_connection_rejected")
            writer.write(b"\xe0\x00")
            await writer.drain()
            return {"protocol_confirmed": True}
        if kind == "rtsp":
            authority = f"[{host}]" if ":" in host else host
            url = f"rtsp://{authority}:{port}{options['probe_path']}"
            writer.write(f"OPTIONS {url} RTSP/1.0\r\nCSeq: 1\r\n\r\n".encode("ascii"))
            await writer.drain()
            line = await _read_line(reader)
            parts = line.split(maxsplit=2)
            if len(parts) < 2 or parts[0] != b"RTSP/1.0" or parts[1] != b"200":
                raise ProtocolFailure("rtsp_unexpected_reply")
            for _ in range(64):
                line = await _read_line(reader)
                if line.lower().strip() == b"cseq: 1":
                    return {"protocol_confirmed": True}
                if not line.strip():
                    break
            raise ProtocolFailure("rtsp_unexpected_reply")
        raise ProtocolFailure("invalid_target")
    finally:
        writer.close()


async def async_protocol_probe(
    host: str,
    port: int,
    *,
    timeout: float,
    retries: int,
    retry_delay: float,
    options: dict[str, Any],
) -> ProbeSample:
    """Run one bounded cycle; preserve sanitized categories and cancellation."""
    options, errors = normalize_protocol_options(options)
    if errors:
        return ProbeSample(datetime.now(UTC), False, None, 0, "invalid_target")
    kind = options["probe_type"]
    loop = asyncio.get_running_loop()
    details: dict[str, Any] = {}
    error = "connection_error"
    for attempt in range(1, retries + 2):
        started = loop.time()
        details = {}
        try:
            async with asyncio.timeout(timeout):
                if kind in {"http", "https", "ws", "wss"}:
                    details = await _http(host, port, kind, options)
                elif kind == "dns":
                    details = await _dns(host, port, options)
                elif kind == "icmp":
                    details = await _icmp(host)
                elif kind in {"ntp", "udp"}:
                    details = await _udp(host, port, kind, options)
                else:
                    details = await _stream(host, port, kind, options)
            latency = details.get("icmp_round_trip_ms", (loop.time() - started) * 1000)
            return ProbeSample(
                datetime.now(UTC), True, round(latency, 3), attempt, details=details
            )
        except ProtocolFailure as exc:
            error, details = exc.code, exc.details
        except (ssl.SSLCertVerificationError, aiohttp.ClientConnectorCertificateError):
            error = "certificate_invalid"
        except (ssl.SSLError, aiohttp.ClientSSLError):
            error = "tls_error"
        except (TimeoutError, dns.exception.Timeout):
            error = "timeout"
        except (socket.gaierror, aiohttp.ClientConnectorDNSError):
            error = "dns_error"
        except aiohttp.WSServerHandshakeError as exc:
            error, details = "websocket_handshake_failed", {"http_status": exc.status}
        except ConnectionRefusedError:
            error = "connection_refused"
        except (aiohttp.ClientError, OSError, asyncio.IncompleteReadError):
            error = "connection_error"
        except (ValueError, UnicodeError):
            error = "invalid_target"
        if attempt <= retries:
            await asyncio.sleep(retry_delay)
    return ProbeSample(datetime.now(UTC), False, None, retries + 1, error, details)
