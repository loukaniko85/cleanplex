"""Front door for the stream proxy (#184): Plex's TLS certificate and the nginx config in front of Plex.

Every client reaches Plex through nginx, which a firewall redirect (pf, nftables) or a
Docker port mapping puts on Plex's public port. nginx terminates TLS with Plex's own
plex.direct certificate, streams video bytes straight from Plex, and hands only playback
decisions, playlists, subtitles and progress reports to the Python proxy.

The certificate is Plex's cert-v2.p12, whose password is SHA-512 of "plex" + the server's
ProcessedMachineIdentifier (verified 2026-11-05). Plex renews it every few months, so it is
re-extracted whenever it differs from the certificate nginx serves, and nginx is reloaded.
"""

from __future__ import annotations

import asyncio
import hashlib
import os
import platform
import plistlib
import re
from dataclasses import dataclass
from pathlib import Path

from .logger import get_logger
from .paths import data_dir

logger = get_logger(__name__)

FRONT_PORT = 32480         # where the firewall redirect sends Plex's public port
PLAIN_INTERNAL_PORT = 32481  # nginx-internal: plain HTTP after the TLS/plain split
TLS_INTERNAL_PORT = 32482    # nginx-internal: TLS terminated with Plex's certificate
PLAIN_REMOTE_PORT = 32483    # nginx-internal: remote plain HTTP, authenticated
TLS_REMOTE_PORT = 32484      # nginx-internal: remote TLS, authenticated
PROXY_PORT = 7981          # the Python stream proxy (decisions, playlists, subtitles)
PLEX_UPSTREAM = "127.0.0.1:32400"  # overridden by CLEANPLEX_PLEX_UPSTREAM (Plex in another container)
# Debian and Ubuntu ship nginx's `stream` module as a dynamic module that their own nginx.conf
# loads; our standalone config must load it too or `stream {}` is an unknown directive.
NGINX_MODULES_DIR = Path("/etc/nginx/modules-enabled")
CERT_CHECK_S = 6 * 3600    # Plex renews months ahead; a few checks a day is plenty


@dataclass
class PlexPaths:
    """Where this machine's Plex keeps the certificate and its machine id."""

    p12: Path
    machine_id: str
    token: str = ""  # the server owner's PlexOnlineToken, when Preferences.xml holds one


def _macos_paths(home: Path) -> PlexPaths | None:
    prefs = home / "Library/Preferences/com.plexapp.plexmediaserver.plist"
    p12 = home / "Library/Caches/PlexMediaServer/cert-v2.p12"
    try:
        with open(prefs, "rb") as fh:
            mid = plistlib.load(fh).get("ProcessedMachineIdentifier", "")
    except (OSError, plistlib.InvalidFileException):
        return None
    return PlexPaths(p12, mid) if mid else None


def _linux_paths(base: Path) -> PlexPaths | None:
    data = base / "Library/Application Support/Plex Media Server"
    try:
        xml = (data / "Preferences.xml").read_text(errors="ignore")
    except OSError:
        return None
    m = re.search(r'ProcessedMachineIdentifier="([^"]+)"', xml)
    t = re.search(r'PlexOnlineToken="([^"]+)"', xml)
    return PlexPaths(data / "Cache/cert-v2.p12", m.group(1), t.group(1) if t else "") if m else None


def _windows_paths() -> PlexPaths | None:
    try:
        import winreg  # type: ignore[import-not-found]  # only exists on Windows
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Plex, Inc.\Plex Media Server") as key:
            mid, _ = winreg.QueryValueEx(key, "ProcessedMachineIdentifier")
    except OSError:
        return None
    local = Path(os.environ.get("LOCALAPPDATA", "")) / "Plex Media Server"
    return PlexPaths(local / "Cache/cert-v2.p12", mid)


def find_plex_paths() -> PlexPaths | None:
    """Locate Plex's certificate and machine id for the account Cleanplex runs as.

    CLEANPLEX_PLEX_DATA overrides the Plex data folder: the folder that contains
    `Library/Application Support/Plex Media Server` (a Docker volume's /config);
    CLEANPLEX_PLEX_MACHINE_ID overrides the machine id.
    """
    override = os.environ.get("CLEANPLEX_PLEX_DATA")
    found: PlexPaths | None
    if override:
        found = _linux_paths(Path(override))
    elif platform.system() == "Darwin":
        found = _macos_paths(Path.home())
    elif platform.system() == "Windows":
        found = _windows_paths()
    else:
        found = _linux_paths(Path("/var/lib/plexmediaserver"))
    mid = os.environ.get("CLEANPLEX_PLEX_MACHINE_ID")
    if found and mid:
        found.machine_id = mid
    return found


