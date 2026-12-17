# Build guide: personal offline AI server on RHEL

A step-by-step guide for turning an old laptop into a **private AI server** that runs locally, without internet access, and is reachable from only one computer on the home network. The main [README](../README.md) describes the current state of the server; this guide is the full procedure.

**Stack:** Red Hat Enterprise Linux 10 · Ollama (systemd service) · Open WebUI (Podman Quadlet) · firewalld · SELinux (enforcing) · key-only SSH · Prometheus + Grafana

```
   Windows PC (192.168.1.50)                 ThinkPad T14 Gen2 (192.168.1.20)
 ┌──────────────────────────┐   LAN    ┌──────────────────────────────────────┐
 │ Browser → :3000, :3001   │ ───────► │ firewalld: only .50 allowed          │
 │ SSH (key) → :22          │          │  ├─ Open WebUI  0.0.0.0:3000 (Podman)│
 └──────────────────────────┘          │  ├─ Grafana     0.0.0.0:3001 (Podman)│
                                       │  └─ Ollama      127.0.0.1:11434      │
                                       │ no default route → no internet       │
                                       └──────────────────────────────────────┘
```

> All IP addresses in this guide (`192.168.1.20` for the server, `192.168.1.50` for the Windows PC, `192.168.1.1` for the router, `192.168.1.0/24` for the network) are **examples**. Replace them with your own.

---

## Contents

