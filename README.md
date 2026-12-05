// R510 Server Telemetry and Terminal access //

## App icons

The app includes a matching mint pulse-and-prompt favicon, 192 and 512 pixel install icons, and an Apple touch icon.

## R510 deployment

This repository contains the installable Ping PWA. The R510 serves the app and aggregate host telemetry on loopback port 3044 and a writable ttyd shell on loopback port 7681. The shell reconnects to a persistent tmux server named pingweb.

Publish ping.mattjhagen.xyz only after Cloudflare Access has an allow policy for the owner's email with One-time PIN as a required login method. Route /terminal/ to ttyd and the remaining hostname to the PWA using deploy/cloudflared-ingress.yml. The PWA exposes aggregate CPU, memory, network, disk, uptime, and speedtest data; it does not return process names or command lines.

The service units are in deploy/. The terminal process runs as the regular matt account and binds to loopback only. The service worker caches the app shell but never caches the terminal or telemetry APIs.