def p12_password(machine_id: str) -> bytes:
    return hashlib.sha512(f"plex{machine_id}".encode()).hexdigest().encode()


def extract_certificate(paths: PlexPaths, out_dir: Path) -> tuple[Path, Path]:
    """Write Plex's certificate (with chain) and key as PEM files readable only by this account.

    Returns (cert_path, key_path). Raises ValueError if the password does not open the file.
    """
    from cryptography.hazmat.primitives import serialization
    from cryptography.hazmat.primitives.serialization import pkcs12

    key, cert, chain = pkcs12.load_key_and_certificates(paths.p12.read_bytes(), p12_password(paths.machine_id))
    if key is None or cert is None:
        raise ValueError("Plex certificate has no key or certificate")
    out_dir.mkdir(parents=True, exist_ok=True)
    os.chmod(out_dir, 0o700)
    cert_path, key_path = out_dir / "plex-cert.pem", out_dir / "plex-key.pem"
    pem = cert.public_bytes(serialization.Encoding.PEM) + b"".join(
        c.public_bytes(serialization.Encoding.PEM) for c in (chain or [])
    )
    key_pem = key.private_bytes(
        serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
    )
    for path, data in ((cert_path, pem), (key_path, key_pem)):
        tmp = path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "wb") as fh:
            fh.write(data)
        tmp.replace(path)  # atomic: nginx never reads a half-written file
    return cert_path, key_path


# Private, loopback and link-local addresses: these viewers are on the LAN, and Plex treats a
# request with no X-Forwarded-For from 127.0.0.1 as local. A private address in the header is
# ignored by Plex and the viewer marked remote (Gate 2, 2026-11-05), so it is never sent.
_LAN_PATTERN = (
    r"~^(10\.|127\.|192\.168\.|172\.(1[6-9]|2[0-9]|3[01])\.|169\.254\.|::1$|fe80:|fc|fd)"
)


