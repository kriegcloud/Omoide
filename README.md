<div align="center">
  <img src="frontend/public/brand/omoide_header_dark.png" alt="logo" width="200"/>
</div>

[![Buy Me a Coffee](https://img.shields.io/badge/buy%20me%20a%20coffee-donate-yellow?logo=buymeacoffee&style=flat-square)](https://buymeacoffee.com/einaeffchen)

# Omoide
**Offline-first Memory Organization & Intelligent Discovery Engine**

Omoide is a self-hosted, offline-capable photo and video library designed for privacy and longevity. It uses local AI to organize your media, making it searchable and discoverable without sending a single byte to the cloud.

> **Data safety warning**
>
> Always keep verified backups of your media.
> Never import your only irreplaceable originals into any system you did not build and fully validate yourself.

---

## 📥 Download - Now also available on macOS!

**[Download the latest binary release](https://github.com/EinAeffchen/Omoide/releases/latest)**

> #### First launch on macOS
>
> The app is ad-hoc signed but not notarized, so Gatekeeper will block it on the first open.
> 
> 1. Unzip the downloaded `.app.zip` — you'll get `omoide-....app`
> 2. Move it to your **Applications** folder (optional but recommended)
> 3. **Double-click** the app → macOS shows *"cannot be opened because the developer cannot be verified"*
> 4. Open **System Settings → Privacy & Security**, scroll down, and click **Open Anyway**
> 5. Confirm in the dialog — the app opens normally from now on
> 
> Alternatively, right-click (or Control-click) the `.app` → **Open** → **Open** skips the warning in one step.


*Also available as a [Docker container](#-quick-start-docker).*


---

## ✨ Key Features

### 🔒 Private & Offline
- **100% Local**: No cloud services, no subscriptions. Your data stays on your drive.
- **Offline-First**: Works fully offline after the initial model download.
- **Portable**: Run it as a desktop app on Windows/Linux/MacOS or host it via Docker.

### 🧠 Intelligent Organization
- **Face Recognition**: Automatically detects and clusters faces. Name them once, and Omoide finds them everywhere.
- **Semantic Search**: Search for "dog in the snow" or "birthday party" using natural language. Powered by OpenCLIP (Available since 0.6.0 search for known people with free text e.g. "Sam playing Baseball" and Omoide will automatically filter for images of the detected Person named Sam playing Baseball).
- **Auto-Tagging**: Optional AI categorization of your images, default tags exist, new tags can be added manually via config.
- **Co-appearance Graph**: Visualize how people in your library are connected and detecte friendship and family circles based on co-appearance counts.

### ⚡ Powerful Tools
- **Duplicate Detection**: Find and clean up exact or near-duplicates using perceptual hashing.
- **Map View**: Explore your photos on a world map. Edit or add GPS data directly.
- **Video Support**: Scans and plays videos, automatically detecting and extracting scenes for easy preview and free-text search.
- **Orphan Face Management**: Review and merge fragmented face clusters.

### 🛠️ Flexible Management
- **Multiple Profiles**: Switch between different libraries easily.
- **Read-Only Mode**: safely serve your archive to others.
- **Background Tasks**: Robust task management for scanning and processing large libraries.

---

## 📸 Screenshots

| Library Grid | Media Detail |
|:---:|:---:|
| ![Library grid](docs/screenshots/library-grid.png) | ![Media detail](docs/screenshots/media-detail.png) |

| Semantic Search | People Overview |
|:---:|:---:|
| ![Text search](docs/screenshots/search-text.png) | ![People overview](docs/screenshots/people-list.png) |

| Map View | Co-appearance Graph |
|:---:|:---:|
| ![Map](docs/screenshots/map.png) | ![Co-Appearance Graph](docs/screenshots/coappearance-graph.png) |

---

## 🚀 Quick Start (Docker)

Perfect for NAS or always-on servers.

1.  **Copy the template**:
    ```bash
    cp .env.template .env
    cp omoide.env.example omoide.env
    ```

2.  **Configure `.env`**:
    Set your media directories and ports.
    Ensure the folders you set in your .env actually exist in your system, to prevent permission issues on automatic creation.


3.  **Run**:
    ```bash
    docker compose up -d
    ```

4.  **Open**: `http://localhost:8123`

> **Note for arm64**: Ensure `sqlite-vec` matches your platform (e.g. 0.1.7a2) and build with `docker buildx` or `make build-image-arm64`. Alternatively use the Docker Hub image as set in the docker-compose.yml

---

## 🖥️ Personal workstation profile

`docker-compose.workstation.yml` is a separate profile for personal,
non-commercial use under the PolyForm Noncommercial License. It does not change
the stock `docker-compose.yml` deployment.

The profile builds a small local image from the exact Omoide v0.7.0 image. The
local image overlays the patched backend modules and rebuilds the frontend used
by this profile. It leaves the upstream image unchanged.

### Relationship to upstream

From v1.0 upstream Omoide is a Rust rewrite (axum server and Dioxus UI under
`rust/`); it removed the Python backend, the React frontend and Alembic. This
fork keeps developing the Python/React app. Upstream merges carry `rust/` in
the tree so later syncs stay clean, but nothing here builds or runs it, and
`.dockerignore` keeps it out of the workstation image. The last upstream
Python release merged in is 0.7.7; upstream's XMP migration was renumbered to
`60e3d6a4d398` because its id collides with this fork's demographics migration.

The profile binds the removable-media mount parent under `/app/media` with
write access and mount propagation, so reattached drives become visible without
recreating the container. The backend media read-only guard is disabled in this
profile. Rename, move, conversion, metadata edits, and deletion can therefore
modify source files. Automatic scan cleanup is disabled and duplicates default
to keep; these defaults do not prevent manual file mutations. Keep backups of
source media before using those actions.

The runtime also uses a read-only container filesystem, a non-root user, no
Linux capabilities, `no-new-privileges`, a PID ceiling, bounded local logs, no
core dumps, and a private scratch tmpfs. `/app/data` and the mounted media
root are persistently writable. The HTTP port is published on `127.0.0.1` only; Omoide does not provide
authentication and must not be exposed directly to a LAN or the internet.
The workstation image also rejects non-loopback Host headers, cross-origin
browser mutations, and framing. Those controls prevent ordinary CSRF, DNS
rebinding, and clickjacking from a hostile website; they are not authentication
against another process already running on the workstation.

Mount both media roots and create a private data directory before starting the
container:

```bash
install -d -m 0700 /absolute/path/to/omoide-data
```

The profile refuses to create missing bind-mount paths, which catches path
typos before Docker can create an empty directory in their place. The data
directory contains the catalog, face crops, thumbnails, logs, and configuration
and must not be world-readable.

Copy the identity-first application environment file:

```bash
cp omoide.workstation.env.example omoide.env
```

This workstation example keeps face detection and person clustering available,
but leaves scans, cleanup, and clustering operator-initiated. It also keeps all
duplicate files. `PRESENTATION_MODE=false` is intentional because scanning and
processing tasks must remain callable. This profile permits source-media writes;
for a read-only deployment, both the media bind mount and the backend's
`DOCKER_MEDIA_READ_ONLY` setting must be changed together before deployment.

The pinned upstream image is the CPU build, so the example sets
`PREFER_GPU=false`. It also disables image embeddings and automatic tagging to
avoid downloading and running the separate semantic-search and tagging
workloads during an identity-first pass. Re-enable those two settings later if
you want semantic search or automatic labels; doing so adds model downloads,
storage, and processing time but is not required for face clustering.

Create `.env` beside the Compose file and set absolute host paths:

```dotenv
PORT=8123
# Parent directory udisks mounts removable drives under; bind-mounted as
# /app/media with rslave propagation so re-attached drives are picked up live.
HOST_MEDIA_MOUNT_ROOT=/run/media/<user>
# Per-drive host paths (must live under HOST_MEDIA_MOUNT_ROOT); used to map
# container paths back to host paths in exports.
HOST_MEDIA_DIR_T7=/run/media/<user>/T7
HOST_MEDIA_DIR_T7XFER=/run/media/<user>/T7XFER
HOST_DATA_DIR=/absolute/path/to/omoide-data
ENV_FILE=omoide.env

# Optional: use a compatible base image or choose a different local image tag.
# OMOIDE_IMAGE=registry.example/omoide:tag@sha256:digest
# OMOIDE_WORKSTATION_IMAGE=omoide-workstation:local
```

Keep both environment files private after creating them:

```bash
chmod 0600 .env omoide.env
```

Both media roots must already be mounted before starting the service. They are
exposed independently as `/app/media/T7` and `/app/media/T7XFER`, which keeps
their identities distinct in Omoide while presenting one combined catalog.
Automatic scanning is disabled: mounting a drive starts no media traversal.
Use **Tasks & Processing → Scan for New Files** when you are ready. Stop the
service before unmounting or physically disconnecting either drive.

The map uses the public OpenStreetMap raster-tile service without an API key,
and place searches use the public Nominatim service. No media bytes are sent to
either service, but those requests disclose your public IP and the viewed map
area or typed place query. Avoid the map pages, or self-host those services, if
that network metadata is sensitive.

Validate the resolved configuration before starting it:

```bash
docker compose --env-file .env -f docker-compose.workstation.yml config --quiet
```

Start Omoide and wait for its `/api/version` health check:

```bash
docker compose --env-file .env -f docker-compose.workstation.yml up --build --detach --wait
```

Open `http://127.0.0.1:8123`. Follow the service logs or stop the profile with:

```bash
docker compose --env-file .env -f docker-compose.workstation.yml logs --follow
docker compose --env-file .env -f docker-compose.workstation.yml down
```

Back up the SQLite catalog with a consistent online snapshot (including data
still present in the WAL):

```bash
python3 scripts/backup_workstation_database.py \
  --data-dir /absolute/path/to/omoide-data \
  --keep 14
```

The command verifies each snapshot before atomically publishing it under the
private `backups/` directory. Catalog backups preserve curation and identity
assignments; they do not duplicate source media. Store an additional encrypted
copy on a different device if you need protection from failure of the data
disk itself.

---

## 🖥️ Quick Start (Desktop Development)

Requirements: Python 3.12+, FFmpeg, Node 20+.
For Windows: .NET Framework [Download .NET](https://dotnet.microsoft.com/en-us/download/dotnet-framework)

```bash
# 1. Build Frontend
cd frontend && npm ci && npm run build && cd ..

# 2. Run Backend
uvicorn app.main:app --host 127.0.0.1 --port 8123
```

To build a standalone binary (the exact same build path used by GitHub
Actions):
```bash
uv run python scripts/build_desktop.py
```

This command installs the frontend from `package-lock.json`, synchronizes the
locked Python build environment, stamps the version, builds `main.spec`, and
applies the Windows VC runtime workaround. Do not use the ignored legacy
`local.spec` for release testing.

---

## 📱 Syncing Photos From Your Phone

Omoide doesn't need its own phone app: let a sync app copy new photos into a folder on your computer, and Omoide's auto-scan imports them from there. Omoide itself stays reachable only from your computer.

**1. Pick an app**

| Phone | App | Notes |
| --- | --- | --- |
| Android | [Syncthing-Fork](https://github.com/Catfriend1/syncthing-android) | Free, encrypted, pairs with Syncthing on your computer via QR code. |
| Android | [FolderSync](https://foldersync.io/) | Uploads to an SMB share / SFTP on your computer. |
| iPhone | [PhotoSync](https://www.photosync-app.com/) | Uploads to SMB / SFTP / WebDAV or its free desktop companion. |
| iPhone | [Möbius Sync](https://www.mobiussync.com/) | Syncthing client for iOS. |

**2. Set up the folder in Omoide**

1. Create a folder for the phone, e.g. `Pictures/Phone/Pixel`, and point the app at it.
2. In Omoide, go to **Configuration → Media directories**, add the folder and tick **Read only**. This way Omoide never changes these files, so they always match the copy on your phone.
3. Enable **Auto scan** and pick an interval (e.g. 15 minutes). New photos show up after the next scan.

**Keep your photos safe**

- **Upload, don't mirror.** Set the app to only *copy* new photos to the computer. With two-way sync, deleting photos on the phone to free up space also deletes them from your computer.
  - FolderSync / PhotoSync: use an "upload only" / "to remote" job and don't enable "delete source" on the computer side.
  - Syncthing: set the phone folder to *Send Only* and the computer folder to *Receive Only*, then enable **Ignore Delete** in the computer folder's advanced settings.
- **Leave "Auto Clean on Scan" off** if you might ever move or remove files on the phone side on purpose.
- **Never forward Omoide's port to the internet.** To sync while away from home, use a VPN such as [Tailscale](https://tailscale.com/) between phone and computer.
- **iPhone:** iOS limits background uploads, so syncing happens when the app gets a chance to run. In PhotoSync, enable an auto-transfer trigger (e.g. when arriving home or when charging) or use a Shortcuts automation.

Omoide skips hidden folders (like Syncthing's `.stversions`) and files that are still being copied, so half-transferred photos are imported once they're complete.

---

## 🧩 How It Works

- **Backend**: [FastAPI](https://fastapi.tiangolo.com/) + [SQLModel](https://sqlmodel.tiangolo.com/) (SQLite).
- **Vector Search**: [sqlite-vec](https://github.com/asg017/sqlite-vec) for high-performance similarity search.
- **AI Models**:
    - **Vision**: [OpenCLIP](https://huggingface.co/docs/hub/open_clip) models (ONNX exports) for embeddings and search.
    - **Inference**: [ONNX Runtime](https://onnxruntime.ai/) for all models, GPU accelerated via DirectML on Windows.
    - **Faces**: [InsightFace](https://github.com/deepinsight/insightface) (ONNX) for detection and recognition.
    - **Clustering**: [HDBSCAN](https://scikit-learn.org/stable/modules/generated/sklearn.cluster.HDBSCAN.html)/[Chinese Whispers](https://chinese-whispers.readthedocs.io/latest/tutorial/) for grouping faces.
    - **Scene detection**: [scenedetect](https://www.scenedetect.com/)
- **Frontend**: [React](https://react.dev/) + [MUI](https://mui.com/).

---

## 📄 License

**PolyForm Noncommercial License 1.0.0**
Free for personal, non-commercial use. See `LICENSE.md` for details.

---

## ❤️ Support

Omoide is a passion project maintained in my free time. If it helps you rediscover your memories, consider supporting its development!

[**☕ Buy Me a Coffee**](https://buymeacoffee.com/einaeffchen)
