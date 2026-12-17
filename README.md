# Ai-lab

A self-hosted, offline-first LLM server on an old ThinkPad running RHEL 10. Ollama serves `qwen3:30b-a3b` on CPU only, Open WebUI runs as a rootless Podman Quadlet, and a Prometheus + Grafana stack (with a custom Python exporter) tracks hardware and LLM performance: tokens/s, latency and model load time. Everything is managed by systemd and kept as config files in this repo.

This is the first stage of a growing DevOps / MLOps lab. Next come Ansible, Kubernetes (k3s), CI/CD and model serving. Below is the real state of the server (December 2026), the problems I hit along the way, and the plan.

![Grafana AI server dashboard](docs/img/grafana-ai-server.png)
<!-- TODO: add screenshot to docs/img/ -->

---

## Contents

1. [Hardware and OS](#1-hardware-and-os)
2. [Architecture](#2-architecture)
3. [Components](#3-components)
4. [Measured performance](#4-measured-performance)
5. [Repo layout and where files go on the server](#5-repo-layout-and-where-files-go-on-the-server)
6. [Problems I ran into and how I solved them](#6-problems-i-ran-into-and-how-i-solved-them)
7. [How this maps to MLOps](#7-how-this-maps-to-mlops)
8. [Next steps](#8-next-steps)

---

## 1. Hardware and OS

| | |
|---|---|
| Laptop | Lenovo ThinkPad T14 Gen 2 (AMD) |
| CPU | AMD Ryzen 7 PRO 5850U, 8 cores / 16 threads (integrated GPU is not used for AI) |
| RAM | 32 GB |
| Disk | 512 GB NVMe |
| OS | RHEL 10.3 (Red Hat Developer Subscription), SELinux enforcing |
| Partitioning | Standard partitions; **~200 GB left unallocated** for LVM practice later |
| Install media | USB written with Rufus in **DD mode** (see [problems](#6-problems-i-ran-into-and-how-i-solved-them)) |

The full step-by-step build guide is in [docs/build-guide.md](docs/build-guide.md).

---

## 2. Architecture

```mermaid
flowchart LR
    PC["Windows PC<br/>(same Wi-Fi network)"]

    subgraph T14["ThinkPad T14 · RHEL 10.3"]
        direction LR
        subgraph user["rootless Podman · user marko"]
            OW["Open WebUI<br/>:3000"]
        end
        subgraph sysd["systemd services"]
            OL["Ollama<br/>127.0.0.1:11434<br/>qwen3:30b-a3b<br/>nomic-embed-text"]
            EX["ollama-exporter<br/>127.0.0.1:9877"]
        end
        subgraph root["rootful Podman Quadlets"]
            NE["node-exporter<br/>127.0.0.1:9100"]
            PR["Prometheus<br/>127.0.0.1:9091"]
            GR["Grafana<br/>:3001"]
        end
    end

    PC -- "HTTP :3000" --> OW
    PC -- "HTTP :3001" --> GR
    OW -- "API" --> OL
    EX -- "benchmark /api/generate, /api/ps" --> OL
    PR -- scrape --> NE
    PR -- "scrape 30s" --> EX
    GR -- "PromQL" --> PR
```

The same in ASCII:

```
 Windows PC ──:3000──► Open WebUI (rootless Quadlet) ──► Ollama 127.0.0.1:11434 ◄── ollama-exporter :9877
            └─:3001──► Grafana ──► Prometheus 127.0.0.1:9091 ──scrape──► node-exporter :9100
                                                               └─scrape──► ollama-exporter :9877
```

**Design rule:** only Open WebUI (3000) and Grafana (3001) face the network. The Ollama API, Prometheus and the exporters listen on `127.0.0.1` only, because they have no authentication.

---

## 3. Components

### Ollama (systemd service)

- Installed with the official script (`ollama.service`, `ollama` user). The installer required the **`zstd`** package.
- Configured through [`systemd/ollama.service.d/override.conf`](systemd/ollama.service.d/override.conf):
  - `OLLAMA_HOST=127.0.0.1:11434`: the API is not exposed to the network.
  - `OLLAMA_KEEP_ALIVE=30m`: the model stays in RAM for 30 minutes after the last request.
  - `OLLAMA_MAX_LOADED_MODELS=2`: the chat model and the embedding model can be in RAM at the same time.
- Models: **`qwen3:30b-a3b`** (MoE, 30B parameters, ~3B active per token, ~19 GB) as the only chat model, and **`nomic-embed-text`** for embeddings (local RAG).

### Open WebUI (rootless Podman Quadlet)

- [`quadlets/user/open-webui.container`](quadlets/user/open-webui.container), placed in `~/.config/containers/systemd/` of user `marko`.
- `loginctl enable-linger marko`: user services keep running when nobody is logged in.
- `Network=host`, `PORT=3000`, `OLLAMA_BASE_URL=http://127.0.0.1:11434`, named volume `open-webui`.
- `OFFLINE_MODE=true` and `HF_HUB_OFFLINE=1`: no attempts to download models or check for updates online.

### Monitoring (rootful Podman Quadlets)

Rootful because `node-exporter` needs to see the whole host. The files go to `/etc/containers/systemd/`.

| Service | Address | Files |
|---|---|---|
| node-exporter | `127.0.0.1:9100` | [`quadlets/system/node-exporter.container`](quadlets/system/node-exporter.container) |
| Prometheus | `127.0.0.1:9091`, 30-day retention | [`quadlets/system/prometheus.container`](quadlets/system/prometheus.container), [`prometheus/prometheus.yml`](prometheus/prometheus.yml) |
| Grafana | `:3001` | [`quadlets/system/grafana.container`](quadlets/system/grafana.container), [datasource provisioning](grafana/provisioning/datasources/prometheus.yml) |
| ollama-exporter | `127.0.0.1:9877` | [`exporter/ollama_exporter.py`](exporter/ollama_exporter.py), [`systemd/ollama-exporter.service`](systemd/ollama-exporter.service) |

- Prometheus jobs: `prometheus` (9091), `node` (9100), `ollama` (9877, 30 s scrape interval).
- The Grafana datasource is **provisioned** from a file (`http://127.0.0.1:9091`), not clicked together in the UI.
- Dashboards: "Node Exporter Full" (ID `1860`) and my own **"AI server"** dashboard (tokens/s, latency, model load time, CPU, RAM, temperature). JSON goes in [`grafana/dashboards/`](grafana/dashboards/) (TODO: export).

### Ollama exporter (custom Python code)

A small exporter with no external dependencies (Python standard library only). Every 10 minutes it sends a short prompt to `/api/generate` and computes tokens/s, latency and load time from Ollama's response fields (`eval_count`, `eval_duration`, `load_duration`, ...). It reads `/api/ps` to see which models are loaded in RAM. It runs as a systemd service with `DynamicUser=yes` (a throwaway unprivileged user, no manual account needed).

Metrics: `ollama_up`, `ollama_loaded_models`, `ollama_loaded_model_bytes`, `ollama_bench_tokens_per_second`, `ollama_bench_prompt_tokens_per_second`, `ollama_bench_total_seconds`, `ollama_bench_load_seconds` and more.

---

## 4. Measured performance

Measured by the exporter on this server on 2026-12-17, model `qwen3:30b-a3b`, CPU only:

| Metric | Value |
|---|---|
| Generation speed | **~18 tokens/s** |
| Prompt processing | **~55 tokens/s** |
| Model load (19 GB from NVMe into RAM) | **~13.6 s** |

That is why `OLLAMA_KEEP_ALIVE=30m` is set: without it, almost every question after a pause would wait ~14 s for the model to load (cold start).

![Open WebUI](docs/img/open-webui-chat.png)
<!-- TODO: screenshot -->

---

## 5. Repo layout and where files go on the server

```
ai-lab/
├── README.md
├── docs/
│   ├── build-guide.md                # full step-by-step build guide
│   └── img/                          # screenshots
├── systemd/
│   ├── ollama.service.d/override.conf
│   └── ollama-exporter.service
├── quadlets/
│   ├── user/open-webui.container
│   └── system/{node-exporter,prometheus,grafana}.container
├── prometheus/prometheus.yml
├── grafana/
│   ├── provisioning/datasources/prometheus.yml
│   └── dashboards/                   # exported dashboard JSON
└── exporter/ollama_exporter.py
```

| File in repo | Path on server |
|---|---|
| `systemd/ollama.service.d/override.conf` | `/etc/systemd/system/ollama.service.d/override.conf` |
| `systemd/ollama-exporter.service` | `/etc/systemd/system/ollama-exporter.service` |
| `exporter/ollama_exporter.py` | `/usr/local/bin/ollama_exporter.py` |
| `quadlets/user/open-webui.container` | `~marko/.config/containers/systemd/open-webui.container` |
| `quadlets/system/*.container` | `/etc/containers/systemd/` |
| `prometheus/prometheus.yml` | `/etc/prometheus/prometheus.yml` |
| `grafana/provisioning/...` | `/etc/grafana/provisioning/...` |

After a change: `sudo systemctl daemon-reload` (for the user Quadlet: `systemctl --user daemon-reload`), then restart the service. Quadlet services are not "enabled"; the `[Install]` section is what starts them at boot.

---

## 6. Problems I ran into and how I solved them

| # | Problem | Cause | Fix / what I learned |
|---|---|---|---|
| 1 | RHEL installer: **"invalid device specification"** | Rufus wrote the USB in "ISO image" mode, so the installer could not find its installation source | Rewrote the USB in **DD image** mode (bit-for-bit copy) |
| 2 | Open WebUI Quadlet would not start | Typo in `Image=`: `ghrc.io` instead of `ghcr.io` | Read `journalctl --user -u open-webui`; the pull error points straight at the wrong registry |
| 3 | Prometheus container exited right after start | Flags in `Exec=` written with a single dash | Prometheus needs double dashes: `--config.file=...`. Checked with `podman logs prometheus` |
| 4 | Prometheus could not parse `prometheus.yml` | Wrong YAML indentation | Switched to compact flow style (`{job_name: ..., static_configs: [...]}`), less room for indentation errors; validate with `promtool check config` |
| 5 | Prometheus could not bind to 9090 | On RHEL, port 9090 is taken by **Cockpit** (`cockpit.socket`) | `ss -tlnp` shows who owns the port; moved Prometheus to **9091** and pointed the Grafana datasource there |
| 6 | `systemctl --user` failed (no user bus) after `su - marko` | `su` does not create a real login session (no `XDG_RUNTIME_DIR` / systemd user instance) | Log in directly as `marko` (SSH or console); with `enable-linger` the services run without a login anyway |

---

## 7. How this maps to MLOps

| MLOps / DevOps concept | In this lab | Next level |
|---|---|---|
| **Model serving** | Ollama serves the LLM over an HTTP API, keeps it in RAM (`KEEP_ALIVE`), limits loaded models (`MAX_LOADED_MODELS`) | vLLM / KServe on Kubernetes |
| **Inference metrics / monitoring** | Custom exporter: tokens/s, latency, cold start (model load) in Prometheus and Grafana | Alertmanager rules, latency SLOs |
| **Infrastructure as code** | All config (Quadlets, systemd units, Prometheus, Grafana provisioning) lives as files in Git | Ansible playbook that builds the server from scratch, later Helm/Terraform |
| **Containers and orchestration** | Podman Quadlets: systemd manages containers (restart, ordering, boot) | k3s: Deployment, Service, PVC, ConfigMap |
| **Security** | Rootless container for the app, SELinux enforcing, APIs bound to localhost, `DynamicUser` | firewalld rules, Secrets, NetworkPolicy |
| **RAG / embeddings** | `nomic-embed-text` + Open WebUI Knowledge, fully local | Vector database as a separate service |
| **Capacity / resources** | RAM budget: model ~19 GB + context + services within 32 GB | Resource requests/limits in Kubernetes |

---

## 8. Next steps

**Not done yet:**

- [ ] **firewalld**: remove the default services from the `public` zone, add a rich rule that allows only the Windows PC's IP on ports 3000 and 3001 (and SSH).
- [ ] **DHCP reservations** on the router for the server and the Windows PC (the firewall rule depends on the PC's IP).
- [ ] **Time zone**: `sudo timedatectl set-timezone Europe/Belgrade` (currently set wrong).
- [ ] **Cut internet access**: no default route, no DNS, no IPv6, LAN still works (see [build guide, chapter 14](docs/build-guide.md#14-cutting-internet-access-lan-stays)), with `net-on`/`net-off` scripts for updates.
- [ ] Verify from the Windows PC: 3000 and 3001 reachable, 11434 and 9091 not.
- [ ] Export the "AI server" dashboard to `grafana/dashboards/ai-server.json` and add screenshots to `docs/img/`.

**Further in the lab:**

- [ ] Ansible playbook that reproduces this install (`ansible/`).
- [ ] LVM practice on the ~200 GB left unallocated.
- [ ] Move to k3s (Kubernetes), then CI/CD (GitHub Actions) and model serving.