def render_nginx_conf(cert_path: Path, key_path: Path, *, front_port: int = FRONT_PORT,
                      proxy_port: int = PROXY_PORT, plex_upstream: str | None = None,
                      pid_path: str = "/tmp/cleanplex-nginx.pid", log_dir: str = "/tmp",
                      logs_dir: str | None = None,
                      modules_dir: Path | None = None,
                      custom_dir: Path | None = None) -> str:
    """The nginx config for the front door. Self-contained: run with `nginx -c <file>`.

    The generated file is rewritten on start and when Plex renews its certificate.
    Persistent local rules belong in *custom_dir*: ``http/*.conf`` is included in the
    http block (zones, maps, upstreams) and ``server/*.conf`` in the front-door server
    (limit_req, allow/deny, extra locations).
    """
    plex_upstream = plex_upstream or os.environ.get("CLEANPLEX_PLEX_UPSTREAM", PLEX_UPSTREAM)
    logs_dir = logs_dir or log_dir
    modules_dir = NGINX_MODULES_DIR if modules_dir is None else modules_dir
    custom_dir = Path(log_dir) / "custom" if custom_dir is None else custom_dir
    custom_http = custom_dir / "http"
    custom_server = custom_dir / "server"
    load_modules = f"include {modules_dir}/*.conf;\n" if modules_dir.is_dir() else ""

    def _server_block(plain_port: int, tls_port: int, *, send_xff: bool) -> str:
        """One internal Plex-facing server.

        Plex treats *any* X-Forwarded-For header as a proxied/remote request,
        even an empty one. LAN clients must therefore get no XFF at all; remote
        clients get their real address so Plex still enforces authentication.
        """
        xff = (
            "        proxy_set_header X-Forwarded-For $remote_addr;\n"
            "        proxy_set_header X-Real-IP $remote_addr;\n"
            if send_xff else
            "        # LAN viewers deliberately send no X-Forwarded-For: Plex treats\n"
            "        # even an empty header as a remote/proxied request.\n"
            "        proxy_set_header X-Real-IP $remote_addr;\n"
        )
        # A browser with many Plex Web tabs legitimately holds far more than 50
        # sockets. Keep the strict limits for remote clients; give LAN a high
        # ceiling so Plex Web does not lose its server under a burst.
        lan = not send_xff
        conn_limit = 300 if lan else 50
        req_zone = "cleanplex_req_lan" if lan else "cleanplex_req_remote"
        req_burst = 1000 if lan else 200
        return f"""    server {{
        listen 127.0.0.1:{plain_port} proxy_protocol;
        listen 127.0.0.1:{tls_port} ssl proxy_protocol;
        ssl_certificate {cert_path};
        ssl_certificate_key {key_path};
        # This port is internet-facing: modern TLS only, no session tickets
        # (forward secrecy across Plex's certificate renewals).
        ssl_protocols TLSv1.2 TLSv1.3;
        ssl_prefer_server_ciphers on;
        ssl_session_tickets off;
        set_real_ip_from 127.0.0.1;
        real_ip_header proxy_protocol;

        # Remote plain HTTP is redirected to the same host over TLS. The
        # certificate is Plex's *.plex.direct certificate, so clients must use
        # the plex.direct hostname rather than the public IP literal.
        if ($cleanplex_force_https) {{
            return 308 https://$http_host$request_uri;
        }}

        # Per-IP connection cap, including media streams. LAN gets a high ceiling
        # for many browser tabs; remote clients stay tightly capped.
        limit_conn cleanplex_conn {conn_limit};

        client_max_body_size 200m;
        add_header X-Content-Type-Options nosniff always;
        add_header X-Frame-Options DENY always;
        add_header Referrer-Policy no-referrer always;
        # HTTPS is the only external transport; browsers should not downgrade.
        add_header Strict-Transport-Security "max-age=31536000" always;
        proxy_http_version 1.1;
        proxy_buffering off;
        proxy_request_buffering off;
        proxy_read_timeout 3600s;
        proxy_send_timeout 3600s;
        # $http_host keeps the port; $host drops it, and Plex builds redirects from this header
        # (a client on :32400 was sent to port 80 and could not connect, 2026-11-05).
        proxy_set_header Host $http_host;
{xff}        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header Upgrade $http_upgrade;
        proxy_set_header Connection $cleanplex_connection;

        # Playback decisions, starts, playlists, subtitles and progress: the Python proxy.
        location ~ ^/video/:/transcode/universal/(decision|start|subtitles) {{ proxy_pass http://cleanplex_proxy; }}
        location ~ ^/video/:/transcode/universal/session/[^/]+/base/index\\.m3u8$ {{ proxy_pass http://cleanplex_proxy; }}
        location ~ ^/:/(timeline|progress) {{ proxy_pass http://cleanplex_proxy; }}

        # Video segments: bytes from Plex; Python only notes the request (played cuts).
        location ~ ^/video/:/transcode/universal/session/[^/]+/base/\\d+\\.ts$ {{
            auth_request /_cleanplex/segment;
            proxy_pass http://cleanplex_plex;
        }}
        # Original files (direct play, downloads): Python says yes or no, bytes from Plex.
        location ~ ^/library/parts/ {{
            auth_request /_cleanplex/authorize;
            proxy_pass http://cleanplex_plex;
        }}
        location = /_cleanplex/authorize {{
            internal;
            proxy_pass http://cleanplex_proxy/_proxy/authorize;
            proxy_pass_request_body off;
            proxy_set_header Content-Length "";
            proxy_set_header X-Original-URI $request_uri;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Real-IP $remote_addr;
        }}
        location = /_cleanplex/segment {{
            internal;
            proxy_pass http://cleanplex_proxy/_proxy/segment;
            proxy_pass_request_body off;
            proxy_set_header Content-Length "";
            proxy_set_header X-Original-URI $request_uri;
            proxy_set_header X-Forwarded-For $remote_addr;
            proxy_set_header X-Real-IP $remote_addr;
        }}

        # UI, API and metadata. Media locations above are not request-limited.
        location / {{
            limit_req zone={req_zone} burst={req_burst} nodelay;
            proxy_pass http://cleanplex_plex;
        }}

        # Persistent local rules survive regeneration: rate limits, allow/deny,
        # extra locations or an inline CrowdSec nginx bouncer.
        include {custom_server}/*.conf;
    }}"""

    server_blocks = "\n".join([
        _server_block(PLAIN_INTERNAL_PORT, TLS_INTERNAL_PORT, send_xff=False),
        _server_block(PLAIN_REMOTE_PORT, TLS_REMOTE_PORT, send_xff=True),
    ])
    return f"""# Generated by Cleanplex (cleanplex/frontdoor.py). Do not edit; it is rewritten.
{load_modules}worker_processes auto;
pid {pid_path};
error_log {logs_dir}/cleanplex-nginx-error.log warn;
events {{ worker_connections 4096; }}

# One public port carries TLS and plain HTTP, as Plex's own port does: peek at the first
# bytes and pass TLS and plain to separate internal servers, keeping the client address
# with the PROXY protocol.
stream {{
    map $ssl_preread_protocol $cleanplex_stream_tls {{
        ""      0;
        default 1;
    }}
    map $remote_addr $cleanplex_stream_lan {{
        {_LAN_PATTERN} 1;
        default 0;
    }}
    # LAN and remote clients use separate HTTP servers: only the remote one
    # sends X-Forwarded-For, because Plex treats any XFF as a proxy request.
    map "$cleanplex_stream_tls:$cleanplex_stream_lan" $cleanplex_backend {{
        "0:1" 127.0.0.1:{PLAIN_INTERNAL_PORT};
        "0:0" 127.0.0.1:{PLAIN_REMOTE_PORT};
        "1:1" 127.0.0.1:{TLS_INTERNAL_PORT};
        "1:0" 127.0.0.1:{TLS_REMOTE_PORT};
    }}
    server {{
        listen {front_port};
        listen [::]:{front_port};
        ssl_preread on;
        proxy_protocol on;
        proxy_pass $cleanplex_backend;
    }}
}}

http {{
    # Query strings can carry X-Plex-Token; never write them to a log CrowdSec or a
    # human might read. $uri is the path only.
    log_format cleanplex '$remote_addr - $remote_user [$time_local] '
                         '"$request_method $uri $server_protocol" $status $body_bytes_sent '
                         '"-" "$http_user_agent"';
    access_log {logs_dir}/cleanplex-nginx-access.log cleanplex;
    server_tokens off;
    # Under the data folder, so nginx also starts as an unprivileged user (a container) that
    # cannot create its packaged default /var/lib/nginx/* directories.
    client_body_temp_path {log_dir}/tmp/body;
    proxy_temp_path {log_dir}/tmp/proxy;
    fastcgi_temp_path {log_dir}/tmp/fastcgi;
    uwsgi_temp_path {log_dir}/tmp/uwsgi;
    scgi_temp_path {log_dir}/tmp/scgi;
    map $remote_addr $cleanplex_xff {{
        {_LAN_PATTERN} "";
        default $remote_addr;
    }}
    # LAN viewers may use plain HTTP; remote viewers are forced to TLS.
    map $remote_addr $cleanplex_is_private {{
        {_LAN_PATTERN} 1;
        default 0;
    }}
    map "$scheme:$cleanplex_is_private" $cleanplex_force_https {{
        "http:0" 1;
        default  0;
    }}
    map $http_upgrade $cleanplex_connection {{
        default upgrade;
        ""      "";
    }}
    upstream cleanplex_plex {{ server {plex_upstream}; keepalive 32; }}
    upstream cleanplex_proxy {{ server 127.0.0.1:{proxy_port}; keepalive 16; }}

    # Flood protection for the UI/API path. Media locations are connection-limited
    # below but not request-limited, because a player legitimately fetches segments
    # in bursts during a seek. LAN browsers get a much higher ceiling: several Plex
    # Web tabs can legitimately exceed 50 concurrent sockets.
    limit_req_zone $binary_remote_addr zone=cleanplex_req_lan:10m rate=200r/s;
    limit_req_zone $binary_remote_addr zone=cleanplex_req_remote:10m rate=50r/s;
    limit_conn_zone $binary_remote_addr zone=cleanplex_conn:10m;
    limit_req_status 429;
    limit_conn_status 429;
    include {custom_http}/*.conf;

{server_blocks}
}}
"""


