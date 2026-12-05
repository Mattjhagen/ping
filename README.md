// R510 Server Telemetry and Terminal access //

## App icons

The app includes a matching mint pulse-and-prompt favicon, 192 and 512 pixel install icons, and an Apple touch icon.

## R510 deployment

This repository contains the installable Ping PWA. The R510 serves the app and aggregate host telemetry on loopback port 3044 and a writable ttyd shell on loopback port 7682. The shell connects to the persistent `main` tmux session (shown as `ping`) and supports extra temporary sessions from the session tabs; exiting a temporary tab prompts before terminating that server-side tmux session. The floating terminal key bar provides Ctrl and Command (terminal Meta/Alt) modifiers plus one-tap Ctrl+C, Ctrl+O, Ctrl+X, Escape, and Tab keys for phones.

Publish ping.mattjhagen.xyz only after Cloudflare Access has an allow policy for the owner's email with One-time PIN as a required login method. Route /terminal/ to ttyd and the remaining hostname to the PWA using deploy/cloudflared-ingress.yml. The PWA exposes aggregate CPU, memory, network, disk, uptime, and speedtest data; it does not return process names or command lines.

The service units are in deploy/. The terminal process runs as the regular matt account and binds to loopback only. The service worker caches the app shell but never caches the terminal or telemetry APIs.

## Push alerts

Tap **Enable alerts** in Ping on each device to subscribe to private Web Push notifications. The R510 checks every five minutes and sends one alert after three consecutive failed ping checks, or if no successful speedtest has been recorded for 15 minutes. A fresh ping clears the outage state so a later outage can notify again. Push subscriptions are stored only in `/var/lib/ping-web` with owner-only permissions.

The server uses a private VAPID key stored outside this repository at `/etc/ping-web/vapid_private.pem`; configure `VAPID_PRIVATE_KEY`, `VAPID_PUBLIC_KEY`, and `VAPID_SUBJECT` in `/etc/ping-web.env`. Install `requirements.txt` into `.venv`, install `deploy/ping-alert.service` and `deploy/ping-alert.timer`, then enable the timer. On iPhone or iPad, install Ping on the Home Screen first, then tap **Enable alerts** from the installed app.
