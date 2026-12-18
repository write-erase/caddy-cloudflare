# Security Policy

## Supported versions

Only images for the latest Caddy release are rebuilt: `latest`, `2`, `2.Y` and `2.Y.Z`
for the current version. Tags for older Caddy versions stay published but no longer get
fixes, so upgrade to the latest release to receive them.

## How fixes reach the image

This fork doesn't wait for Caddy to ship fixes. Every build uses the newest stable Go
release and forces the newest release of each security-sensitive Go module listed in
[`security-modules.txt`](security-modules.txt), such as `golang.org/x/net` and
`golang.org/x/crypto`.

The daily [release check](.github/workflows/check-caddy-release.yml) looks for updates to
Go, those modules, the Caddy plugins, Alpine packages and the official `caddy` image, and
scans the published image with Trivy. When it rebuilds depends on what the update fixes:

- **Next day**: an update that fixes a critical, high or not-yet-scored vulnerability in
  the image, as long as the fix can be installed now. New vulnerabilities often have no
  score at first, so those count as urgent.
- **Weekly (Sunday, 06:01 UTC)**: every other update, so people running the image aren't redeploying
  every day.
- **Not until a fix exists**: a vulnerability with no released fix. Rebuilding can't help,
  so the check waits until the fix is published.

Other Go modules inside the binary are updated when Caddy or a plugin updates them. Each
rebuild is listed under **Rebuilds** in that version's
[GitHub Release](https://github.com/write-erase/caddy-cloudflare/releases). Rebuilds
republish the same version tags, so pull again to get the fixes.

## Known vulnerabilities

[Trivy](https://trivy.dev) scans the published image for `linux/amd64` and `linux/arm64`
daily and after every build. Findings that have been reviewed and accepted are listed, with
reasons, in [`.trivyignore`](.trivyignore). A finding clears on the rebuild that picks up
its fix: the next day for critical, high or unscored findings, otherwise on Sunday.
Alpine builds packages for each architecture separately, so a fix can reach the `linux/amd64`
image days before `linux/arm64`. Until Alpine builds it for ARM, that finding stays open for
`linux/arm64` only.

## Reporting a vulnerability

- **In Caddy, a plugin, a Go module or Alpine:** report it to that project, for example
  through [Caddy's security policy](https://github.com/caddyserver/caddy/security/policy).
  Once a fix is released, the image picks it up automatically.
- **In this repository** (the `Dockerfile`, the workflows, or how images are built and
  published): report it privately with **Report a vulnerability** on the
  [Security tab](https://github.com/write-erase/caddy-cloudflare/security). Please don't
  open a public issue.