async def _reload_nginx(conf: Path) -> None:
    nginx = os.environ.get("CLEANPLEX_NGINX", "nginx")
    proc = await asyncio.create_subprocess_exec(nginx, "-e", str(conf.parent / "cleanplex-nginx-error.log"),
                                                "-c", str(conf), "-s", "reload",
                                                stdout=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.PIPE)
    _, err = await proc.communicate()
    if proc.returncode != 0:
        logger.warning("nginx reload failed: %s", err.decode(errors="ignore").strip())


def certificate_is_stale(paths: PlexPaths, tls_dir: Path) -> bool:
    """True when the certificate in Plex's p12 is not the one extracted for nginx (or none was extracted)."""
    from cryptography import x509
    from cryptography.hazmat.primitives.serialization import pkcs12

    _, cert, _ = pkcs12.load_key_and_certificates(paths.p12.read_bytes(), p12_password(paths.machine_id))
    try:
        served = x509.load_pem_x509_certificate((tls_dir / "plex-cert.pem").read_bytes())  # first PEM = leaf
    except (OSError, ValueError):
        return True
    return cert is None or cert != served


async def frontdoor_cert_loop(data_dir: Path) -> None:
    """Keep the front door's certificate in step with Plex's and reload nginx when it changes.

    Runs only when the front door is installed (its nginx config exists in the data dir).
    Compares certificates, not mtimes, so a renewal that happened while Cleanplex was not
    running is caught on the first check (#249).
    """
    conf = data_dir / "frontdoor" / "nginx.conf"
    tls_dir = data_dir / "tls"
    while True:
        try:
            if conf.exists():
                paths = find_plex_paths()
                if paths and paths.p12.exists() and await asyncio.to_thread(certificate_is_stale, paths, tls_dir):
                    await asyncio.to_thread(extract_certificate, paths, tls_dir)
                    await _reload_nginx(conf)
                    logger.info("Plex renewed its certificate; front door updated")
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            logger.warning("Front door certificate check failed: %s", exc)
        await asyncio.sleep(CERT_CHECK_S)


