<h1 align="center">Caddy Cloudflare</h1>

<p align="center">
  <a href="https://github.com/write-erase/caddy-cloudflare/actions/workflows/build-docker-image-standard.yml"><img src="https://github.com/write-erase/caddy-cloudflare/actions/workflows/build-docker-image-standard.yml/badge.svg" alt="Build"></a>
  <a href="https://github.com/write-erase/caddy-cloudflare/actions/workflows/scan-image.yml"><img src="https://github.com/write-erase/caddy-cloudflare/actions/workflows/scan-image.yml/badge.svg" alt="Scan"></a>
  <a href="https://github.com/write-erase/caddy-cloudflare/releases"><img src="https://img.shields.io/github/v/release/write-erase/caddy-cloudflare" alt="Release"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/write-erase/caddy-cloudflare" alt="License: MIT"></a>
</p>

A Caddy Docker image with the Cloudflare DNS module built in, so Caddy can get and renew certificates through Cloudflare DNS-01 challenges, including for servers that aren't reachable from the internet.

This is a fork of [CaddyBuilds/caddy-cloudflare](https://github.com/CaddyBuilds/caddy-cloudflare) that picks up security fixes sooner: it builds with the newest Go toolchain and the latest releases of security-sensitive Go modules, and rebuilds the next day for serious security fixes, and once a week for routine updates. It builds for `linux/amd64` and `linux/arm64`, with no slim variant.

## Table of Contents

- [Quick Start](#quick-start)
- [Features](#features)
- [Usage](#usage)
  - [Using the Pre-built Docker Image](#using-the-pre-built-docker-image)
  - [Hardened Docker Compose Example](#hardened-docker-compose-example)
- [Sample Caddyfiles](#sample-caddyfiles)
  - [Global Configuration](#global-configuration-use-dns-challenge-for-all-sites)
  - [Per-site Configuration](#per-site-configuration)
  - [Cloudflare IP Trust](#sample-caddyfile-with-cloudflare-ip-trust)
  - [Cloudflare-Only Access](#sample-caddyfile-for-cloudflare-only-access)
  - [Rate Limiting](#sample-caddyfile-with-rate-limiting)
- [Configuration](#configuration)
  - [Creating a Cloudflare API Token](#creating-a-cloudflare-api-token)
  - [ACME DNS Challenge Configuration](#acme-dns-challenge-configuration)
  - [Troubleshooting](#troubleshooting)
  - [Verifying Modules](#verifying-modules)
- [Tags](#tags)
  - [Why Did a Digest Change?](#why-did-a-digest-change)
- [Platform Support](#platform-support)
- [Automation and Security](#automation-and-security)
- [Building Your Own Docker Image](#building-your-own-docker-image)
- [Contributing](#contributing)
- [License](#license)

## Quick Start

1. [Create a Cloudflare API token](#creating-a-cloudflare-api-token) with **Zone - Zone - Read** and **Zone - DNS - Edit** permissions.
2. Write a `Caddyfile`, starting from one of the [sample Caddyfiles](#sample-caddyfiles).
3. Save the [Docker Compose example](#using-the-pre-built-docker-image) as `docker-compose.yml` next to it, with your token in `CLOUDFLARE_API_TOKEN`.
4. Start it:
   ```sh
   docker volume create caddy_data
   docker compose up -d
   ```

## Features

- **Cloudflare DNS-01 Certificates**: Caddy gets and renews TLS certificates through Cloudflare DNS instead of inbound HTTP, so it works for wildcard certificates (`*.example.com`) and for servers with no open port 80 or 443, such as behind NAT or on a private network.
- **Cloudflare Proxy IP Trust**: Includes the [caddy-cloudflare-ip](https://github.com/WeidiDeng/caddy-cloudflare-ip) module to automatically trust Cloudflare’s proxy IP ranges, ensuring correct client IP addresses are passed through and logged.
- **Combined Trusted Proxy Ranges**: Includes the [caddy-combine-ip-ranges](https://github.com/fvbommel/caddy-combine-ip-ranges) module, so you can trust Cloudflare's ranges together with your own (for example a local load balancer or private network).
- **Cloudflare-Only Access**: Refuse requests that bypass Cloudflare and hit your server directly, with no IP list to maintain. See the [sample](#sample-caddyfile-for-cloudflare-only-access).
- **Rate Limiting**: Includes the [caddy-ratelimit](https://github.com/mholt/caddy-ratelimit) module. It does nothing until you add a `rate_limit` block to your Caddyfile. Key it on `{client_ip}` with `trusted_proxies cloudflare` set so limits apply per real visitor, not per Cloudflare IP. See the [sample](#sample-caddyfile-with-rate-limiting).
- **Security Patching**: Builds with the newest stable Go toolchain and forces the latest releases of security-sensitive Go modules (OpenTelemetry, go-jose, `golang.org/x/net`, `golang.org/x/crypto`, chi, klauspost/compress), so fixes land without waiting for Caddy to bump them. The module list is in [`security-modules.txt`](security-modules.txt).
- **Fewer, Smarter Rebuilds**: Checks daily for new Caddy releases and for updates to the plugins, Go, the security-sensitive Go modules, Alpine packages and the official Caddy image. A new Caddy release, or an update that fixes a critical, high or not-yet-scored vulnerability in the image, is built the next day. Everything else waits for one weekly rebuild on Sunday at 06:01 UTC, so you aren't redeploying every day.
- **Image Scanning**: The published image is scanned with [Trivy](https://trivy.dev) for both platforms daily and after every build, with results in the repository's Security tab. See [Automation and Security](#automation-and-security).
- **Multi-Platform**: Builds `linux/amd64` (x86_64) and `linux/arm64` (ARM 64-bit) images. Caddy is cross-compiled natively for both, which keeps builds fast.

## Usage

### Using the Pre-built Docker Image

To use the pre-built Docker image, pull it from the GitHub Container Registry:

```sh
docker pull ghcr.io/write-erase/caddy-cloudflare:latest
```
You can use the image in your Docker setup. Here is an example `docker-compose.yml` file:
```yaml
services:
  caddy:
    image: ghcr.io/write-erase/caddy-cloudflare:latest
    restart: unless-stopped
    cap_add:
      - NET_ADMIN # Lets Caddy raise UDP buffer sizes for HTTP/3.
    ports:
      - "80:80"
      - "443:443"
      - "443:443/udp"
    volumes:
      - $PWD/Caddyfile:/etc/caddy/Caddyfile
      - $PWD/site:/srv
      - caddy_data:/data
      - caddy_config:/config
    environment:
      - CLOUDFLARE_API_TOKEN=your_cloudflare_api_token

volumes:
  caddy_data:
    external: true
  caddy_config:
```
Defining the data volume as [external](https://docs.docker.com/reference/compose-file/volumes/#external) makes sure `docker compose down -v` does not delete it, so your certificates survive. Compose won't create an external volume, so create it once with `docker volume create caddy_data` before the first `docker compose up`.

Replace `your_cloudflare_api_token` with your actual Cloudflare API token (see [Creating a Cloudflare API Token](#creating-a-cloudflare-api-token)).

### Hardened Docker Compose Example

A locked-down setup using bind mounts, a read-only root filesystem, a non-root user and all capabilities dropped except `NET_BIND_SERVICE`:

```yaml
services:
  caddy:
    image: ghcr.io/write-erase/caddy-cloudflare:latest
    container_name: caddy
    ports:
      - "80:80" # Optional, only needed if you want to use HTTP on port 80.
      - "443:443"
      - "443:443/udp" # HTTP/3
    volumes:
      - /home/docker/caddy/Caddyfile:/etc/caddy/Caddyfile:ro
      - /home/docker/caddy/site:/srv # Optional, only needed if hosting a static website with Caddy.
      - /home/docker/caddy/data:/data
      - /home/docker/caddy/config:/config
      - /home/docker/caddy/logs:/var/log/caddy # Optional, only needed if your Caddyfile writes logs to files.
    environment:
      - CLOUDFLARE_API_TOKEN=your_cloudflare_api_token
      - TZ=UTC
    read_only: true
    tmpfs:
      - /tmp
      - /run
    security_opt:
      - no-new-privileges:true
    cap_drop:
      - ALL
    cap_add:
      - NET_BIND_SERVICE
    user: "1000:1000" # Optional: specify the host user's UID:GID
    restart: unless-stopped
```
The host directories must be writable by the UID:GID you set in `user`. Replace `your_cloudflare_api_token` with your actual Cloudflare API token.

## Sample Caddyfiles
Here are sample Caddyfile configurations to get you started. They set up the ACME DNS challenge provider to use Cloudflare and serve a simple static site from `/srv`. The first two are also in this repository as [`Caddyfile_global`](Caddyfile_global) and [`Caddyfile_per_site`](Caddyfile_per_site).

### Global Configuration (Use DNS Challenge for All Sites)
In this configuration, the ACME DNS challenge provider is set globally, so it applies to all sites served by Caddy.

```
# To use your own domain name (with automatic HTTPS), first make
# sure your domain's A/AAAA DNS records are properly pointed to
# this machine's public IP, then replace "example.com" below with your
# domain name.

{
  # Set the ACME DNS challenge provider to use Cloudflare for all sites
  acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}
}

example.com {

    # Set this path to your site's directory.
    root * /srv

    # Enable the static file server.
    file_server

    # Another common task is to set up a reverse proxy:
    # reverse_proxy localhost:8080

    # Or serve a PHP site through php-fpm:
    # php_fastcgi localhost:9000

    encode gzip

    tls {
        # No need to specify dns here, it's already set globally
    }
}

another-example.com {
    root * /srv
    file_server
    encode gzip

    tls {
        # No need to specify dns here, it's already set globally
    }
}
```

### Per-site Configuration
In this configuration, the DNS challenge provider is set in each site's `tls` block, so you can use it only for the sites that need it.

```
# To use your own domain name (with automatic HTTPS), first make
# sure your domain's A/AAAA DNS records are properly pointed to
# this machine's public IP, then replace "example.com" below with your
# domain name.

example.com {

    # Set this path to your site's directory.
    root * /srv

    # Enable the static file server.
    file_server

    # Another common task is to set up a reverse proxy:
    # reverse_proxy localhost:8080

    # Or serve a PHP site through php-fpm:
    # php_fastcgi localhost:9000

    encode gzip

    tls {
        dns cloudflare {env.CLOUDFLARE_API_TOKEN}
    }
}

another-example.com {
    root * /srv
    file_server
    encode gzip

    tls {
        dns cloudflare {env.CLOUDFLARE_API_TOKEN}
    }
}
```

### Sample Caddyfile with Cloudflare IP Trust

```
{
    acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}

    servers {
        trusted_proxies cloudflare
        client_ip_headers Cf-Connecting-Ip
    }
}

example.com {
    root * /srv
    file_server
    encode gzip
}
```

With this setup:
- Caddy only trusts client IP headers on requests that come from Cloudflare's published IP ranges.
- The real visitor IP is read from Cloudflare's `Cf-Connecting-Ip` header, so `{client_ip}`, access logs and matchers like `client_ip` see the **real client IP** instead of Cloudflare’s edge server IPs.

To trust Cloudflare *and* your own proxies (for example a load balancer on a private network), combine the ranges:

```
{
    servers {
        trusted_proxies combine {
            cloudflare
            static private_ranges
        }
        client_ip_headers Cf-Connecting-Ip X-Forwarded-For
    }
}
```

### Sample Caddyfile for Cloudflare-Only Access

To refuse requests that reach your server directly instead of through Cloudflare's proxy:

```
{
    acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}

    servers {
        trusted_proxies cloudflare
        client_ip_headers Cf-Connecting-Ip
    }
}

example.com {
    @direct vars {vars.client_ip} {remote_host}
    abort @direct

    reverse_proxy localhost:8080
}
```

How it works:
- With `trusted_proxies cloudflare`, Caddy only takes the visitor's IP from `Cf-Connecting-Ip` when the connection comes from one of Cloudflare's IP ranges, which the bundled `caddy-cloudflare-ip` module keeps up to date. For any other connection, the client IP stays the same as the connecting IP, and the `@direct` matcher catches exactly that.
- `abort` closes the connection without a response. Use `respond @direct 403` instead if you'd rather return an error.
- Certificates keep renewing, because the DNS challenge doesn't need inbound traffic.
- Add the matcher to every site block you want to protect.

Before you use it:
- **Not for Cloudflare Tunnel.** Tunneled traffic arrives from your local `cloudflared`, not from Cloudflare's IPs, so every request would be refused.
- **Local traffic is refused too**, for example health checks or other containers calling Caddy directly. To allow private network addresses, add a condition to the matcher (conditions in one matcher must all be true):
  ```
  @direct {
      vars {vars.client_ip} {remote_host}
      not remote_ip private_ranges
  }
  ```
- **This checks the source IP only.** For stronger protection, also allow ports 80 and 443 only from Cloudflare in your firewall, or use Cloudflare's [Authenticated Origin Pulls](https://developers.cloudflare.com/ssl/origin-configuration/authenticated-origin-pull/).

### Sample Caddyfile with Rate Limiting

Rate limiting is off until you configure it. This example allows each real visitor 100 requests per minute:

```
{
    acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}

    servers {
        trusted_proxies cloudflare
        client_ip_headers Cf-Connecting-Ip
    }
}

example.com {
    rate_limit {
        zone per_visitor {
            key    {client_ip}
            events 100
            window 1m
        }
    }

    reverse_proxy localhost:8080
}
```

Without `trusted_proxies cloudflare`, `{client_ip}` would be a Cloudflare edge IP, and many visitors would share one limit. `rate_limit` runs before `basic_auth` by default; use the global `order` option only if you need a different order. See the [caddy-ratelimit docs](https://github.com/mholt/caddy-ratelimit) for more options.

## Configuration
### Creating a Cloudflare API Token

To use the Cloudflare DNS challenge provider, you'll need to create an API token in your Cloudflare account. Follow these steps to create a token with the necessary permissions:

1. **Log in to Cloudflare**:
   - Go to the Cloudflare dashboard at [dash.cloudflare.com](https://dash.cloudflare.com) and log in with your account credentials.

2. **Navigate to API Tokens**:
   - Go to **My Profile** > **API Tokens**.

3. **Create a Token**:
   - Select **Create Token**.
   - Use the **Edit zone DNS** template, or start from scratch.

4. **Configure Token Permissions**:
   - Give your token a name, such as "Caddy DNS-01 Challenge".
   - Make sure it has both of these permissions:
     - **Zone - Zone - Read**: Allows the token to read your DNS zones.
     - **Zone - DNS - Edit**: Allows the token to edit DNS records, which is required for the DNS-01 challenge.

5. **Specify Zone Resources**:
   - Under **Zone Resources**, choose either:
     - **Include - All zones**: If you want the token to work with all your zones.
     - **Include - Specific zone**: Select the specific zone(s) you want the token to have access to.

6. **Create and Store the Token**:
   - Select **Continue to summary**, review the token, then select **Create Token**.
   - Copy the token and store it somewhere secure. Cloudflare only shows it once.

7. **Set the Environment Variable**:
   - In your deployment environment, set the environment variable `CLOUDFLARE_API_TOKEN` to the value of the token you just created, as shown in the [Docker Compose example](#using-the-pre-built-docker-image).

By following these steps, you'll have a Cloudflare API token configured with the necessary permissions to allow Caddy to manage DNS records for the DNS-01 ACME challenge.

### ACME DNS Challenge Configuration
To configure the [ACME DNS challenge](https://caddyserver.com/docs/automatic-https#dns-challenge) provider for all ACME transactions, add the following to your Caddyfile:
```
{
  acme_dns cloudflare {env.CLOUDFLARE_API_TOKEN}
}
```
This configuration sets up the provider to use the Cloudflare DNS module with the API token provided as an environment variable. It ensures that your Caddy server can automatically issue and renew TLS certificates using DNS-01 challenges via Cloudflare.

This setup is the same as specifying the provider in the [tls directive's ACME issuer](https://caddyserver.com/docs/caddyfile/directives/tls#acme) configuration.

See the [sample Caddyfiles](#sample-caddyfiles) for complete examples.

### Troubleshooting

- **`got error status: HTTP 403`** when adding the temporary record: the token can't edit DNS for that zone. Check that it has **Zone - Zone - Read** and **Zone - DNS - Edit** permissions and that the zone is included in its Zone Resources.
- **`Invalid request headers`**: Caddy isn't getting the token. Check that `CLOUDFLARE_API_TOKEN` is set in the container's environment.
- **`timed out waiting for record to fully propagate`** or **`expected 1 zone, got 0`**: Caddy can't see the record or zone through your local DNS (for example because of `/etc/hosts` entries or a local DNS server). Point the DNS challenge at a public resolver:
```
tls {
  dns cloudflare {env.CLOUDFLARE_API_TOKEN}
  resolvers 1.1.1.1
}
```

[Official troubleshooting guide](https://github.com/caddy-dns/cloudflare?tab=readme-ov-file#troubleshooting)

### Verifying Modules

To check that your image includes all the bundled modules:

```sh
docker run --rm ghcr.io/write-erase/caddy-cloudflare:latest caddy list-modules | grep -E "cloudflare|combine|rate_limit"
```

The output should include `dns.providers.cloudflare`, `http.ip_sources.cloudflare`, `http.ip_sources.combine` and `http.handlers.rate_limit`. If a Caddyfile fails with an error like `rate_limit is not a registered directive`, your image is older than the module; pull the current tag.

## Tags

The [caddy-cloudflare](https://github.com/write-erase/caddy-cloudflare/pkgs/container/caddy-cloudflare) image on GitHub Container Registry provides the following tags:

- **`latest`**:
  - Always points to the most recent stable release of Caddy with all bundled modules.
  - Automatically updated to ensure you have the latest features and improvements.

- **`<version>`**:
  - Specific version tags for precise version control and consistency in deployments.
  - Examples include:
    - **`2.11.9`**: Full version tag for Caddy version 2.11.9, ensuring you are using this exact release (e.g. `docker pull ghcr.io/write-erase/caddy-cloudflare:2.11.9`).
    - **`2.11`**: Minor version tag for the latest patch release within the 2.11 series, allowing for minor updates without breaking changes.
    - **`2`**: Major version tag for the latest release within the 2.x series, providing updates within the major version while maintaining compatibility.

  > **Note:** Starting from version `v2.11.0`, the image also includes the `caddy-cloudflare-ip` module by default.
  >
  > **Note:** Images built from November 2026 onward also include the `caddy-ratelimit` module.
  >
  > **Note:** `linux/arm64` images are available starting with `2.11.9`. Older version tags are `linux/amd64` only.

  > **Note:** Version tags are rebuilt in place, so pull again to get fixes. See [Why Did a Digest Change?](#why-did-a-digest-change)

### Why Did a Digest Change?

A version tag such as `2.11.9` is republished with a new image digest whenever the image is rebuilt without a new Caddy release: the next day for an update that fixes a critical, high or unscored vulnerability, and on Sunday at 06:01 UTC for other updates to the plugins, Go, the security modules, Alpine packages or the official Caddy image. Each rebuild adds a dated line under **Rebuilds** in that version's [GitHub Release](https://github.com/write-erase/caddy-cloudflare/releases), and the image records why it was built:

```sh
docker inspect --format '{{ index .Config.Labels "caddy-build.reason" }}: {{ index .Config.Labels "caddy-build.details" }}' ghcr.io/write-erase/caddy-cloudflare:latest
```

Images built before December 13, 2026 don't have these labels, so the command prints only `: ` for them.

To pin an exact build, use its digest (`image: ghcr.io/write-erase/caddy-cloudflare@sha256:...`).

## Platform Support

This fork builds for two platforms:

- **linux/amd64**: Standard x86_64 architecture, commonly used in desktop and server environments.
- **linux/arm64**: ARM 64-bit, for Raspberry Pi 3 and later running a 64-bit OS, ARM cloud servers such as AWS Graviton, and Docker on Apple Silicon Macs.

Docker pulls the right one automatically. For other platforms (such as `linux/arm/v7`), use the upstream [CaddyBuilds/caddy-cloudflare](https://github.com/CaddyBuilds/caddy-cloudflare) image.

## Automation and Security

These GitHub Actions workflows keep the image current:

| Workflow | Schedule | What it does |
| --- | --- | --- |
| Check Caddy Releases and Trigger Build | Daily, 06:01 UTC | Looks for pending updates: a new Caddy release (once the official `caddy` image for it is published), a new version of a bundled plugin module (its latest release, or latest commit if it has no releases), a new Go release, a new release of a module in [`security-modules.txt`](security-modules.txt), Alpine package updates, or a republished official `caddy` image. It also scans the published image with Trivy. It builds the next day for a new Caddy release, or for an update that fixes a critical, high or unscored finding and can be installed now. Other updates wait for the weekly rebuild in Sunday's run. Run it manually and tick **rebuild pending** to build any pending updates right away. |
| Build and Push Standard Docker Image | When triggered by the workflows above, or manually | Builds with the latest Go toolchain and security-sensitive Go modules, pushes to GHCR (and Docker Hub if configured), then pulls the image for each platform and checks its architecture and that the Cloudflare and rate-limit modules are loaded. It creates the version's GitHub Release, or adds a dated line under **Rebuilds** for a rebuild, labels the image with why it was built, and records the versions it used in `module-versions.json`. A failed build opens an issue labeled `build-failure`. You can add a note when running it manually. |
| Scan Image | Daily and after each build | Scans `latest` for each platform with Trivy and uploads results to **Security > Code scanning**. |

Findings that have been reviewed and accepted are listed, with reasons, in [`.trivyignore`](.trivyignore). See [`SECURITY.md`](SECURITY.md) for how fixes reach the image and how to report a vulnerability.

[Dependabot](.github/dependabot.yml) opens a weekly pull request to update the GitHub Actions these workflows use.

> **Note:** GitHub turns off scheduled workflows in a public repository after 60 days with no repository activity. If that happens, re-enable them from the `Actions` tab.

## Building Your Own Docker Image
If you prefer to build your own Docker image, follow these steps.

### Prerequisites

- A GitHub account. No secrets are required: workflows use the `GITHUB_TOKEN` that GitHub Actions provides automatically, and images are pushed to the GitHub Container Registry.
- Optional, to also push to Docker Hub, add these under `Settings` > `Secrets and variables` > `Actions`:
  - `DOCKERHUB_USERNAME`
  - `DOCKERHUB_TOKEN` (a Docker Hub access token)
  - `DOCKERHUB_REPOSITORY_NAME` (optional; defaults to `DOCKERHUB_USERNAME/<repo name>`)

### Setup Instructions

1. **[Fork this repository](https://github.com/write-erase/caddy-cloudflare/fork)** to your GitHub account.

2. **Enable GitHub Actions**:
   - Go to the `Actions` tab and, if prompted, click "I understand my workflows, go ahead and enable them".
   - Scheduled workflows are disabled in new forks. Open each scheduled workflow (Check Caddy Releases and Trigger Build, Scan Image) and enable it if GitHub shows it as disabled.
   - Dependabot version updates are also off in forks. To get the weekly Actions updates, turn them on under `Settings` > `Advanced Security` > **Dependabot version updates**.

3. **Run the first build**:
   - In the `Actions` tab, select the `Build and Push Standard Docker Image` workflow.
   - Click `Run workflow`. Leave the version empty to build the latest Caddy release, or enter one (e.g. `2.11.9`).

4. **Monitor the workflow**:
   - You can monitor the progress and logs of the workflow in the `Actions` tab of your GitHub repository.

5. **Make the image public** (optional):
   - New GHCR packages are private. To pull without logging in, open the package from your profile's `Packages` tab, go to `Package settings` and change its visibility to public.

6. **Pull the image**:
   ```sh
   docker pull ghcr.io/YOUR_GITHUB_USERNAME/YOUR_GITHUB_REPOSITORY_NAME:latest
   ```
   Use this image name in place of `ghcr.io/write-erase/caddy-cloudflare` in the [Docker Compose examples](#usage).

## Contributing

Feel free to open issues or submit pull requests if you have any improvements or bug fixes.

## License

This project is licensed under the MIT License. See the [LICENSE](LICENSE) file for details.
