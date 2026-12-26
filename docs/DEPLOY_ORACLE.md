# Deploying TenantMind for free on Oracle Cloud

This guide puts the whole of TenantMind (website, API, background worker,
PostgreSQL, Redis and Qdrant) on one free Oracle Cloud server, with HTTPS.
It assumes no prior server experience. Every command is meant to be copied
and pasted.

What you end up with:

- An Oracle Cloud "Always Free" Arm server (Ampere A1, 2 cores, 12 GB memory).
- TenantMind running in Docker, started from `deploy/docker-compose.yml`.
- Caddy in front of it, which gets and renews a free HTTPS certificate.
- A backup script for the database, the vectors and the uploaded files.

The files this guide uses are all in the `deploy/` folder:

| File | What it is |
|------|------------|
| `deploy/docker-compose.yml` | Runs every part of the app |
| `deploy/.env.example` | Settings template; you copy it to `deploy/.env` |
| `deploy/Caddyfile` | Reverse proxy and HTTPS |
| `deploy/backup.sh` | Writes a backup to `deploy/backups/` |
| `deploy/restore.sh` | Puts a backup back |
| `backend/Dockerfile`, `frontend/Dockerfile` | How the app images are built |

---

## Before you start: what "free" means here

- **It costs nothing as long as you stay inside the Always Free limits.**
  For Arm servers that is 2 cores (OCPUs) and 12 GB of memory in total, and
  200 GB of disk in total. This guide uses exactly that. Oracle disabled
  Always Free Arm servers that were larger than this in 2026, so do not pick
  more.
- **Oracle asks for a credit or debit card** when you sign up, to check you are
  a real person. Always Free resources are not charged.
