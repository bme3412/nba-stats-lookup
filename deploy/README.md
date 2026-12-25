# Deploying Beyond the Boxscore (Hetzner, one server)

One small server runs three containers: **Caddy** (HTTPS, routing), **web** (Next.js) and
**api** (FastAPI + the Claude agent). The warehouse is built on your Mac and uploaded; the
server never calls stats.nba.com.

```
browser ──HTTPS──> caddy ──/api/*──> api (reads data/warehouse.duckdb, calls Claude)
                         └─ else ──> web
```

Access is by personal code (`ACCESS_CODES`), with 30 questions per code per day and 100 per day
overall (`DAILY_LIMIT_*`). Every question is logged to `state/usage.jsonl` (an `ask` line), and so is its outcome (an `answer` line: answer text, final SQL, status, seconds, token usage).

## 1. Create the server (Hetzner Cloud console)

- **Type:** a shared-vCPU server with **8 GB RAM** (DuckDB over 7.3M possessions); 4 GB works for
  light use. Location: whichever is closest to you.
- **Image:** Ubuntu 24.04. **SSH key:** add yours (no password login).
- **Firewall:** allow inbound TCP 22, 80, 443 only.
- Note the server's **IPv4 address**, e.g. `203.0.113.5`.

## 2. Install Docker and get the code (on the server)

```bash
ssh root@203.0.113.5
curl -fsSL https://get.docker.com | sh
git clone https://github.com/bme3412/nba-stats-lookup.git /opt/nba-stats
cd /opt/nba-stats/deploy
cp .env.example .env && nano .env
mkdir -p data state && chown 1000:1000 state   # the API runs as uid 1000 and writes the usage log here
```

On a server with 2 GB RAM, add swap before building (the Next.js build needs it):
`fallocate -l 4G /swapfile && chmod 600 /swapfile && mkswap /swapfile && swapon /swapfile && echo '/swapfile none swap sw 0 0' >> /etc/fstab`

In `.env`:

- `SITE_ADDRESS`: no domain yet, so use the IP with dashes plus `.sslip.io`
  (`203-0-113-5.sslip.io`). It resolves to the server, and Caddy gets a real HTTPS certificate
  for it. With a domain later, point it at the IP and put the domain here.
- `ANTHROPIC_API_KEY`: a **separate key** for this app. In the Anthropic Console, give it a
  monthly spend limit as a backstop to the daily caps.
- `ACCESS_CODES`: `name:code` pairs. Make codes with `openssl rand -hex 12`. One per person, so
  you can see usage and revoke a code by deleting it.
- `CF_BEACON_TOKEN` (optional): Cloudflare Web Analytics, cookieless page views. In the
  Cloudflare dashboard, Web Analytics > Add a site > enter the hostname, copy the token from the
  snippet. It is baked in at build time: `docker compose up -d --build web` after changing it.
- `POSTHOG_KEY` (optional): PostHog visitors, page views, referrers and question events (list in
  `web/src/app/analytics.ts`; question text is never sent). Turn on cookieless mode in the PostHog
  project's settings first, or it discards every event. Baked in at build time like the token
  above. EU projects also need `POSTHOG_HOST=https://eu.i.posthog.com`.

## 3. Upload the warehouse (on your Mac)

```bash
make deploy-data HOST=root@203.0.113.5
```

This copies `data/warehouse.duckdb` (about 725 MB, compressed in transit) and restarts the API.

## 4. Start it (on the server)

```bash
cd /opt/nba-stats/deploy
docker compose up -d --build
docker compose ps            # api should become "healthy"
```

Open `https://203-0-113-5.sslip.io`, enter your code, ask a question.

## Updating

- **Data** (nightly or whenever): on your Mac, `make publish HOST=root@203.0.113.5` runs the
  nightly update, rebuilds the question pages (`/q/...`, `make pages`) and uploads both.
  The site picks up new pages within about 15 minutes.
- **Code:** on the server, `cd /opt/nba-stats && git pull && cd deploy && docker compose up -d --build`.
- **Codes or caps:** edit `deploy/.env`, then `docker compose up -d api`.

## Search engines

- Google: add the domain in Search Console (DNS TXT record), then submit
  `https://<site>/sitemap.xml`.
- Bing: add the site in Bing Webmaster Tools (it can import from Search Console). ChatGPT's
  search draws on Bing's index. IndexNow pings need no setup beyond the key file in
  `web/public/`.
- Check a page the way a crawler sees it: `curl -s https://<site>/q/best-net-rating | less`
  (the answer sentence and the table are in the HTML).

## Checking on it

- Questions asked (from the Mac): `make questions HOST=root@203.0.113.5`; `ANSWERS=1` adds the
  answers, `N=200` shows more than the last 50.
- Usage today: `tail -n 50 /opt/nba-stats/deploy/state/usage.jsonl`
- Logs: `docker compose logs --tail 100 api`
- Health: `curl https://203-0-113-5.sslip.io/api/health`

## Daily update (launchd on the Mac)

`deploy/nightly_publish.sh <host>` runs `make publish` (new games, rebuild, question pages,
upload), then `deploy/indexnow.sh` (tells Bing's IndexNow which URLs changed). A launchd
agent runs it at 08:00 every day (if the Mac is asleep then, when it wakes):
`~/Library/LaunchAgents/com.beyond-the-boxscore.nightly.plist`, log in
`~/Library/Logs/nba-stats-nightly.log`.

- Run now: `launchctl kickstart gui/$(id -u)/com.beyond-the-boxscore.nightly`
- Status: `launchctl print gui/$(id -u)/com.beyond-the-boxscore.nightly | grep "last exit"`
- Stop: `launchctl bootout gui/$(id -u)/com.beyond-the-boxscore.nightly`