1. [Hardware and expectations](#1-hardware-and-expectations)
2. [Preparation: RHEL ISO and Developer subscription](#2-preparation-rhel-iso-and-developer-subscription)
3. [Bootable USB with Rufus](#3-bootable-usb-with-rufus)
4. [Installing RHEL (wiping Windows)](#4-installing-rhel-wiping-windows)
5. [Registration and system update](#5-registration-and-system-update)
6. [Laptop as a server (lid, sleep)](#6-laptop-as-a-server-lid-sleep)
7. [Static IP address](#7-static-ip-address)
8. [Key-only SSH](#8-key-only-ssh)
9. [Ollama as a systemd service](#9-ollama-as-a-systemd-service)
10. [Model: qwen3:30b-a3b (32 GB RAM)](#10-model-qwen330b-a3b-32-gb-ram)
11. [Open WebUI in Podman (Quadlet)](#11-open-webui-in-podman-quadlet)
12. [How it works: Ollama, the model, knowledge and local RAG](#12-how-it-works-ollama-the-model-knowledge-and-local-rag)
13. [firewalld: access from the Windows PC only](#13-firewalld-access-from-the-windows-pc-only)
14. [Cutting internet access (LAN stays)](#14-cutting-internet-access-lan-stays)
15. [SELinux notes](#15-selinux-notes)
16. [Verification checklist](#16-verification-checklist)
17. [Monitoring: Prometheus + Grafana](#17-monitoring-prometheus--grafana)
18. [Temporarily enabling internet for updates](#18-temporarily-enabling-internet-for-updates)
19. [Troubleshooting](#19-troubleshooting)
20. [References](#20-references)

---

## 1. Hardware and expectations

| Component | Value |
|---|---|
| Laptop | Lenovo ThinkPad T14 Gen 2 (AMD) |
| CPU | AMD Ryzen 7 PRO 5850U (8 cores / 16 threads) |
| GPU | integrated Radeon (Vega) graphics, **not used** for AI |
| Disk | 512 GB NVMe SSD |
| RAM | 32 GB (check with `free -h`) |

**Important:** the integrated GPU is not supported by Ollama/ROCm, so models run **on the CPU**. That is why this server uses **one** chat model, `qwen3:30b-a3b`: a MoE (*Mixture of Experts*) model with 30B parameters, of which only ~3B are active per token. Quality is close to a large model, while CPU speed is closer to a small one. Don't expect GPU-level speed.

Because RAM is shared with the integrated GPU, set the smallest possible graphics memory (UMA Frame Buffer) in the BIOS (F1 at boot → *Config → Display*) to leave more RAM for models.

---

## 2. Preparation: RHEL ISO and Developer subscription

1. Create a free account at [developers.redhat.com](https://developers.redhat.com/register).
2. Signing in gives you the **Red Hat Developer Subscription for Individuals**: a no-cost subscription for **up to 16 systems** (physical or virtual). It lasts a year and renews.
3. Download the ISO from [developers.redhat.com/products/rhel/download](https://developers.redhat.com/products/rhel/download):
   - choose **RHEL 10.x, x86_64, Binary DVD** (`rhel-10.x-x86_64-dvd.iso`, about 8 GB). The DVD image contains all packages and needs no internet during installation.
4. (Recommended) verify the SHA-256 checksum in PowerShell and compare it with the one on the site:

```powershell
Get-FileHash .\rhel-10.x-x86_64-dvd.iso -Algorithm SHA256
```

---

## 3. Bootable USB with Rufus

You need a USB stick of at least 16 GB (everything on it will be erased). On the Windows PC, run [Rufus](https://rufus.ie):

| Option | Value |
|---|---|
| Device | your USB stick |
| Boot selection | RHEL ISO |
| Partition scheme | **GPT** |
| Target system | **UEFI (non CSM)** |
| File system | leave the default |

Click **START**. Rufus asks which mode to write the image in: choose **"Write in DD Image mode"**. DD mode copies the ISO bit for bit and is the reliable choice for the RHEL installer. In ISO mode the installer failed with *"invalid device specification"* because it could not find its installation source.

---

## 4. Installing RHEL (wiping Windows)

> ⚠️ This step **permanently erases Windows and all data** on the laptop. Back up everything you need first.

1. Plug the USB into the ThinkPad, power it on and keep pressing **F12** (Boot Menu). Select the USB device.
   - Secure Boot can stay on: RHEL is signed and boots normally.
2. Choose **Install Red Hat Enterprise Linux 10.x**.
3. In the installer:
   - **Language / Keyboard / Time & Date** as you like (time zone `Europe/Belgrade`).
   - **Installation Destination:** select the NVMe disk and reclaim the space (**Reclaim space → Delete all**). I used **Standard partitions** and left **~200 GB unallocated** for LVM practice later.
   - **Software Selection:** **Server** (no graphical environment) is enough.
   - **Root account:** leave it locked (*Disable root account*).
   - **User creation:** create your user (e.g. `marko`) and tick **Make this user administrator** (member of `wheel`, can use `sudo`).
4. **Begin Installation** → when done, **Reboot** and remove the USB.

---

## 5. Registration and system update

The laptop needs internet (cable or Wi-Fi) for this step. Log in locally and run:

```bash
# Register with your Red Hat account
sudo rhc connect
# or the classic way:
# sudo subscription-manager register --username <your_rh_account>

# Check
sudo subscription-manager status
sudo dnf repolist

# Update and reboot
sudo dnf -y update
sudo reboot
```

New accounts use *Simple Content Access*, so `subscription-manager attach` is not needed: registering is enough.

Basic tools needed later (`zstd` is required by the Ollama installer):

```bash
sudo dnf -y install podman curl tar zstd policycoreutils-python-utils
```

---

## 6. Laptop as a server (lid, sleep)

So the server doesn't go to sleep when the lid is closed:

```bash
sudo mkdir -p /etc/systemd/logind.conf.d
sudo tee /etc/systemd/logind.conf.d/10-server.conf >/dev/null <<'EOF'
[Login]
HandleLidSwitch=ignore
HandleLidSwitchExternalPower=ignore
HandleLidSwitchDocked=ignore
EOF
sudo systemctl restart systemd-logind

# Disable suspend/hibernate completely
sudo systemctl mask sleep.target suspend.target hibernate.target hybrid-sleep.target
```

Tip: keep the laptop on the charger and, if the BIOS offers it, cap battery charging (e.g. at 80%) to extend battery life.

---

## 7. Static IP address

First find the connection and interface names:

```bash
nmcli connection show
nmcli device status
```

In the examples below the connection name is in the `CON` variable (e.g. `enp2s0f0` for cable, or the Wi-Fi network name). Wi-Fi works, but a cable is more stable if the router has a free port.

In this step **gateway and DNS stay**, because we still need internet to install Ollama and Open WebUI. We cut it in step 14.

```bash
CON="enp2s0f0"   # replace with your connection name

sudo nmcli connection modify "$CON" \
  ipv4.method manual \
  ipv4.addresses 192.168.1.20/24 \
  ipv4.gateway 192.168.1.1 \
  ipv4.dns "192.168.1.1" \
  connection.autoconnect yes

sudo nmcli connection up "$CON"
ip -4 addr show
```

On the router, exclude `192.168.1.20` from the DHCP pool (or create a DHCP reservation) to avoid conflicts. Do the same for the Windows PC (static address or DHCP reservation), because the firewall rules depend on its IP address.

---

## 8. Key-only SSH

**On the Windows PC** (PowerShell), create a key:

```powershell
ssh-keygen -t ed25519 -C "windows-pc"
```

Windows has no `ssh-copy-id`, so copy the public key like this (still using the password):

```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub | ssh marko@192.168.1.20 "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys"
```

Check that login works **without a password**: `ssh marko@192.168.1.20`.

**On the server**, disable password login. RHEL reads files in `/etc/ssh/sshd_config.d/` alphabetically and the **first** value set wins, so a file prefixed `10-` takes precedence over the system `50-redhat.conf`:

```bash
sudo restorecon -Rv ~/.ssh

sudo tee /etc/ssh/sshd_config.d/10-hardening.conf >/dev/null <<'EOF'
PasswordAuthentication no
KbdInteractiveAuthentication no
PermitRootLogin no
PubkeyAuthentication yes
AllowUsers marko
EOF

sudo sshd -t && sudo systemctl reload sshd
sudo sshd -T | grep -Ei 'passwordauth|permitroot|kbdinteractive'
```

> Don't close your current SSH session until you have confirmed in a **new** window that key login still works.

---

## 9. Ollama as a systemd service

The official install script installs the binary, creates the `ollama` user and the `ollama.service` systemd unit:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

By default Ollama listens on `127.0.0.1:11434`. That is exactly what we want: the API is **not** exposed to the network, and Open WebUI reaches it locally. We still set it explicitly via `OLLAMA_HOST` in an override file:

```bash
sudo systemctl edit ollama
```

In the editor, between the comments, add (repo file: [`systemd/ollama.service.d/override.conf`](../systemd/ollama.service.d/override.conf)):

```ini
[Service]
Environment="OLLAMA_HOST=127.0.0.1:11434"
Environment="OLLAMA_KEEP_ALIVE=30m"
Environment="OLLAMA_MAX_LOADED_MODELS=2"
```

`OLLAMA_MAX_LOADED_MODELS=2` lets the chat model (`qwen3:30b-a3b`, ~19 GB) and a small embedding model for RAG (`nomic-embed-text`, ~0.3 GB) sit in RAM together, so the chat model isn't evicted every time Open WebUI indexes a document. A second large model would not fit in 32 GB next to this one.

Loading ~19 GB from the SSD takes ~14 s, so `OLLAMA_KEEP_ALIVE=30m` (the model stays in RAM 30 minutes after the last question) is a good compromise. Use `-1` to keep it loaded permanently.

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now ollama
sudo systemctl restart ollama

systemctl status ollama --no-pager
ss -tlnp | grep 11434        # must show 127.0.0.1:11434, NOT 0.0.0.0
curl http://127.0.0.1:11434/api/version
```

> **Never** set `OLLAMA_HOST=0.0.0.0` on this server. The Ollama API has no authentication, so anyone on the network could use it.

---

## 10. Model: qwen3:30b-a3b (32 GB RAM)

This server uses **a single chat model**: `qwen3:30b-a3b`. Pull it **while internet is still on** (or later, temporarily, per step 18).

```bash
ollama pull qwen3:30b-a3b        # ~19 GB
ollama pull nomic-embed-text     # for local RAG (chapter 12), ~0.3 GB
ollama list
ollama run qwen3:30b-a3b "Write one sentence about Belgrade."
ollama ps                        # how much RAM the model uses
```

Models are stored in `/usr/share/ollama/.ollama/models`.

| Model | Size | Role |
|---|---|---|
| `qwen3:30b-a3b` | ~19 GB (Q4) | the only chat model: explanations, code, Linux commands, analysis |
| `nomic-embed-text` | ~0.3 GB | embeddings for RAG only, not for chat |

**RAM budget (32 GB):** model ~19 GB + context (KV cache) ~1 to 4 GB depending on conversation length + RHEL, Open WebUI and monitoring ~2 to 3 GB. That leaves a few GB of headroom. So:

- don't raise the context (`num_ctx`) more than needed, a larger context costs extra RAM,
- don't run a second large model at the same time,
- set the minimum integrated-graphics memory in the BIOS (chapter 1).

**Why this model:** "30b" is the total number of parameters (knowledge), "a3b" means only ~3B are active per token (speed). On a CPU without a GPU it is the best quality/speed trade-off that fits in 32 GB.

**Thinking:** qwen3 can "think out loud" before answering. That gives better answers to harder questions but takes longer. Open WebUI shows it as a collapsible block. Add `/no_think` to the end of a message for quick answers.

### Open WebUI with one model

- In *Admin Panel → Settings → Models* set `qwen3:30b-a3b` as the default model and hide `nomic-embed-text` from the chat model list (it's only for RAG).
- **Variants via system prompts:** in *Workspace → Models* you can create several "roles" on top of the same model (e.g. "Linux tutor", "Code review"), each with its own system prompt and parameters. They cost no extra RAM, since the same model is underneath.

### A note on learning

A local model is a **great tutor**: it patiently explains concepts, builds examples and asks review questions, all offline. But **always verify commands and facts** in official documentation (`man`, `--help`, docs.redhat.com) before running them, especially anything with `sudo`, `rm`, `firewall-cmd` or `nmcli`. Models can invent options that don't exist or mix up versions (e.g. RHEL 7 and RHEL 10). Use it to understand the "why" and the docs to confirm the "how".

---

## 11. Open WebUI in Podman (Quadlet)

Open WebUI runs as a **rootless** Podman container managed by systemd through a *Quadlet* file. The container uses the host network (`Network=host`), so it reaches Ollama at `127.0.0.1:11434` and listens on port **3000** itself.

Let user services run even when you're not logged in:

```bash
sudo loginctl enable-linger $USER
mkdir -p ~/.config/containers/systemd
```

Create `~/.config/containers/systemd/open-webui.container` (repo file: [`quadlets/user/open-webui.container`](../quadlets/user/open-webui.container)):

```ini
[Unit]
Description=Open WebUI
After=network-online.target

[Container]
Image=ghcr.io/open-webui/open-webui:main
ContainerName=open-webui
Network=host
Volume=open-webui:/app/backend/data
Environment=PORT=3000
Environment=OLLAMA_BASE_URL=http://127.0.0.1:11434
Environment=OFFLINE_MODE=true
Environment=HF_HUB_OFFLINE=1

[Service]
Restart=always
TimeoutStartSec=900

[Install]
WantedBy=default.target
```

> Watch the registry name: `ghcr.io` (GitHub Container Registry). A typo such as `ghrc.io` makes the pull fail and the service never starts; `journalctl --user -u open-webui` shows it right away.

Start it:

```bash
podman pull ghcr.io/open-webui/open-webui:main   # ~2+ GB, while internet is on
systemctl --user daemon-reload
systemctl --user start open-webui
systemctl --user status open-webui --no-pager
journalctl --user -u open-webui -f               # follow logs (Ctrl+C to exit)
```

> Run `systemctl --user` from a real login as that user (SSH or console). After `su - marko` there is no systemd user session and you get "Failed to connect to bus".

Quadlet services are **not** enabled with `systemctl enable`. Start at boot comes from the `[Install]` section in the `.container` file (together with `enable-linger`).

**First start:** open `http://192.168.1.20:3000` (after step 13, only from the Windows PC). **The first account you create becomes the administrator.** Create it right away, then disable new sign-ups in *Admin Panel → Settings → General*.

---

## 12. How it works: Ollama, the model, knowledge and local RAG

### Ollama is not the model

- **Ollama** is the *runtime*: a program that loads the model into RAM, runs it on the CPU and offers an HTTP API on `127.0.0.1:11434`. On its own it "knows" nothing.
- The **model** (here `qwen3:30b-a3b`) is one large file of **weights**: billions of numbers learned during training on a huge amount of text. `ollama pull` just downloads that file.
- **Open WebUI** is only the interface (chat in the browser) that sends questions to Ollama and shows the answers.

### Where the model's knowledge comes from

- Everything the model "knows" is baked into the weights during training. On this server the model **does not search the internet** and doesn't learn from your conversations; the weights never change.
- Every model has a **knowledge cutoff**: the date up to which training data was collected. It knows nothing about events after that date.
- The model generates text by predicting the next token by probability. When it lacks real knowledge it often "fills the gap" with a convincing but wrong answer. This is called **hallucination**. Smaller models hallucinate more than large ones, and large ones aren't immune either, so always check facts (commands, numbers, quotes).

### Local RAG: the model answers from your documents

**RAG** (*Retrieval-Augmented Generation*) solves the knowledge problem without retraining: your documents are split into chunks, each chunk is turned into a vector by an **embedding model**, and for each question Open WebUI finds the most similar chunks and inserts them into the prompt. The model then answers from those passages and can cite the source. Everything stays local.

To keep this **fully offline**, Ollama also does the embedding (instead of a model Open WebUI would otherwise download from the internet):

1. *Admin Panel → Settings → Documents*: **Embedding Model Engine** = `Ollama`, **Embedding Model** = `nomic-embed-text`. Save. (If you change the embedding model later, re-index documents already imported.)
2. *Workspace → Knowledge → +*: create a collection (e.g. "RHEL notes") and upload files (PDF, TXT, Markdown, DOCX...).
3. In the chat type `#`, pick the collection and ask your question. The answer will cite parts of the documents.
4. (Optional) *Workspace → Models → +*: create a "model" on top of `qwen3:30b-a3b` with the collection permanently attached and a system prompt like *"Answer only from the attached documents; if the answer isn't there, say you don't know."* This further reduces hallucinations.

Note: RAG doesn't make the model smarter, it only puts the right facts into its context. Quality depends on the documents and on how much context the model can take (more context costs more RAM).

---

## 13. firewalld: access from the Windows PC only

> Status: **not done yet** (see README, next steps).

The default `public` zone on RHEL allows `ssh`, `cockpit` and `dhcpv6-client` **to everyone**. We remove that and allow only the Windows PC (`192.168.1.50`), and only for SSH, Open WebUI and Grafana. Port **11434 is never opened**.

```bash
WIN=192.168.1.50   # Windows PC IP

sudo firewall-cmd --get-active-zones

# Remove the generally allowed services
sudo firewall-cmd --permanent --zone=public --remove-service=ssh
sudo firewall-cmd --permanent --zone=public --remove-service=cockpit
sudo firewall-cmd --permanent --zone=public --remove-service=dhcpv6-client

# Allow only the Windows PC: SSH, Open WebUI (3000) and Grafana (3001)
sudo firewall-cmd --permanent --zone=public \
  --add-rich-rule="rule family=\"ipv4\" source address=\"$WIN/32\" service name=\"ssh\" accept"
for P in 3000 3001; do
  sudo firewall-cmd --permanent --zone=public \
    --add-rich-rule="rule family=\"ipv4\" source address=\"$WIN/32\" port port=\"$P\" protocol=\"tcp\" accept"
done

sudo firewall-cmd --reload
sudo firewall-cmd --zone=public --list-all
```

Expected output: `services:` empty, `ports:` empty and three `rich rules`.

> ⚠️ All commands are `--permanent`, so they only apply on `--reload`. If you're working over SSH, run the whole block at once and **from the `$WIN` address**, or you'll lose the connection after the reload.

---

## 14. Cutting internet access (LAN stays)

> Status: **not done yet** (see README, next steps).

Idea: the server has **no default route and no DNS**. It only knows the local network `192.168.1.0/24` (that route comes automatically from the IP address), so the Windows PC can reach it, but the server can't reach the internet.

```bash
CON="enp2s0f0"

sudo nmcli connection modify "$CON" \
  ipv4.gateway "" \
  ipv4.never-default yes \
  ipv4.dns "" \
  ipv4.ignore-auto-dns yes \
  ipv6.method disabled

sudo nmcli connection up "$CON"
```

What each option does:

| Option | Effect |
|---|---|
| `ipv4.gateway ""` | removes the gateway (router) from the configuration |
| `ipv4.never-default yes` | NetworkManager never creates a default route on this connection, even if DHCP offers one |
| `ipv4.dns ""` + `ipv4.ignore-auto-dns yes` | no DNS servers, no name resolution |
| `ipv6.method disabled` | IPv6 fully off on the interface (prevents "leaking" through the router's IPv6 route) |

If the server is on **Wi-Fi** (the same Wi-Fi as the Windows PC), `CON` is the Wi-Fi connection name and everything above applies the same: Wi-Fi stays on, just without gateway and DNS. If the server is on **cable** and you don't use Wi-Fi, turn Wi-Fi off so it can't bring in a default route:

```bash
nmcli radio wifi off      # ONLY if the server uses a cable!
```

Note: firewalld on RHEL doesn't filter outgoing traffic by default. Here isolation is done through **routing** (there's no path to the internet), which is simple and easy to verify.

---

## 15. SELinux notes

SELinux stays in **Enforcing** mode. Don't disable it.

```bash
getenforce                      # expected: Enforcing
sudo ausearch -m avc -ts recent # was anything blocked?
```

- **Ollama** runs as a systemd service with its default files in `/usr/share/ollama`. A standard install needs no changes.
- **Moving models** to another directory (via `OLLAMA_MODELS`): the directory must belong to the `ollama` user, and if SELinux blocks access, assign it a suitable context and apply it:

  ```bash
  sudo semanage fcontext -a -t var_lib_t "/data/ollama(/.*)?"
  sudo restorecon -Rv /data/ollama
  ```
- **Podman** with a named volume (`open-webui:/app/backend/data`) sets correct labels by itself. If you bind-mount a host directory instead, add `:Z`, e.g. `Volume=%h/open-webui-data:/app/backend/data:Z`.
- **SSH keys**: after creating `~/.ssh` by hand, always run `restorecon -Rv ~/.ssh`, otherwise `sshd` can't read `authorized_keys`.
- If you see an AVC denial, `sudo sealert -a /var/log/audit/audit.log` (package `setroubleshoot-server`) explains the cause and suggests a fix.

---

## 16. Verification checklist

**On the server:**

```bash
# 1. No default route and no IPv6 addresses
ip route                          # NO "default via ..." line
ip -6 addr show                   # empty (except possibly lo)

# 2. Internet is unreachable
ping -c 2 -W 2 1.1.1.1            # must fail: "Network is unreachable"
curl -m 5 https://ollama.com      # must fail: "Could not resolve host"

# 3. LAN works
ping -c 2 192.168.1.50            # Windows PC answers (if Windows doesn't block ICMP)

# 4. Ports
sudo ss -tlnp | grep -E '11434|3000|3001|9091|:22'
#   127.0.0.1:11434 → ollama (local only)
#   *:3000          → open-webui
#   *:3001          → grafana
#   127.0.0.1:9091  → prometheus (local only)
#   *:22            → sshd

# 5. Services
systemctl is-active ollama ollama-exporter node-exporter prometheus grafana
systemctl --user is-active open-webui
sudo firewall-cmd --zone=public --list-rich-rules
getenforce
```

**From the Windows PC (PowerShell):**

```powershell
Test-NetConnection 192.168.1.20 -Port 3000    # TcpTestSucceeded : True
Test-NetConnection 192.168.1.20 -Port 3001    # TcpTestSucceeded : True
Test-NetConnection 192.168.1.20 -Port 22      # TcpTestSucceeded : True
Test-NetConnection 192.168.1.20 -Port 11434   # TcpTestSucceeded : False
Test-NetConnection 192.168.1.20 -Port 9091    # TcpTestSucceeded : False
ssh marko@192.168.1.20                        # login without a password
```

Open `http://192.168.1.20:3000`, pick the model and send a message.

**From any other device on the network** (e.g. a phone): `http://192.168.1.20:3000` must not open.

---

## 17. Monitoring: Prometheus + Grafana

Goal: graphs of CPU load, RAM, temperature and disk, plus **Ollama speed** (tokens/s, latency) over time. Everything runs locally and offline.

```
node_exporter   127.0.0.1:9100 ─┐
ollama_exporter 127.0.0.1:9877 ─┼─► Prometheus 127.0.0.1:9091 ─► Grafana 0.0.0.0:3001 ◄── Windows PC
Prometheus (itself)            ─┘
```

Only Grafana is reachable from the network (and only from the Windows PC). All exporters and Prometheus listen on `127.0.0.1`. The monitoring containers run as **rootful** Quadlets in `/etc/containers/systemd/`, because `node_exporter` has to see the whole system.

> Prometheus uses port **9091**, not the usual 9090: on RHEL, port 9090 is taken by Cockpit (`cockpit.socket`). `sudo ss -tlnp | grep 9090` shows it.

### 17.1 Pull the images in advance (while internet is on)

```bash
sudo podman pull quay.io/prometheus/node-exporter:latest
sudo podman pull quay.io/prometheus/prometheus:latest
sudo podman pull docker.io/grafana/grafana-oss:latest
sudo podman images
```

Since the images are local, the Quadlets use them without internet. (For stability you can pin a specific version instead of `latest`.)

### 17.2 node_exporter (CPU, RAM, temperature, disk)

`/etc/containers/systemd/node-exporter.container` (repo: [`quadlets/system/node-exporter.container`](../quadlets/system/node-exporter.container)):

```ini
[Unit]
Description=Prometheus node_exporter

[Container]
Image=quay.io/prometheus/node-exporter:latest
ContainerName=node-exporter
Network=host
PodmanArgs=--pid=host
Volume=/:/host:ro,rslave
SecurityLabelDisable=true
Exec=--path.rootfs=/host --web.listen-address=127.0.0.1:9100

[Service]
Restart=always

[Install]
WantedBy=multi-user.target
```

`SecurityLabelDisable=true` is needed because the container reads the host's whole root filesystem (read-only), which SELinux would otherwise block. The other containers stay under SELinux protection.

CPU temperature comes from the `hwmon` collector (Ryzen chip `k10temp`; the ThinkPad also has a `thinkpad` sensor with fan speed).

### 17.3 Ollama exporter (tokens/s and latency)

A small Python exporter with no extra libraries: every 10 minutes it sends a short prompt through `/api/generate` and computes metrics from the response (`eval_count`, `eval_duration`, `total_duration`, `load_duration`, `prompt_eval_duration`, all in nanoseconds). From `/api/ps` it reads which models are currently in RAM.

Code: [`exporter/ollama_exporter.py`](../exporter/ollama_exporter.py), installed as `/usr/local/bin/ollama_exporter.py`.

systemd service `/etc/systemd/system/ollama-exporter.service` (repo: [`systemd/ollama-exporter.service`](../systemd/ollama-exporter.service)):

```ini
[Unit]
Description=Ollama Prometheus exporter
After=ollama.service
Wants=ollama.service

[Service]
ExecStart=/usr/bin/python3 /usr/local/bin/ollama_exporter.py
Environment=BENCH_MODELS=qwen3:30b-a3b
Environment=BENCH_INTERVAL=600
DynamicUser=yes
Restart=always

[Install]
WantedBy=multi-user.target
```

```bash
sudo install -m 755 exporter/ollama_exporter.py /usr/local/bin/ollama_exporter.py
sudo systemctl daemon-reload
sudo systemctl enable --now ollama-exporter
curl -s http://127.0.0.1:9877/metrics | grep -v '^#'
```

The first benchmark values appear after the first measurement (about thirty seconds). Notes:

- Each benchmark briefly loads the CPU and keeps the model in RAM (because of `OLLAMA_KEEP_ALIVE`). Don't set the interval below 5 minutes.
- The benchmark uses the same model as chat, so it costs no extra RAM. If the model wasn't loaded, the first measurement includes loading (~14 s), visible in `ollama_bench_load_seconds`.
- `"think": false` turns off qwen3 "thinking" so measurements are comparable.

### 17.4 Prometheus

`/etc/prometheus/prometheus.yml` (repo: [`prometheus/prometheus.yml`](../prometheus/prometheus.yml)), written in compact flow style to avoid indentation mistakes:

```yaml
global: {scrape_interval: 15s}
scrape_configs:
  - {job_name: prometheus, static_configs: [{targets: ["127.0.0.1:9091"]}]}
  - {job_name: node,       static_configs: [{targets: ["127.0.0.1:9100"]}]}
  - {job_name: ollama, scrape_interval: 30s, static_configs: [{targets: ["127.0.0.1:9877"]}]}
```

`/etc/containers/systemd/prometheus.container` (repo: [`quadlets/system/prometheus.container`](../quadlets/system/prometheus.container)):

```ini
[Unit]
Description=Prometheus

[Container]
Image=quay.io/prometheus/prometheus:latest
ContainerName=prometheus
Network=host
Volume=/etc/prometheus:/etc/prometheus:Z
Volume=prometheus-data:/prometheus
Exec=--config.file=/etc/prometheus/prometheus.yml --storage.tsdb.path=/prometheus --storage.tsdb.retention.time=30d --web.listen-address=127.0.0.1:9091

[Service]
Restart=always

[Install]
WantedBy=multi-user.target
```

`:Z` gives the directory an SELinux label the container is allowed to read. Prometheus flags use **two dashes** (`--config.file`); with a single dash the container exits right away (`podman logs prometheus` shows why).

### 17.5 Grafana

Prometheus as a data source is configured automatically (provisioning), repo: [`grafana/provisioning/datasources/prometheus.yml`](../grafana/provisioning/datasources/prometheus.yml):

```yaml
apiVersion: 1
datasources:
  - name: Prometheus
    type: prometheus
    access: proxy
    url: http://127.0.0.1:9091
    isDefault: true
```

`/etc/containers/systemd/grafana.container` (repo: [`quadlets/system/grafana.container`](../quadlets/system/grafana.container)):

```ini
[Unit]
Description=Grafana
After=prometheus.service

[Container]
Image=docker.io/grafana/grafana-oss:latest
ContainerName=grafana
Network=host
Volume=grafana-data:/var/lib/grafana
Volume=/etc/grafana/provisioning:/etc/grafana/provisioning:Z
Environment=GF_SERVER_HTTP_PORT=3001
Environment=GF_ANALYTICS_REPORTING_ENABLED=false
Environment=GF_ANALYTICS_CHECK_FOR_UPDATES=false
Environment=GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false
Environment=GF_USERS_ALLOW_SIGN_UP=false

[Service]
Restart=always

[Install]
WantedBy=multi-user.target
```

Start all monitoring services:

```bash
sudo systemctl daemon-reload
sudo systemctl start node-exporter prometheus grafana
sudo ss -tlnp | grep -E '9091|9100|9877|3001'
curl -s http://127.0.0.1:9091/api/v1/targets | grep -o '"health":"[a-z]*"'   # all "up"
```

Open `http://192.168.1.20:3001`. The first login is `admin` / `admin`, and Grafana immediately asks for a new password. (Port 3001 is opened for the Windows PC in step 13.)

### 17.6 Grafana dashboards

Ready-made system dashboard: "Node Exporter Full" (ID `1860` on grafana.com). Import it while internet is on (*Dashboards → New → Import*), or download the JSON and upload it as a file.

My own "AI server" dashboard (*Dashboards → New → Add visualization → Prometheus*) with these panels:

| Panel | Type | PromQL |
|---|---|---|
| CPU load (%) | Time series | `100 - avg(rate(node_cpu_seconds_total{mode="idle"}[2m])) * 100` |
| RAM usage (%) | Gauge | `(1 - node_memory_MemAvailable_bytes / node_memory_MemTotal_bytes) * 100` |
| CPU temperature (°C) | Time series | `max(node_hwmon_temp_celsius * on(chip) group_left(chip_name) node_hwmon_chip_names{chip_name="k10temp"})` |
| Free disk space | Stat | `node_filesystem_avail_bytes{mountpoint="/"}` |
| Generation speed (tok/s) | Time series, per model | `ollama_bench_tokens_per_second` |
| Total latency (s) | Time series | `ollama_bench_total_seconds` |
| Model load (s) | Bar chart | `ollama_bench_load_seconds` |
| Models in RAM | Stat + table | `ollama_loaded_models`, `ollama_loaded_model_bytes` |
| Ollama up? | Stat (1 = green, 0 = red) | `ollama_up` |

Interesting questions this answers: do tokens/s drop when the temperature rises (laptop thermal throttling), how much RAM stays free while the model is loaded, and how often the model gets reloaded (spikes in `ollama_bench_load_seconds`). For thresholds (e.g. temperature > 90 °C) you can add a Grafana alert.

Export the dashboard as JSON (*Share → Export*) and keep it in [`grafana/dashboards/`](../grafana/dashboards/).

---

## 18. Temporarily enabling internet for updates

When you need `dnf update`, a new model or a new Open WebUI version, temporarily restore gateway and DNS, do the work, and cut internet again. Two small scripts make this easy.

`/usr/local/sbin/net-on`:

```bash
#!/usr/bin/env bash
set -euo pipefail
CON="enp2s0f0"
nmcli connection modify "$CON" ipv4.gateway 192.168.1.1 ipv4.never-default no \
  ipv4.dns "192.168.1.1" ipv4.ignore-auto-dns no
nmcli connection up "$CON"
echo "Internet ON. Don't forget: sudo /usr/local/sbin/net-off"
```

`/usr/local/sbin/net-off`:

```bash
#!/usr/bin/env bash
set -euo pipefail
CON="enp2s0f0"
nmcli connection modify "$CON" ipv4.gateway "" ipv4.never-default yes \
  ipv4.dns "" ipv4.ignore-auto-dns yes ipv6.method disabled
nmcli connection up "$CON"
ip route | grep -q '^default' && { echo "ERROR: default route still exists"; exit 1; }
echo "Internet OFF (LAN works)."
```

```bash
sudo chmod 750 /usr/local/sbin/net-on /usr/local/sbin/net-off
```

On RHEL, `sudo` doesn't search `/usr/local/sbin` (`secure_path`), so call the scripts by full path.

A typical maintenance session:

```bash
sudo /usr/local/sbin/net-on
sudo dnf -y update
curl -fsSL https://ollama.com/install.sh | sh        # updates Ollama (override stays)
ollama pull qwen3:30b-a3b                            # model update
ollama pull nomic-embed-text
podman pull ghcr.io/open-webui/open-webui:main
systemctl --user restart open-webui
sudo podman pull quay.io/prometheus/node-exporter:latest quay.io/prometheus/prometheus:latest docker.io/grafana/grafana-oss:latest
sudo systemctl restart node-exporter prometheus grafana
sudo /usr/local/sbin/net-off
sudo needs-restarting -r || sudo reboot              # reboot if the kernel was updated
```

> `nmcli connection up` briefly interrupts the network. Over SSH the connection usually comes back by itself, but it's safer to run these from the laptop or inside `tmux`.

---

## 19. Troubleshooting

| Symptom | Cause and fix |
|---|---|
| Installer: "invalid device specification" | The USB was written in Rufus ISO mode. Rewrite it in **DD** mode with **GPT/UEFI**. |
| Rufus USB doesn't show up under F12 | Check DD mode and GPT/UEFI. In the BIOS (F1) check that *USB Boot* is enabled. |
| `dnf` says "This system is not registered" | `sudo rhc connect` or `sudo subscription-manager register`, then `sudo dnf clean all`. Needs internet (step 18). |
| `ollama: command not found` after install | Log in again or run `/usr/local/bin/ollama`. Check `systemctl status ollama`. |
| Install script asks for `zstd` | `sudo dnf install zstd`, then rerun the script. |
| Open WebUI Quadlet doesn't start | `journalctl --user -u open-webui`. Check `Image=` for typos (`ghcr.io`, not `ghrc.io`). |
| Open WebUI doesn't see models | `curl http://127.0.0.1:11434/api/tags` must list the models. Check `OLLAMA_BASE_URL` in the Quadlet file and that `Network=host` is set. |
| `systemctl --user` says "Failed to connect to bus" | Log in directly as that user over SSH or the console (not `su -`). Check `loginctl show-user $USER \| grep Linger` → `Linger=yes`. |
| Quadlet service doesn't exist after `daemon-reload` | Check the syntax: `/usr/libexec/podman/quadlet -dryrun -user` (or without `-user` for rootful). |
| Prometheus container exits right away | `podman logs prometheus`. Flags need two dashes (`--config.file`); validate the YAML with `promtool check config`. |
| Prometheus can't bind to 9090 | Cockpit owns 9090 on RHEL. Use 9091 (as in this guide). |
| Page doesn't open from Windows | `sudo firewall-cmd --list-rich-rules` (correct PC IP?), `ss -tlnp \| grep 3000`, and whether the PC's IP has changed. |
| SSH: "Permission denied (publickey)" | `restorecon -Rv ~/.ssh`, permissions `700` on `~/.ssh` and `600` on `authorized_keys`, `sudo journalctl -u sshd -n 50`. |
| Grafana has no data / a target is `down` | `curl -s 127.0.0.1:9091/api/v1/targets`, `systemctl status node-exporter prometheus ollama-exporter`, `journalctl -u ollama-exporter -n 50`. Quadlets are started with `systemctl start`, not `enable`. |
| Server still reaches the internet | `ip route` (is there a `default`?), `nmcli -f ipv4.never-default,ipv4.gateway connection show "$CON"`, check whether another connection (e.g. Wi-Fi while on cable) brings a default route: `nmcli connection show --active`. |
| Model is very slow or crashes | Not enough RAM: `free -h`, `ollama ps`, `journalctl -u ollama -n 100`. Lower the context (`num_ctx`) in Open WebUI's model settings, make sure no other model is loaded and that UMA graphics memory is minimal. Add `/no_think` for faster answers. |
| AVC messages in the log | `sudo ausearch -m avc -ts recent`, `sudo sealert -a /var/log/audit/audit.log`. Don't disable SELinux, fix the context (`restorecon`/`semanage fcontext`). |

---

## 20. References

- Ollama, Linux install and systemd: <https://docs.ollama.com/linux>
- Ollama FAQ (OLLAMA_HOST, environment variables): <https://docs.ollama.com/faq>
- Ollama API (response metrics): <https://docs.ollama.com/api/usage>
- Open WebUI, Podman Quadlets: <https://docs.openwebui.com/getting-started/quick-start/install-methods/podman-quadlets>
- Red Hat Developer Subscription for Individuals (FAQ): <https://developers.redhat.com/articles/no-cost-rhel-faq>
- Rufus: <https://rufus.ie>
- node_exporter (running in a container): <https://github.com/prometheus/node_exporter>
- Grafana provisioning: <https://grafana.com/docs/grafana/latest/administration/provisioning/>