- **Oracle can reclaim idle Always Free servers.** Its rule is: over 7 days,
  CPU use (95th percentile) under 20%, network use under 20%, and (for Arm
  servers) memory use under 20%. A quiet TenantMind uses about 1 GB of its 12 GB,
  so a server nobody uses for a week can match that rule. Oracle's
  [Always Free page](https://docs.oracle.com/en-us/iaas/Content/FreeTier/freetier_topic-Always_Free_Resources.htm)
  has the current wording. Keep backups (step 11) so a reclaimed server is an
  inconvenience, not a loss.
- **Google Gemini** does the embeddings and answers. A free API key from
  Google AI Studio works, with Google's free-tier request limits.
- **Groq** (optional) answers when Gemini is out of quota or down. A free API
  key from <https://console.groq.com> works.

---

## 1. Create an Oracle Cloud account

1. Go to <https://www.oracle.com/cloud/free/> and choose **Start for free**.
2. Fill in the form and verify your email and card.
3. **Pick your home region carefully.** You cannot change it later, and
   Always Free servers can only be created there. Pick one near your users
   (for India: *India West (Mumbai)* or *India South (Hyderabad)*).
4. Wait for the "account is ready" email, then sign in to the Oracle Cloud
   Console.

---

## 2. Create the server

1. In the Console menu (top left), open **Compute → Instances**, then
   **Create instance**.
2. **Name:** `tenantmind`.
3. **Image and shape → Edit:**
   - **Image:** *Change image* → **Canonical Ubuntu** → **24.04** (the
     *aarch64* build is chosen for you once the shape is Ampere).
   - **Shape:** *Change shape* → **Ampere** → **VM.Standard.A1.Flex**.
     Set **2 OCPUs** and **12 GB memory**. The "Always Free-eligible" label
     should show.
4. **Networking:** keep *Create new virtual cloud network* and *Create new
   public subnet*, and make sure **Assign a public IPv4 address** is on.
5. **Add SSH keys:** choose **Generate a key pair for me** and click **Save
   private key**. Keep that file safe; it is the only way into the server.
   (If you already use SSH keys, upload your public key instead.)
6. **Boot volume:** tick *Specify a custom boot volume size* and enter
   **100 GB**. That leaves room for Docker images, uploads and backups, and
   stays inside the 200 GB free total.
7. Click **Create**. After a minute or two the state turns **Running**. Note
   the **Public IP address** on the instance page.

**"Out of capacity for shape VM.Standard.A1.Flex"?** Free Arm servers are
popular. Try a different *Availability domain* in the Placement section, or
try again later in the day.

---

## 3. Open ports 80 and 443

Two firewalls need opening: Oracle's network firewall, and the one inside
Ubuntu.

### 3a. Oracle's network firewall (security list)

1. On the instance page, click the **subnet** link under *Primary VNIC*.
2. Open **Security** (or *Security Lists*) and click the **Default Security
   List**.
3. **Add Ingress Rules**, and add these three rules, each with
   *Source CIDR* `0.0.0.0/0`:

   | IP Protocol | Destination port |
   |-------------|------------------|
   | TCP | 80 |
   | TCP | 443 |
   | UDP | 443 |

   (Port 22 for SSH is already open. UDP 443 lets browsers use HTTP/3; it is
   optional.)

### 3b. Connect to the server

On your own computer, in a terminal (macOS/Linux, or PowerShell on
Windows 10/11), from the folder holding the private key you saved:

```bash
chmod 600 ssh-key-*.key          # macOS/Linux only
ssh -i ssh-key-*.key ubuntu@YOUR_SERVER_IP
```

Type `yes` the first time it asks about the fingerprint. Every remaining
command in this guide runs **on the server**, in this SSH session.

### 3c. The firewall inside Ubuntu

Oracle's Ubuntu images block everything except SSH. Allow web traffic and
save the rules so they survive a reboot:

```bash
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 80 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 443 -j ACCEPT
sudo iptables -I INPUT 6 -m state --state NEW -p udp --dport 443 -j ACCEPT
sudo netfilter-persistent save
```

---

## 4. Install Docker

These are Docker's own installation steps for Ubuntu:

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl git
sudo install -m 0755 -d /etc/apt/keyrings
sudo curl -fsSL https://download.docker.com/linux/ubuntu/gpg -o /etc/apt/keyrings/docker.asc
sudo chmod a+r /etc/apt/keyrings/docker.asc
echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list > /dev/null
sudo apt-get update
sudo apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
sudo usermod -aG docker ubuntu
```

Log out (`exit`) and SSH in again so the last line takes effect, then check:

```bash
docker run --rm hello-world
docker compose version
```

Docker starts by itself after a reboot, and so does TenantMind (its
containers use `restart: unless-stopped`).

---

## 5. Get the code

```bash
cd ~
git clone https://github.com/Nitin-2807/TenantMind.git tenantmind
cd tenantmind/deploy
```

---

## 6. Choose an address (domain or no domain)

**With a domain (recommended).** HTTPS needs a name, not a bare IP address.
If you don't own a domain, a free subdomain works:

1. Go to <https://www.duckdns.org>, sign in, and create a subdomain such as
   `tenantmind-yourname`.
2. Put your server's public IP in the **current ip** box and click
   **update ip**.
3. Your address is now `tenantmind-yourname.duckdns.org`.

If you own a domain, create an **A record** pointing at the server's IP
instead.

Check it points at the server (the output should show your server's IP):

```bash
getent hosts tenantmind-yourname.duckdns.org
```

**Without a domain.** You can run on `http://YOUR_SERVER_IP` with no HTTPS.
Passwords then cross the internet unencrypted, so only do this to try things
out, and switch to a domain before real use.

---

## 7. Fill in the settings

```bash
cp .env.example .env
for name in POSTGRES_PASSWORD REDIS_PASSWORD QDRANT_API_KEY JWT_SECRET_KEY; do
  sed -i "s|^$name=.*|$name=$(openssl rand -hex 32)|" .env
done
nano .env
```

The loop fills the four secrets with random values. In the editor, set:

- `SITE_ADDRESS=` your domain, e.g. `tenantmind-yourname.duckdns.org`
  (or leave `:80` for no domain).
- `GEMINI_API_KEY=` your key from <https://aistudio.google.com/app/apikey>.
- `GROQ_API_KEY=` (optional) your key from <https://console.groq.com>, for the
  backup answer model.

Save with **Ctrl+O**, **Enter**, then exit with **Ctrl+X**.

Every other setting (Gemini model names, upload size, rate limits) keeps the
app's default unless you add it to `deploy/.env`; the end of that file shows
how. After changing `deploy/.env`, run `docker compose up -d` to apply it.

`deploy/.env` holds your secrets. Git ignores it; never commit it or paste
it anywhere. Keep a copy somewhere safe (a password manager is ideal), so a
replacement server can use the same settings.

---

## 8. Start TenantMind

```bash
docker compose up -d --build
```

The first run builds the app images on the server, which can take a while on
2 Arm cores. Later starts are quick. Then check that everything is up:

```bash
docker compose ps
```

You want `running` or `healthy` for `caddy`, `web`, `api`, `worker`,
`reconciler`, `postgres`, `redis` and `qdrant`, and `exited (0)` for
`migrate` (it applies database migrations and stops).

Open `https://YOUR_DOMAIN` (or `http://YOUR_SERVER_IP`) in a browser. The
first visit can take a few seconds while Caddy gets the certificate.

**Create your organization straight away** with *Register*. Registration is
open: anyone who finds the site can create an organization of their own.
Each organization's data stays separate, but keep that in mind before
sharing the address widely.

---

## 9. Everyday commands

Run these from `~/tenantmind/deploy`:

```bash
docker compose ps                       # what is running
docker compose logs -f api worker       # follow the API and worker logs (Ctrl+C to stop)
docker compose logs --tail 100 caddy    # HTTPS / certificate messages
docker compose restart worker           # restart one part
docker compose down                     # stop everything (data is kept)
docker compose up -d                    # start again
docker stats --no-stream                # memory and CPU per part
```

`docker compose down -v` deletes the data volumes, which means **all
documents, users and vectors**. Don't run it unless that is what you want.

---

## 10. Updating to a new version

```bash
cd ~/tenantmind
./deploy/backup.sh          # optional but sensible
git pull
cd deploy
docker compose up -d --build
docker image prune -f       # remove old image layers
```

Database migrations run by themselves before the API starts.

---

## 11. Backups

```bash
~/tenantmind/deploy/backup.sh
```

This writes `deploy/backups/<date-time>/` with three files: `postgres.dump`
(the database), `qdrant.snapshot` (all vectors) and `storage.tar.gz` (the
uploaded files). It keeps the newest 7 backups.

**Daily automatic backup.** Run `crontab -e`, pick `nano`, and add this line
(3:30 every night, server time):

```
30 3 * * * /home/ubuntu/tenantmind/deploy/backup.sh >> /home/ubuntu/backup.log 2>&1
```

**Copy backups off the server.** A backup on the same disk doesn't help if
the server is lost or reclaimed. From your own computer:

```bash
scp -i ssh-key-*.key -r ubuntu@YOUR_SERVER_IP:tenantmind/deploy/backups ./tenantmind-backups
```

**Restoring** replaces everything currently in the app with the backup:

```bash
cd ~/tenantmind/deploy
./restore.sh backups/20261225-033000      # use a real folder name
```

It asks you to type `restore` first. To restore onto a brand-new server, do
steps 2 to 8 first (ideally with your saved `deploy/.env`), copy the backup
folder into `deploy/backups/`, then run `restore.sh`.

---

## 12. Optional: reranking

Reranking (a second, local model that re-orders search results) is off by
default because it adds about 1 GB of PyTorch to the backend image. To turn
it on, set `INSTALL_RERANK=true` in `deploy/.env` and run
`docker compose up -d --build`. The model is downloaded from Hugging Face the
first time it is used.

---

## Troubleshooting

**The site doesn't load at all.** Check the ports: the three security list
rules (step 3a) and the Ubuntu rules (step 3c). `docker compose ps` should
show `caddy` running with `0.0.0.0:80->80/tcp` and `0.0.0.0:443->443/tcp`.

**Certificate errors, or Caddy logs mention "challenge failed".** Let's
Encrypt must reach your server on port 80 by its name. Check that the domain
points at the server's current IP (`getent hosts YOUR_DOMAIN`), that port 80
is open, and that `SITE_ADDRESS` in `deploy/.env` is exactly the domain, with
no `https://`. After fixing it: `docker compose up -d caddy`.

**Documents stay "processing" or end as "failed".** Look at
`docker compose logs --tail 200 worker`. The usual cause is a missing or
wrong `GEMINI_API_KEY`, or Gemini's free-tier limit. After changing `.env`,
run `docker compose up -d`. An upload left unfinished by a worker that
crashed or restarted is queued again automatically after 15 minutes.

**Questions return an error.** `docker compose logs --tail 200 api`. Again,
usually the Gemini key or its limits. With `GROQ_API_KEY` set, Groq answers
when Gemini cannot; `query answered by openai/gpt-oss-120b` in the log shows it
did.

**Answers say "keyword search only".** The embedding service did not respond
(usually the Gemini key or its limits), so the answer was found by keyword
search alone. It goes back to normal by itself once Gemini answers again.

**"Too many sign-in attempts".** Five wrong passwords for one account, or 30
from one address, in 15 minutes lock sign-in for the rest of that 15 minutes.

**The server's IP changed.** Update it at DuckDNS (or your DNS A record).

---

## How the pieces fit (for the curious)

```
browser ──HTTPS──> caddy ──> web (Next.js) ──/api/v1──> api (FastAPI) ──> postgres
                                                          │                qdrant
                                                          └─ queue ─> redis ─> worker
```

- Only Caddy is reachable from the internet. PostgreSQL, Redis and Qdrant
  have no published ports and each needs its password or API key.
- The web container has the fixed address `172.30.0.10` on the private
  network. The API believes the visitor address in `X-Forwarded-For` only
  when the request comes from that address, so the per-address sign-in limit
  counts real visitors and can't be fooled by a forged header.
- The API saves uploads into the `storage` volume and the worker reads them
  from the same volume.
- `reconciler` checks every 10 minutes for uploads stuck in "processing" for
  longer than `INGESTION_STALE_THRESHOLD_SECONDS` (15 minutes by default) and
  queues them again.
