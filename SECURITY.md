# Security Policy

## Supported versions

Only images for the latest Caddy release are rebuilt: `latest`, `2`, `2.Y` and `2.Y.Z`
for the current version. Tags for older Caddy versions stay published but no longer get
fixes, so upgrade to the latest release to receive them.

## How fixes reach the image

This fork doesn't wait for Caddy to ship fixes. The daily
[release check](.github/workflows/check-caddy-release.yml) rebuilds the image as soon as a
fix is available from any of these:

- **Go**: every build uses the newest stable Go release, and a new Go release triggers a
  rebuild.
- **Security-sensitive Go modules** listed in [`security-modules.txt`](security-modules.txt),
  such as `golang.org/x/net` and `golang.org/x/crypto`: every build forces each one to its
  newest release, and a new release of any of them triggers a rebuild.
- **Caddy plugins**: a new version of a bundled plugin triggers a rebuild.
- **Alpine packages**: [Base Image Refresh](.github/workflows/base-image-refresh.yml) checks
  the published image daily and rebuilds when packages have updates. A republished official
  `caddy` image also triggers a rebuild.

Other Go modules inside the binary are updated when Caddy or a plugin updates them. Each
rebuild is listed under **Rebuilds** in that version's
[GitHub Release](https://github.com/write-erase/caddy-cloudflare/releases). Rebuilds
republish the same version tags, so pull again to get the fixes.

## Known vulnerabilities

[Trivy](https://trivy.dev) scans the published image for `linux/amd64` and `linux/arm64`
daily and after every build. Findings that have been reviewed and accepted are listed, with
reasons, in [`.trivyignore`](.trivyignore). A finding with a released fix clears on the
rebuild that picks it up, normally within a day.

## Reporting a vulnerability

- **In Caddy, a plugin, a Go module or Alpine:** report it to that project, for example
  through [Caddy's security policy](https://github.com/caddyserver/caddy/security/policy).
  Once a fix is released, the image picks it up automatically.
- **In this repository** (the `Dockerfile`, the workflows, or how images are built and
  published): report it privately with **Report a vulnerability** on the
  [Security tab](https://github.com/write-erase/caddy-cloudflare/security). Please don't
  open a public issue.
