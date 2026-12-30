# Advanced

For builders who want to compile the image, update the booth from a computer,
stress-test it, or change the code.

## Build the image yourself

You need Git, Docker and at least 20 GB of free disk space. The first build
takes 30–60 minutes and writes the image to `.pi-gen/deploy/piccie.img`. Flash
it the same way as a downloaded image, choosing that file under **Use custom**.

### macOS

1. Install and start [Docker Desktop for Mac](https://docs.docker.com/desktop/setup/install/mac-install/).
2. In Terminal:

   ```bash
   git clone https://github.com/BananaStems/piccie.git
   cd piccie
   ./image/build-image.sh --docker
   ```

Keep Docker Desktop open until the build finishes.

### Linux

1. Install [Docker Engine](https://docs.docker.com/engine/install/) and check
   that `docker run hello-world` works without `sudo`.
2. Install the build tools (Debian or Ubuntu shown):

   ```bash
   sudo apt update
   sudo apt install -y git rsync python3
   ```

3. Clone and build:

   ```bash
   git clone https://github.com/BananaStems/piccie.git
   cd piccie
   ./image/build-image.sh --docker
   ```

### Windows (WSL 2)

Build inside Ubuntu on WSL 2, not from PowerShell.

1. In PowerShell as Administrator, install Ubuntu, then restart if asked:

   ```powershell
   wsl --install -d Ubuntu
   ```

2. Install [Docker Desktop for Windows](https://docs.docker.com/desktop/features/wsl/).
   Turn on **Use the WSL 2 based engine**, and turn on Ubuntu under **Settings →
   Resources → WSL Integration**.
3. In the Ubuntu terminal, install the tools and build inside your Linux home
   folder (not under `/mnt/c`, which is much slower):

   ```bash
   sudo apt update
   sudo apt install -y git rsync python3
   cd ~
   git clone https://github.com/BananaStems/piccie.git
   cd piccie
   ./image/build-image.sh --docker
   ```

### Faster rebuilds

After one full build, app-only changes can reuse the workspace:

```bash
./image/build-image.sh --docker --incremental
```

To continue a failed build without starting again:

```bash
./image/build-image.sh --docker --continue
```

## Update to a new release

The booth installs releases from GitHub by itself. Open **Settings → About**
and tap **Install update**. It works from any Wi-Fi with internet; no computer
is involved.

The card holds two copies of the system. The booth runs one while the update,
including Raspberry Pi OS, goes into the other. It then starts the new copy
once as a trial. Only when the engine, the touchscreen page and the camera work
does it stay; otherwise the booth restarts into the old copy. Losing power at
any point also brings the old copy back. Photos, events and settings are on
their own partition and are not touched.

If the screen stays black for ten minutes after an update, unplug the booth and
plug it in again. It starts the old copy.

Cards flashed before v1.2.0 have only one copy of the system and need one last
[move to a new card](#move-to-a-new-card). A release that changes the card layout
needs one too; the booth says so and changes nothing.

## Move to a new card

Flashing a card erases everything on it, so use a second card and keep the old
one untouched until you have checked the new one. The new layout keeps two copies
of the system, so a 32 GB card holds about 19 GB of photos: take a bigger card if
the old one is nearly full. You need
[SSH access](#send-your-own-code-over-wi-fi) and a copy of the repository.

1. With the old card in the booth, stay out of guest mode and wait until no
   uploads are pending. Then save its events, photos, templates and settings:

   ```bash
   ./scripts/copy-booth.sh save piccie.local booth.tar.gz
   ```

2. Shut down, take the old card out and label it.
3. Flash the new card and finish setup as in [Getting started](getting-started.md).
   Add your SSH public key during setup. Don't create an event yet.
4. The new card has its own SSH identity. Make your computer forget the old one:

   ```bash
   ssh-keygen -R piccie.local
   ```

5. Put everything back:

   ```bash
   ./scripts/copy-booth.sh restore piccie.local booth.tar.gz
   ```

The booth then opens with your old events and your old PIN. Links you already
shared keep working. Check the gallery before you reuse the old card, and never
run both cards: they would manage the same cloud photos.

`booth.tar.gz` holds guest photos and your cloud keys. Keep it private, and
delete it when you no longer need it. A restore stops without changing anything
if the new card already has events. Wi-Fi passwords, the SSH key and the
performance mode are not copied.

## Send your own code over Wi-Fi

This is for trying changes on your booth without making a release. App and
interface code installs over the network. You need an SSH key on the booth.

1. Make a key on your computer, if you don't have one:

   ```bash
   ssh-keygen -t ed25519 -f ~/.ssh/piccie_ed25519 -C piccie
   ```

2. Paste the contents of `~/.ssh/piccie_ed25519.pub` (the `.pub` file, never
   the private key) into **SSH public key** on the setup page. To open it
   later: **Settings → Operator access → Open on phone or computer**.
3. Tell SSH to use that key for the booth. Add this to `~/.ssh/config`, using
   your booth's IP address if `piccie.local` doesn't resolve:

   ```text
   Host piccie.local 192.168.1.145
     User pi
     IdentityFile ~/.ssh/piccie_ed25519
     IdentitiesOnly yes
   ```

4. From your copy of the repository, deploy:

   ```bash
   ./scripts/deploy.sh 192.168.1.145
   ```

The update switches over in one step and rolls back by itself if the health
check fails. Password login is disabled, so the key must be added first.

Changes to Raspberry Pi OS, Python dependencies, system services or the card
layout need a new image. The booth refuses code whose `requirements.txt` or
`constraints.txt` changed. Installing a release later replaces your own code.

## Run the soak test

Run this after assembling the booth, rebuilding the image, or changing
cooling or performance mode. Eight hours is recommended before a first event.
Don't let guests use the booth while it runs.

The test adds hundreds of strips to the event with the latest date. Create a test
event dated later than all your real ones, and delete it afterwards. Then, from a
computer whose [SSH key](#send-your-own-code-over-wi-fi) is on the booth:

```bash
ssh pi@piccie.local
DURATION_MINUTES=480 /data/app/current/scripts/pi_soak.sh
```

Keep that window open and the computer awake until it ends.

It runs the full three-photo flow over and over with the real camera and waits
until the booth has uploaded each strip and downloaded it again through its
guest link, unchanged. Along the way it watches temperature, throttling, memory,
storage, the upload backlog, Wi-Fi and the kiosk screen. A healthy run ends with
`soak_pass` and prints where the log is.

`SKIP_UPLOAD_CHECK=1` skips the cloud checks for development only. Never use it
to prove a booth is ready for an event.

## Logs and diagnostics

```bash
journalctl -u piccie-engine
```

The last two boot reports are kept in `/data/diag/piccie-boot-diag.txt` and
`/data/diag/piccie-boot-diag.previous.txt`. They include a boot count, power
and throttling warnings, service states and recent logs.

## Develop on your computer

Run Piccie without a Raspberry Pi:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt -r requirements-dev.txt
PICCIE_CAMERA=mock ./scripts/dev.sh
```

Open <http://127.0.0.1:8080> in a 1024×600 window. On a Mac,
`PICCIE_CAMERA=webcam` uses the built-in camera.

Run the checks:

```bash
.venv/bin/python -m pytest -q
node --test web/test/*.test.mjs
for f in $(git ls-files 'web/js/*.js'); do node --check "$f"; done
for f in $(git ls-files '*.sh'); do bash -n "$f"; done
```

Put local credentials in `config/local.json`; Git ignores it. See
[CONTRIBUTING.md](../CONTRIBUTING.md) for code guidelines and releases.
