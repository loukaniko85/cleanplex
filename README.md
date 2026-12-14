<p align="center"><img src="docs/images/cleanplex-logo.png" alt="Cleanplex logo" width="128"></p>

# Cleanplex

**Repo:** https://github.com/loukaniko85/Cleanplex · **Releases:** https://github.com/loukaniko85/Cleanplex/releases · **Images:** `ghcr.io/loukaniko85/cleanplex`

Cleanplex watches Plex playback and, for the accounts you choose, skips or mutes the parts of a film or episode that contain nudity, profanity or other flagged content. Scenes are found ahead of time by scanning your library, or imported from skip files other people made; playback is only a database lookup.

This is the **loukaniko85 fork** of [nazmolla/Cleanplex](https://github.com/nazmolla/Cleanplex). The scanner, front door and original UI come from upstream; this fork adds the sources, security hardening, UI and operational pieces below. Cleanplex is independent of Plex and is not made or endorsed by Plex.

## What this build adds

- **VideoSkip Exchange** as a second source. Search the free exchange and apply a human-graded `.skp` file from the *VideoSkip* page, or let a bounded background queue fetch missing titles. The catalogue is mirrored locally and refreshed every 24 hours.
- **SkipDB.** Its daily dump adds intro, recap, outro and preview timings.
- **WhenJumpScare.** Matches library films by **title/year** against WhenJumpScare's own search — no TMDB id is required — then applies human-timed jump-scare markers as their own `jumpscare` category. A rate-limited background sweep checks the library, verifies the matched title/year before applying, and caches matches and no-matches for seven days. The catalogue is never mirrored.
- **Coverage page.** Every title's source state (local, imported, available, missing), filters, and a bounded *Resolve selected* action that tries VideoSkip, SkipDB and a local scan.
- **Watched import folder.** Drop `.skp` / `.edl` / `.mcf` / `.txt` files in one folder; matching titles are imported once, successful files move to `done/`, and ambiguous names are reported instead of guessed.
- **Priority scanning.** Currently and recently watched titles run first, then recently added ones. *Prioritise selected* on Coverage makes a manual choice win.
- **System page and maintenance.** Inference provider, available providers, ffmpeg decoders, load/memory/uptime, queue, recent scan errors, disk and cache sizes. From here you can reset all scan results or delete downloaded detection models to start clean.
- **Manual segments.** Add a start/end range, category and skip/mute action from a title's expanded row, next to file and paste import.
- **Per-user profiles.** Adults, Teens, Kids or Custom on each user's row; a preset turns filtering on and sets the category levels.
- **GPU inference (optional).** The `-gpu` image uses CUDA for NudeNet and SigLIP when available, with automatic CPU fallback. The normal image stays CPU-only.
- **Imports that survive a rescan.** A rescan replaces detector output only; imported, subtitle, manual and external segments are kept.
- **Additive merging with provenance.** Overlapping same-category ranges are merged and every source is recorded; different categories stay separate so each viewer's strictness still decides.
- **Security hardening.** Loopback admin by default, optional Basic auth, read-only containers with dropped capabilities, digest-pinned images, Trivy/Dependabot automation, and token-free access logs. See [Security](#security).

## How it works

1. **Scan.** `ffmpeg` samples frames (5 s by default) inside the scan window. NudeNet finds exposed body parts; SigLIP optionally re-checks frames NudeNet passed. Flagged frames become segments, refined around the strongest frame. Titles with an imported skip file are not scanned.
2. **Direct playback.** Cleanplex polls Plex, and for a controllable client it seeks past a segment or lowers the volume, then verifies on the next tick that playback actually moved. No ML runs during playback.
3. **Front door.** Clients that accept no remote commands (Plex Web, phones, Apple TV) are filtered by nginx in front of Plex: the filtered ranges are removed from the HLS stream itself.
4. **Web UI.** Dashboard, Browse, Segments, Markers, Analytics, Coverage, System and Settings. Everything updates live over Server-Sent Events.

## Quick start

Docker is the supported install for this fork. The images include ffmpeg, nginx and the frontend; nothing else needs installing.

- CPU (multi-arch): `latest`, `cpu-latest`, `0.7.1`, `0.7`
- GPU (amd64): `gpu-latest`, `gpu`, `0.7.1-gpu`, `0.7-gpu`

The web UI has no login by default. Do not publish port 7979 to the internet without setting `CLEANPLEX_AUTH_PASSWORD` and HTTPS (see [Security](#security)).

### Docker: new setup (Plex and Cleanplex together)

```bash
git clone https://github.com/loukaniko85/Cleanplex.git
cd Cleanplex
cp .env.example .env      # set MEDIA_PATH, optionally PLEX_CONFIG, PUID, PGID, TZ
docker compose up -d
```

Claim Plex at `http://<host>:32400/web`; Cleanplex is at `http://<host>:7979`. The compose file joins Plex's network and publishes Plex's port through the front door.

### Docker: Plex already exists

Remove the `32400:32400` port mapping from your Plex container, then use [docker/compose.existing-plex.yml](docker/compose.existing-plex.yml). It publishes 32400 itself and reaches Plex by container name (`PLEX_HOST`, `PLEX_NETWORK`).

### Docker: Plex on host networking

Use [docker/compose.host-network.yml](docker/compose.host-network.yml). It adds an nftables redirect for the container's lifetime and needs a kernel with nftables. Many Synology models do not have it; use the existing-Plex file there.

### GPU inference (optional, amd64)

Install the NVIDIA Container Toolkit, then:

```bash
docker compose -f docker-compose.yml -f docker/compose.gpu.yml up -d
```

The overlay uses `ghcr.io/loukaniko85/cleanplex:gpu-latest` and exposes all GPUs so NVDEC works on multi-GPU hosts. The GPU image pins `onnxruntime-gpu==1.26.0` for CUDA 12.8; bump the CUDA base and the ORT pin together. CUDA is used only when onnxruntime exposes `CUDAExecutionProvider`, otherwise scans fall back to CPU.

Choose **CPU** or **CUDA** under Settings → Detection & Performance. An explicit choice wins over the container's `CLEANPLEX_INFERENCE_DEVICE=auto` default. **Hardware video decoding is a separate setting**: the GPU overlay does not change ffmpeg decode, and the device must be passed through for NVDEC/VAAPI.

**Multi-GPU hosts:** do not pass a single GPU by UUID if you also need ffmpeg NVDEC. A known NVIDIA/ffmpeg issue makes `CUDAExecutionProvider` work while `cuvidGetDecoderCaps` returns `CUDA_ERROR_NO_DEVICE`. Expose all GPUs, then constrain CUDA to one index with `CUDA_VISIBLE_DEVICES`. On Unraid, set the template's NVIDIA Visible Devices field to `all`.

### Unraid

The Community Apps template installs upstream's image. For this fork:

- **Plex on host networking (common on Unraid):** use [docker/compose.host-network.yml](docker/compose.host-network.yml). It adds `NET_ADMIN` and the nftables 32400→32480 redirect.
- **Plex in bridge mode:** copy [docker-compose.yml](docker-compose.yml) (it points at `ghcr.io/loukaniko85/cleanplex:0.7.1`) or add a container manually.
- Point *Plex appdata* at Plex's appdata folder.
- Mount media at the **same path Plex sees it at**. Add one media entry per Plex mount.

The container runs as the owner of the Plex config folder; override with `PUID`/`PGID`. Plex creates its certificate only after the server is claimed; until then Cleanplex waits and retries, and the web UI still works.

### Source install

<details>
<summary>Developers, or hosts that cannot run Docker</summary>

Requires Python 3.11+, Node.js, `ffmpeg`/`ffprobe`, and Plex on the same network.

```bash
git clone https://github.com/loukaniko85/Cleanplex.git
cd Cleanplex
pip install -e .
cd frontend && npm install && npm run build && cd ..
python -m cleanplex
```

Service installers:

```bash
sudo bash scripts/install-macos-service.sh [run_user]   # macOS
sudo cp cleanplex.service /etc/systemd/system/ && \
  sudo systemctl daemon-reload && sudo systemctl enable --now cleanplex  # Linux
./deploy.sh user@host [remote_dir]                      # remote Linux over SSH
```

On Windows, run `start.bat` and run it as the same account as Plex so the front door can read Plex's certificate.

The front door is optional on a source install:

```bash
sudo bash scripts/frontdoor/install.sh              # macOS / Linux
sudo bash scripts/frontdoor/install.sh --uninstall
```

Windows: run `scripts\frontdoor\install-windows.ps1` in an elevated PowerShell.

</details>

### Updating

```bash
docker compose pull && docker compose up -d
```

The database lives in the `cleanplex-data` volume. Source installs: `git pull`, then rebuild the frontend and restart.

## The front door

Plex's 2026 apps and Plex Web accept no remote commands, so live skipping cannot reach them. The front door fixes that for every client, in or out of the house.

- Plex's port 32400 is redirected to nginx on 32480. nginx uses Plex's own `plex.direct` certificate, so encrypted connections keep working, and streams video straight from Plex.
- For a filtered viewer playing a title with ranges their levels skip, Cleanplex refuses direct play, asks Plex for HLS and removes those ranges from the playlist. When keyframes are indexed the video is copied, not re-encoded, so 4K/HDR/Dolby Vision survive; otherwise Plex re-encodes.
- **Fail closed:** the original file, downloads and progressive/DASH streams of such a title are refused for that viewer. A filtered stream of a flagged title that bypassed the front door is stopped with a message.
- Everyone else, and unflagged titles, play exactly as before, direct play included.

Settings → **Stream Filtering**:

| Setting | Default | Notes |
|---|---|---|
| Mute segments in filtered streams | Leave | An HLS playlist cannot lower volume: profanity is either cut like a skip or left in |
| Stop streams that bypassed the front door | On | Acts only after the front door is installed |
| Plex Relay / DLNA | off | Both bypass the front door; keep them off for filtered viewers |

Limits: the viewer sees a shortened timeline; scrub-bar preview thumbnails are not filtered; downloads made before the front door are unfiltered.

**HTTPS only from outside.** A public client that reaches the front door over plain HTTP gets a `308` redirect to the same host over TLS, and the TLS response sends HSTS. LAN clients may keep using HTTP. Use the Plex `*.plex.direct` hostname, not the public IP literal, so the certificate validates; the redirect preserves the port in `Host`, including a manual public port.

### Custom rules and default limits

The generated config is rewritten on start and when Plex renews its certificate, so edits to `nginx.conf` do not survive. Persistent rules go in:

- `frontdoor/custom/http/*.conf` — `http` scope: zones, maps, upstreams.
- `frontdoor/custom/server/*.conf` — front-door `server` scope: `allow`/`deny`, extra locations, an inline CrowdSec nginx bouncer.

Both directories are created on first start. An example:

```nginx
# frontdoor/custom/server/10-monitoring.conf
location = /identity {
    allow 192.0.2.10;
    deny all;
    proxy_pass http://cleanplex_plex;
}
```

Do not redefine `location /` or reuse an existing `limit_req_zone` name; nginx will reject the duplicate.

The defaults already applied are:

- **50 concurrent connections per client IP** (`limit_conn`), including media.
- **50 requests/s with a 200-request burst** on the UI/API path (`location /`). Media paths are not request-limited, because players legitimately fetch segments in bursts during a seek.
- Excess returns **429**, not a dropped connection.

This is flood protection, not a WAF. For inline blocking, use the custom server hook with the CrowdSec nginx bouncer or an AppSec proxy.

## Skip sources and imports

| Format | Extension | Use |
|---|---|---|
| VideoSkip | `.skp` | Categories, severity and skip/mute actions |
| Kodi / MPlayer EDL | `.edl` | `start end action`; 0 cut, 1 mute, 2 scene, 3 commercial |
| MovieContentFilter | `.mcf` | Spec 1.1.0's category tree |
| Pasted list | `.txt` | Lines such as `00:12:30 - 00:13:05 nudity` |

Ways to import:

- **Sidecar.** Put `movie.skp` (or `.edl` / `.mcf`) next to `movie.mkv`. It is imported when the title is first discovered and the ML scan is skipped.
- **Browse.** Open a title's segments and use *Import skip files* to upload a file or paste a list.
- **VideoSkip page.** Search the exchange and apply a file with one click; an optional bounded queue fetches missing titles.
- **Watched folder.** Set the folder on the Coverage page (inside `CLEANPLEX_DATA`, e.g. `/data/import`); filenames like `Film (2020).skp` match by title and year. A sidecar `.json` can supply `title` or `year`. Successful files move to `done/`.
- **Jump scares (films).** Matched from the library by title/year; see below.

Imported timings are checked against the title's runtime, and files whose cues land far outside it are rejected. Overlapping same-category ranges merge; different categories stay separate. A rescan only replaces detector output, so imports, subtitles and manual segments survive.

Cleanplex imports skip files but never exports its own detections as cutting lists.

### Jump scares (films)

WhenJumpScare publishes human-timed jump-scare markers. Cleanplex:

- Searches **WhenJumpScare's own title index**; a library TMDB id is optional, not required.
- Accepts only an exact normalized title plus the same release year (or ±1 for metadata differences). Fuzzy results are rejected, because a wrong remake is worse than no match.
- Verifies the movie page's title/year slug before applying anything.
- Applies the markers as category `jumpscare`, action skip, at one request per second.
- Starts a background sweep over the library when the **VideoSkip** page opens. Progress shows checked / matched / no-match / failed; the task continues server-side if the tab closes.
- Caches both matches and no-matches for seven days. A film is skipped while its result is fresh.
- Shows `N jump scares`, `no scares`, `no match`, `matched` or `not checked` in the picker. Selecting a film fetches it immediately; **Fetch missing** covers the visible list; **Check library** starts the whole sweep manually.

`jumpscare` has its own per-viewer level, separate from `fear`: Kids (3) and Teens (2) apply both minor and major scares (Teens only major), and Adults (0) apply neither unless their level is raised. Existing WhenJumpScare segments are migrated to the new category, and each viewer's `jumpscare` level is seeded from their previous `fear` level so filtering does not silently loosen.

## Detection and tuning

**NudeNet** is the local body-part detector. A frame is flagged when an enabled label reaches its threshold (the global confidence threshold, or a per-label override). The bundled `320n` model is fastest; `640m` is larger and downloads on first use.

**SigLIP fallback** (off by default, ~815 MB) re-checks frames NudeNet passed, catching wide, dim or partly hidden scenes. It compares the whole frame with text descriptions and only fires on enabled labels, repeated over consecutive frames. It is skipped at/after the Plex credits marker because credits read as nudity.

**False-positive verifier** (off by default) learns from your verdicts. Mark wrong segments as false positives and correct labels; then train it under Settings → SigLIP Fallback. A label needs at least 30 rejected and 30 kept examples before it gets a model. The level (5/10/20%) is how many good segments you accept losing.

Practical tuning:

1. Review segments; thumbs-down wrong ones and correct wrong labels. Both are kept as feedback.
2. Check **Analytics → Accuracy** for false-positive rates and mean scores per detector and label.
3. Raise per-label thresholds where false positives cluster. Move a little at a time; raising also drops real hits.
4. Train the verifier for things thresholds cannot separate, such as clothed bed scenes, swimming and credits.
5. Use *Rescan Titles → scanned by an older scanner* after changing detection settings.

Detection is statistical. Imported human-graded files are the most accurate source where they exist.

## Users and strictness

Each Plex account can be filtered independently. A profile sets a 0–4 level per category; a segment fires when *level + severity* exceeds 4.

| Severity | Examples | Skipped at level |
|---|---|---|
| high | exposed genitalia, exposed female breast | 1–4 |
| medium | exposed buttocks, anus, belly | 2–4 |
| low | covered genitalia, covered female breast | 3–4 |
| minimal | feet, armpits, faces, male chest | 4 |

Imported files use MovieContentFilter's low/medium/high. A multi-label segment takes its highest severity. `blank` and `blur` actions appear in some files but cannot be applied through Plex; they are logged and ignored.

Profanity comes from subtitles: matching lines become `mute` segments, tagged with the audio track's language so a dub is not muted in the wrong places. Violence, drugs and fear have no local detector; import files where humans graded them.

## Web UI

- **Dashboard** — active streams, controllability, scanner state, queue and recent skips. *Skip* seeks a controllable client; the badge says whether a stream is being cut and why not.
- **Browse** — libraries, shows, seasons, movies and episodes in one tree. Search, filters (actors, rating, year, scan date, status), sorting, bulk scan/ignore/delete, per-title segment and marker views, manual add, imports, previews and jump-to-segment.
- **Analytics** — detections per label, skip history, accuracy and false positives, with list and gallery views.
- **VideoSkip** — search the exchange and import a file, and the jump-scare picker: title/year matching, automatic library sweep, progress and per-film status.
- **Coverage** — source status per title, resolve and prioritise actions, the watched-import folder setting, and *Scan now*.
- **System** — inference and hardware, host load/memory/uptime, queue, recent errors, disk, caches, and maintenance.
- **Settings** — Plex connection, users, playback, scan scope/schedule, detectors, segments, imports, performance and maintenance.

Per-user profiles are on each user's row: **Adults** (default), **Teens**, **Kids** or **Custom**. Choosing a preset enables filtering and sets levels; editing a level by hand marks the profile Custom.

## Security

This fork is built to be safe to run next to Plex on a home network. It does not claim to be a hardened internet-facing service: the admin UI has no login unless you add one, so network isolation is the first control.

**What this build adds over a plain upstream install:**

| Layer | Protection |
|---|---|
| Admin surface | Bridge compose files bind 7979 to `127.0.0.1`; optional HTTP Basic auth covers the whole UI, API and MCP endpoint; cross-origin API access is refused unless allowlisted; the SPA sends a restrictive CSP, `nosniff`, `DENY` framing and no-referrer |
| Exposure | Only Plex's 32400 is published. The front door proxies Plex paths only; it cannot reach the admin API. 7979, 7981 and 32480–32482 are loopback/internal and should be blocked at the host firewall |
| Containers | Read-only root filesystem, `no-new-privileges`, all capabilities dropped except the five the entrypoint needs, 256 MB `/tmp` tmpfs, PID and log limits. The host-network variant adds only `NET_ADMIN` |
| Logs and client identity | Query strings are stripped so `X-Plex-Token` never reaches a log; `X-Forwarded-For` / `X-Real-IP` preserve the real client for Plex and CrowdSec |
| Supply chain | Base images pinned by digest, nginx pinned by package version, weekly rebuild, Trivy image scan with SARIF, Dependabot for Docker/pip/npm/Actions, and a weekly nginx stable bump |
| Data safety | Scans run locally; the Plex token is never returned to the browser; model, feedback and cache deletion is explicit and protected; maintenance actions refuse to run during a scan; no Docker socket is mounted |

The strongest controls are network isolation and, if you expose the UI, Basic auth. This is not a WAF or a TLS terminator: put the admin UI behind HTTPS. Scanning is local; this build does not sync to the community service.

**The UI and API have no login by default.** Anyone who can reach 7979 can change settings, scan, import and delete. For remote access, set `CLEANPLEX_AUTH_PASSWORD` (and optionally `CLEANPLEX_AUTH_USER`, default `admin`) and put it behind HTTPS. Startup logs a warning while no password is set; set `CLEANPLEX_REQUIRE_AUTH=1` to refuse to start without one. Cross-origin API calls are refused unless listed in `CLEANPLEX_CORS_ORIGINS`.

**Only publish Plex's 32400.** The front door proxies Plex paths only; it does not expose the admin API. Block 7979, 7981 and 32480–32482 from the internet. Keep a default-deny inbound policy and use CrowdSec/bouncers for repeat offenders.

**CrowdSec and the real client IP.** The front door sends `X-Forwarded-For` and `X-Real-IP` to Plex, and Plex adopts the address (`Using X-Forwarded-For: … as remote address`). Plex's `Completed:`/`Request:` lines still log the socket peer — the Cleanplex container — so a Plex-log parser sees `172.x.x.x`. **Read the front-door access log instead**, where the first field is the real client:

```yaml
# /etc/crowdsec/acquis.d/cleanplex.yaml (path on the CrowdSec host)
filenames:
  - /mnt/user/appdata/cleanplex/logs/cleanplex-nginx-access.log
labels:
  type: nginx
```

Use `crowdsecurity/nginx` or your existing nginx parser. The log is nginx combined format; query strings are stripped so `X-Plex-Token` never reaches CrowdSec.

Mount the `logs` subdirectory into CrowdSec (for example `/mnt/user/appdata/cleanplex/logs:/var/log/cleanplex:ro`). The data root stays `0700`; the two nginx log files are created `0644` so a shipper running as another user can read them.

**A CrowdSec agent on another proxy does not cover 32400.** If SWAG (or another reverse proxy) handles 80/443 and Plex is port-forwarded separately on 32400, the SWAG agent only sees 80/443. Add the Cleanplex access log to the same CrowdSec agent, or run a second agent for the Plex forward, and make sure the bouncer applies to the published 32400 path.

**Keep Plex patched.** The front door narrows what is exposed, but it proxies Plex's API; it does not fix Plex vulnerabilities. Treat Plex updates as part of the security boundary.

**Container hardening.** Every compose file now applies the same policy to the Cleanplex service: all capabilities dropped except `CHOWN`, `DAC_OVERRIDE`, `FOWNER`, `SETGID`, `SETUID`, `no-new-privileges`, a read-only root with a 256 MB `/tmp`, PID and log limits, and `umask 077` on the data directory. The host-network variant adds only `NET_ADMIN` for the redirect.

What is still your responsibility:

- **Never expose the Docker API without protection.** Plain `tcp://…:2375` is root on the host: anyone who can reach it can start a privileged container. Use the Unix socket, SSH (`DOCKER_HOST=ssh://…`), or a socket proxy with an endpoint allowlist on a private management network. If Dozzle/Portainer need it, put that access behind Authelia/VPN too.
- **If using `network_mode: service:plex`, Plex shares localhost with Cleanplex.** A compromised Plex container can reach `127.0.0.1:7979`. Set `CLEANPLEX_AUTH_PASSWORD` even on a LAN-only setup, or use the existing-Plex compose file with a separate network.
- **Bind 7979 to loopback** and put it behind SWAG/Authelia, or require Basic auth. A host-network install with `CLEANPLEX_HOST=0.0.0.0` and no password is LAN-open.
- **Do not run as `PUID=0`.** The entrypoint drops to `PUID:PGID`; root defeats that. Use the Plex config owner or an unprivileged UID.
- **Mount `/data` with `noexec,nosuid,nodev`** on Linux if you use a bind mount. The database and models need read/write, not execution.
- **Set memory/CPU limits** (`mem_limit`, `cpus`, or `deploy.resources.limits`) so a runaway scan or model load cannot take the host down.
- **Keep secrets out of `docker inspect`.** Use `CLEANPLEX_AUTH_PASSWORD_FILE` and `CLEANPLEX_PLEX_TOKEN_FILE` with Docker `secrets:` instead of the plain environment variables.
- **Protect backups.** `backups/` contains the Plex token and your settings; do not sync it to a public share.

Docker secrets example:

```yaml
services:
  cleanplex:
    secrets: [plex_token, admin_password]
    environment:
      CLEANPLEX_PLEX_TOKEN_FILE: /run/secrets/plex_token
      CLEANPLEX_AUTH_PASSWORD_FILE: /run/secrets/admin_password
secrets:
  plex_token:
    file: ./secrets/plex_token
  admin_password:
    file: ./secrets/admin_password
```

**Image hygiene.** Base images are digest-pinned and nginx is pinned by package version. CI rebuilds weekly and after advisories, scans images with Trivy, uploads SARIF, and lets Dependabot propose base-image, pip, npm and Actions updates. A weekly workflow checks nginx.org stable and commits the bump; it does not follow mainline.

## Data, backups and maintenance

Everything lives in the data folder (`~/.cleanplex`, or `CLEANPLEX_DATA`):

| Path | What | Housekeeping |
|---|---|---|
| `cleanplex.db` | SQLite database (WAL) | A consistent backup is written daily; the newest 7 are kept |
| `thumbnails/`, `hover/`, `feedback/` | Segment thumbnails, hover loops, verifier frames | Removed with their segment; a sweep clears unreferenced files |
| `posters/` | Cached Plex artwork | Refreshed after 7 days; untouched files removed after 30 |
| `previews/` | On-demand segment clips | Deleted after 14 days or when the folder passes 500 MB |
| `models/` | NudeNet 640m, SigLIP, verifier | Kept until you delete models from System |

**System → Maintenance:**

- **Reset scans** deletes every segment, clears derived thumbnails/clips and returns all titles to pending, then rebuilds the queue. Settings, users, feedback and skip history are kept.
- **Delete models** removes downloaded NudeNet 640m and SigLIP weights so the next scan downloads them again. The bundled 320n model is untouched.
- Both actions refuse to run while a scan is active.

Restore a backup by stopping the service and copying a file from `backups/` over `cleanplex.db`.

## Configuration

All settings are in the web UI under `http://<host>:7979/settings`. Defaults are sensible; the ones worth knowing:

| Setting | Default | Notes |
|---|---|---|
| Scan window | 23:00–06:00 | Background scanning runs here; *Scan now* ignores it |
| Scan frame interval | 5000 ms | Lower catches shorter scenes but scans slower |
| Scanner workers | 2 | More parallel scans, more CPU/memory |
| Confidence threshold | 0.6 | Lower is more sensitive |
| Detector labels | exposed parts | Only selected labels can trigger segments |
| Segment merge gap / min hits | 12 s / 1 | How nearby frames group and how many are needed |
| Refinement step | 500 ms | Re-samples flagged windows for a better thumbnail and bounds |
| Seek before / after | 3 s each | Fallback skipping; front-door cuts use exact edges |
| Content ratings | all | Only scan/filter matching ratings |
| Hover previews | on | Short loops rendered inside their own window or when idle |
| Skip history retention | 90 days | Pruned at startup |
| Watched import folder | blank | Folder inside `CLEANPLEX_DATA` (e.g. `/data/import`) scanned for `.skp`/`.edl`/`.mcf`/`.txt`; set on Coverage |
| Inference device | auto | `auto`, `cpu` or `cuda`; explicit choice wins over the env default |
| ffmpeg threads | 0 (auto) | Cap per decode; 2–4 helps when several workers saturate the CPU |

Environment variables for Docker and service installs:

| Variable | Default | Purpose |
|---|---|---|
| `CLEANPLEX_DATA` | `~/.cleanplex` | Database, caches and models |
| `CLEANPLEX_PORT` / `CLEANPLEX_HOST` | `7979` / `0.0.0.0` | Web UI bind |
| `CLEANPLEX_AUTH_USER` / `CLEANPLEX_AUTH_PASSWORD` | `admin` / none | Optional HTTP Basic auth for UI, API and MCP |
| `CLEANPLEX_AUTH_PASSWORD_FILE` | none | Read the Basic auth password from a file instead (Docker secret) |
| `CLEANPLEX_REQUIRE_AUTH` | `0` | `1` refuses to start unless an auth password above is configured |
| `CLEANPLEX_PLEX_DATA` | per OS | Folder containing Plex's config (e.g. `/plex-config`) |
| `CLEANPLEX_PLEX_UPSTREAM` | `127.0.0.1:32400` | Where the front door reaches Plex |
| `CLEANPLEX_PLEX_URL` / `CLEANPLEX_PLEX_TOKEN` | from Plex | Docker: set Plex access without the UI |
| `CLEANPLEX_PLEX_TOKEN_FILE` | none | Read the Plex token from a file instead (Docker secret) |
| `CLEANPLEX_PLEX_MACHINE_ID` | from Plex | Plex's `ProcessedMachineIdentifier` when it cannot be read from preferences |
| `CLEANPLEX_FRONTDOOR` | `1` | `0` runs without nginx or stream filtering |
| `CLEANPLEX_CONFIGURE_PLEX` | `1` | Turn Plex Relay/DLNA off on first start |
| `CLEANPLEX_REDIRECT` | — | Host-network mode: `nft` redirects 32400 to 32480 |
| `PUID` / `PGID` | Plex config owner | Container user/group |
| `CLEANPLEX_NGINX` | `nginx` | Binary used to reload the front door |
| `CLEANPLEX_INFERENCE_DEVICE` | `auto` | Default device; an explicit UI choice wins |
| `CLEANPLEX_PROXY_PORT` / `CLEANPLEX_PROXY_HOST` | `7981` / `127.0.0.1` | Stream proxy; loopback unless the front door runs elsewhere |
| `CLEANPLEX_IMPORT_ROOT` | data dir | Import folders must resolve inside this |
| `CLEANPLEX_CORS_ORIGINS` | none | Allowed cross-origin callers |
| `CLEANPLEX_NICE` | `10` | Lower CPU priority so Plex wins |
| `CLEANPLEX_LOG_FILE` | stdout | Rotated log file instead of stdout |
| `CLEANPLEX_CATALOG_MIRROR` / `CLEANPLEX_CATALOG_REFRESH_HOURS` | `1` / `24` | VideoSkip catalogue mirror |
| `CLEANPLEX_SKIPDB_MIRROR` / `CLEANPLEX_SKIPDB_REFRESH_HOURS` | `1` / `24` | SkipDB dump mirror |
| `CLEANPLEX_SKIPDB_DUMP_URL` | SkipDB release URL | Override the dump location |
| `CLEANPLEX_WHENJUMPSCARE_URL` | whenjumpscare.com | Jump-scare lookup base |

## Troubleshooting

- **A filtered title errors instead of playing.** The front door refuses what it cannot filter (original file, downloads, non-HLS). Play it again from the app to get the filtered stream.
- **Scans are slow or the host is busy.** Raise the frame interval, lower workers, keep hardware decoding on, cap `ffmpeg_threads` at 2–4, and leave SigLIP off if you do not need it.
- **Too many false positives.** Raise per-label thresholds, then train the verifier. Imported files are usually better than any detector.
- **Posters missing on remote clients.** Cleanplex proxies Plex images through its own origin; hard-refresh the browser.
- **Plex unavailable after installing the front door.** Uninstall it immediately (`scripts/frontdoor/install.sh --uninstall`), then check `http://<server>:32480/identity` from another device and read `cleanplex-nginx-error.log`.
- **A rated title is missing from Browse.** Check the content-rating filter in Settings; `PG` is not `PG-13`.

## Development

- Backend: Python 3.11+, FastAPI, SQLite (`aiosqlite`), onnxruntime.
- Frontend: React + Vite in `frontend/`.
- Tests: `pytest` for the backend and `npm test` (Vitest) for the UI.
- Build the UI into `cleanplex/web/static` with `cd frontend && npm run build`.
- The front door config is generated by `cleanplex/frontdoor.py`; it is rewritten on start and when Plex renews its certificate.
- The MCP endpoint is `POST /mcp` on the web port; it has the same auth as the rest of the API.

## Upstream and license

This fork tracks [nazmolla/Cleanplex](https://github.com/nazmolla/Cleanplex). The scanner, SigLIP pipeline, false-positive verifier, front door and original UI are upstream's work; upstream's [documentation](https://nazmolla.github.io/Cleanplex/) is still the reference for behavior shared by both. This repository documents and ships the fork's changes.

GNU General Public License v3.0 — see [LICENSE](LICENSE).