def write_frontdoor(data_dir: Path) -> Path:
    """Extract Plex's certificate and write the nginx config under `data_dir`; returns the config path.

    Raises FileNotFoundError when Plex's certificate does not exist (yet): Plex creates it only
    once the server is claimed and has registered with plex.tv.
    """
    paths = find_plex_paths()
    if not paths or not paths.p12.exists():
        raise FileNotFoundError("Plex certificate not found; set CLEANPLEX_PLEX_DATA / CLEANPLEX_PLEX_MACHINE_ID")
    cert, key = extract_certificate(paths, data_dir / "tls")
    conf_dir = data_dir / "frontdoor"
    conf_dir.mkdir(parents=True, exist_ok=True)
    logs_dir = data_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    # These two files are deliberately readable by a log shipper (CrowdSec) that
    # usually runs as a different user. Query strings are stripped from the
    # access log, so there is no Plex token in it. Pre-create them so nginx
    # inherits 0644 even though the app runs with umask 077.
    os.chmod(logs_dir, 0o755)
    for log_name in ("cleanplex-nginx-access.log", "cleanplex-nginx-error.log"):
        log_file = logs_dir / log_name
        log_file.touch(exist_ok=True)
        os.chmod(log_file, 0o644)
    for sub in ("body", "proxy", "fastcgi", "uwsgi", "scgi"):  # nginx creates only the last path part itself
        (conf_dir / "tmp" / sub).mkdir(parents=True, exist_ok=True)
    custom_dir = conf_dir / "custom"
    for sub in ("http", "server"):
        (custom_dir / sub).mkdir(parents=True, exist_ok=True)
    conf = conf_dir / "nginx.conf"
    conf.write_text(render_nginx_conf(
        cert, key, pid_path=str(conf_dir / "nginx.pid"), log_dir=str(conf_dir),
        logs_dir=str(logs_dir), custom_dir=custom_dir,
    ))
    return conf


def main() -> None:
    """`python -m cleanplex.frontdoor <data_dir>`: extract the certificate and write the nginx config.

    Used by the install scripts; prints the config path.
    """
    import sys

    data_dir_path = Path(sys.argv[1]) if len(sys.argv) > 1 else data_dir()
    try:
        print(write_frontdoor(data_dir_path))
    except FileNotFoundError as exc:
        raise SystemExit(str(exc))


if __name__ == "__main__":
    main()
