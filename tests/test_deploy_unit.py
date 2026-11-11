"""The deployment files are the only description of production; pin them.

Nginx proxies /api/ to 127.0.0.1:8091, so the unit, the gunicorn config, the
switch script and the installer have to agree on that port, on the venv, and
on which unit owns the socket.  These are static assertions on purpose: they
run in the job that has no systemd and no Nginx.
"""
import os
import pathlib
import shutil
import subprocess
import sys
import tempfile
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[1]
DEPLOY = ROOT / "deploy"
UNIT = DEPLOY / "starfield-django.service"
SWITCH = DEPLOY / "switch_to_django.sh"
INSTALL_LEGACY = DEPLOY / "install.sh"
INSTALL = DEPLOY / "install_django.sh"
BACKUP_SERVICE = DEPLOY / "starfield-backup.service"
BACKUP_TIMER = DEPLOY / "starfield-backup.timer"
MAINTAIN_SERVICE = DEPLOY / "starfield-maintain.service"
MAINTAIN_TIMER = DEPLOY / "starfield-maintain.timer"
REDIS_UNIT = DEPLOY / "redis-starfield.service"
UPTIME_SERVICE = DEPLOY / "starfield-uptime.service"
UPTIME_TIMER = DEPLOY / "starfield-uptime.timer"
UPTIME_SCRIPT = DEPLOY / "uptime_check.sh"
BACKUP_SCRIPT = DEPLOY / "backup.sh"
ROLLBACK = DEPLOY / "rollback_to_legacy.sh"
RUNBOOK = DEPLOY / "RUNBOOK.md"
REDIS_CONF = DEPLOY / "redis-starfield.conf"
NGINX_HTTP = DEPLOY / "nginx-http.conf"
NGINX_API = DEPLOY / "nginx-api.conf"
NGINX_PROXY = DEPLOY / "nginx-proxy.conf"
NGINX_UPSTREAM = DEPLOY / "nginx-api-upstream.conf"
NGINX_STATIC = DEPLOY / "nginx-static.conf"
NGINX_TLS = DEPLOY / "nginx-tls.conf"
NGINX_DOCTOR = DEPLOY / "nginx-doctor.sh"
RUNTIME_DOCTOR = DEPLOY / "runtime-doctor.py"
RUNTIME_BASELINES = DEPLOY / "runtime-baselines.tsv"
JOURNALD = DEPLOY / "journald-starfield.conf"
FAIL2BAN = DEPLOY / "fail2ban"
FAIL2BAN_RATELIMIT = FAIL2BAN / "filter.d" / "starfield-ratelimit.conf"
FAIL2BAN_AUTH = FAIL2BAN / "filter.d" / "starfield-auth.conf"
FAIL2BAN_JAIL = FAIL2BAN / "jail.d" / "starfield.conf"
REALIP = DEPLOY / "nginx-realip.conf"
GUNICORN = ROOT / "starfield" / "gunicorn_conf.py"

def text(path):
    return path.read_text(encoding="utf-8")


class DeployUnitTests(unittest.TestCase):
    """The unit is the only description of how production starts the API."""

    def test_unit_starts_gunicorn_on_the_nginx_port(self):
        body = text(UNIT)
        start = [line for line in body.splitlines() if line.startswith("ExecStart=")]
        self.assertEqual(len(start), 1)
        self.assertIn("gunicorn starfield.wsgi:application", start[0])
        self.assertIn("--config /opt/starfield/current/starfield/gunicorn_conf.py", start[0])
        # The unit runs the WSGI app now; serve.py remains only for local use.
        self.assertNotIn("serve.py", start[0])
        # --dev would drop Secure cookies and the HTTPS origin requirement.
        self.assertNotIn("--dev", start[0])

    def test_gunicorn_config_matches_the_proxy_and_scales_with_the_box(self):
        import importlib

        from starfield import gunicorn_conf

        def load(**env):
            keys = ("STARFIELD_BIND", "STARFIELD_PORT", "STARFIELD_WORKERS",
                    "STARFIELD_THREADS")
            saved = {key: os.environ.get(key) for key in keys}
            for key in keys:
                os.environ.pop(key, None)
            os.environ.update(env)
            try:
                return importlib.reload(gunicorn_conf)
            finally:
                for key, value in saved.items():
                    if value is None:
                        os.environ.pop(key, None)
                    else:
                        os.environ[key] = value

        try:
            conf = load()
            self.assertEqual(conf.bind, "127.0.0.1:8091")
            self.assertEqual(conf.worker_class, "gthread")
            self.assertTrue(2 <= conf.workers <= 4, conf.workers)
            self.assertEqual(conf.threads, 4)
            # A forked SQLite connection is a file handle shared with the master.
            self.assertFalse(conf.preload_app)
            self.assertEqual(conf.forwarded_allow_ips, "127.0.0.1")
            # Every knob is pinnable from the environment file.
            pinned = load(STARFIELD_WORKERS="7", STARFIELD_THREADS="2",
                          STARFIELD_PORT="9000")
            self.assertEqual(pinned.bind, "127.0.0.1:9000")
            self.assertEqual(pinned.workers, 7)
            self.assertEqual(pinned.threads, 2)
        finally:
            load()

    def test_unit_adopts_the_legacy_database_before_starting(self):
        body = text(UNIT)
        pre = [line for line in body.splitlines() if line.startswith("ExecStartPre=")]
        self.assertTrue(any("test -x /opt/starfield/venv/bin/gunicorn" in line for line in pre), pre)
        self.assertTrue(any("--fake-initial" in line for line in pre), pre)
        self.assertTrue(any("verify_legacy_schema" in line for line in pre), pre)
        # verify_legacy_schema needs the nine tables, so the fake adopt runs first.
        self.assertLess(body.index("--fake-initial"), body.index("verify_legacy_schema"))

    def test_unit_keeps_the_hardening_settings(self):
        body = text(UNIT)
        for setting in ["NoNewPrivileges=true", "ProtectSystem=strict",
                        "ProtectHome=true", "PrivateTmp=true",
                        "ReadWritePaths=/var/lib/starfield", "UMask=0077",
                        "Restart=on-failure", "StartLimitBurst=3",
                        "EnvironmentFile=-/etc/starfield/starfield.env",
                        # The host size is not fixed yet.
                        "MemoryMax=50%",
                        # Soft ceiling first: reclaim instead of the OOM killer
                        # picking the master that owns the listening socket.
                        "MemoryHigh=40%"]:
            self.assertIn(setting, body, setting)

    def test_unit_starts_after_its_redis_instance(self):
        body = text(UNIT)
        self.assertIn("redis-starfield.service", body)
        # The private instance, never the distribution-wide one.
        self.assertNotIn("Wants=redis-server.service", body)

    def test_switch_script_moves_the_same_port_between_the_two_units(self):
        body = text(SWITCH)
        self.assertIn("systemctl disable starfield-api", body)
        self.assertIn("systemctl enable starfield-django", body)
        self.assertIn("http://127.0.0.1:8091/api/health", body)
        # The migration steps are the ones the unit also runs, in the same order.
        self.assertIn("verify_legacy_schema", body)
        self.assertIn("migrate --fake-initial", body)
        self.assertLess(body.index("verify_legacy_schema"),
                        body.index("systemctl enable starfield-django"))
        # A failed switch must put the legacy service back on the port.
        self.assertIn("rollback()", body)
        self.assertIn("systemctl enable --now starfield-api", body)

    def test_switch_script_refuses_a_venv_without_gunicorn(self):
        body = text(SWITCH)
        self.assertIn("$venv/bin/gunicorn", body)
        self.assertIn("deploy/install_django.sh", body)
        # The timers execute scripts from the release directory.
        self.assertIn("release_dir/deploy", body)

    def test_switch_script_and_unit_agree_on_the_default_venv(self):
        self.assertIn("/opt/starfield/venv/bin/python", text(UNIT))
        body = text(SWITCH)
        self.assertIn("STARFIELD_VENV:-/opt/starfield/venv", body)
        # The unit hard-codes the venv, so the switch has to rewrite it.
        self.assertIn("sed", body)
        self.assertIn("/opt/starfield/venv", body)

    def test_legacy_install_script_refuses_to_fight_over_the_port(self):
        body = text(INSTALL_LEGACY)
        self.assertIn("starfield-django", body)
        self.assertIn("正在占用 8091", body)
        # Backing up the other unit keeps a rollback honest.
        self.assertIn("backup_dir/starfield-django.service", body)

    def test_installer_wires_up_every_unit_and_timer(self):
        body = text(INSTALL)
        for unit in ["starfield-django.service", "starfield-backup.service",
                     "starfield-backup.timer", "starfield-maintain.service",
                     "starfield-maintain.timer"]:
            self.assertIn(unit, body, unit)
        self.assertIn("redis-starfield.service", body)
        # The env file holds the Redis password: root only.
        self.assertIn("chmod 0600 \"$ENV_FILE\"", body)
        self.assertIn("--with-redis", body)
        # Nginx is copied, never edited in place.
        self.assertIn("/etc/nginx/snippets", body)
        self.assertIn("nginx -t", body)

    def test_backup_timer_runs_the_release_backup_script(self):
        service = text(BACKUP_SERVICE)
        self.assertIn("ExecStart=/opt/starfield/current/deploy/backup.sh", service)
        self.assertIn("User=starfield", service)
        self.assertIn("ReadWritePaths=/var/backups/starfield /var/lib/starfield", service)
        self.assertIn("ProtectSystem=strict", service)
        timer = text(BACKUP_TIMER)
        self.assertIn("OnCalendar=daily", timer)
        # Missed runs catch up after downtime.
        self.assertIn("Persistent=true", timer)

    def test_maintenance_timer_runs_the_optimize_command(self):
        service = text(MAINTAIN_SERVICE)
        self.assertIn("manage.py optimize_database", service)
        self.assertIn("User=starfield", service)
        timer = text(MAINTAIN_TIMER)
        self.assertIn("OnCalendar=weekly", timer)
        self.assertIn("Persistent=true", timer)

    def test_the_health_probe_runs_every_minute_against_the_api(self):
        service = text(UPTIME_SERVICE)
        self.assertIn("ExecStart=/opt/starfield/current/deploy/uptime_check.sh", service)
        # Readiness, not liveness: a process that answers but cannot take the
        # write lock or is out of disk is still an outage for a reader.
        self.assertIn("Environment=STARFIELD_HEALTH_URL=http://127.0.0.1:8091/api/readyz",
                      service)
        self.assertIn("User=starfield", service)
        # The probe only needs loopback; nothing else may be reachable.
        self.assertIn("RestrictAddressFamilies=AF_UNIX AF_INET AF_INET6", service)
        self.assertIn("ProtectSystem=strict", service)
        timer = text(UPTIME_TIMER)
        self.assertIn("OnCalendar=*-*-* *:*:00", timer)
        self.assertIn("Unit=starfield-uptime.service", timer)
        self.assertIn("WantedBy=timers.target", timer)
        # The failure hook is optional and documented, not hard-coded.
        self.assertIn("STARFIELD_UPTIME_HOOK", text(UPTIME_SCRIPT))
        self.assertIn("/api/readyz", text(UPTIME_SCRIPT))
        # A degraded answer is reported but is not an outage.
        self.assertIn("degraded", text(UPTIME_SCRIPT))

    def test_the_backup_script_can_verify_and_copy_off_host(self):
        body = text(BACKUP_SCRIPT)
        self.assertIn("--verify", body)
        self.assertIn("STARFIELD_BACKUP_REMOTE", body)
        # Space and size guard rails, not only the retention count.
        self.assertIn("STARFIELD_BACKUP_MIN_FREE_MB", body)
        self.assertIn("STARFIELD_BACKUP_MAX_MB", body)
        self.assertIn("rclone copy", body)
        self.assertIn("rsync -a", body)
        self.assertIn("database_sha256", body)
        # A manifest older than the copy it describes must not be trusted.
        self.assertIn("integrity_check", body)
        # Arithmetic must not nest command substitution: bash builds that keep
        # the literal text (Git Bash on Windows does) would assign "$(( ... ))"
        # to DB_KB and abort the space check before a single byte is copied.
        self.assertNotRegex(body, r"\$\(\(\s*\$\(")
        self.assertNotIn("ls -1t", body)
        self.assertIn("sorted_names", body)

    def test_installer_installs_and_starts_the_health_probe(self):
        body = text(INSTALL)
        self.assertIn("starfield-uptime.service", body)
        self.assertIn("starfield-uptime.timer", body)
        self.assertIn("systemctl enable --now", body)
        enabled = [line for line in body.splitlines()
                   if "systemctl enable --now" in line]
        self.assertTrue(any("starfield-uptime.timer" in line for line in enabled),
                        enabled)

    def test_nginx_limits_requests_before_django_sees_them(self):
        http = text(NGINX_HTTP)
        # Four separate buckets: a login flood must not starve plain reads,
        # and a search flood must not starve either.
        for zone, rate in (("starfield_api", "30r/s"), ("starfield_auth", "3r/s"),
                           ("starfield_expensive", "5r/s"),
                           ("starfield_static", "100r/s")):
            with self.subTest(zone=zone):
                self.assertIn("zone=%s:10m rate=%s" % (zone, rate), http)
        self.assertIn("limit_conn_zone $binary_remote_addr zone=starfield_conn", http)
        self.assertIn("server_tokens off", http)
        # Slow-client timeouts: the stock 60s/75s values are enough to squat on
        # the worker pool.
        for directive in ("client_header_timeout 10s", "client_body_timeout 15s",
                          "send_timeout 15s", "keepalive_timeout 20s",
                          "reset_timedout_connection on",
                          "large_client_header_buffers 4 8k"):
            with self.subTest(directive=directive):
                self.assertIn(directive, http)
        # Known crawlers get one bucket at 1r/s, keyed so that ordinary
        # browsers produce an empty key (nginx does not account empty keys).
        self.assertIn("map $http_user_agent $starfield_crawler", http)
        self.assertIn("map $starfield_crawler $starfield_crawler_key", http)

        api = text(NGINX_API)
        self.assertIn("limit_req zone=starfield_api burst=120 nodelay", api)
        self.assertIn("limit_conn starfield_conn 20", api)
        self.assertIn("client_body_timeout 15s", api)
        # /api/search and /api/gallery do the most work per request; they get
        # their own bucket instead of the shared 30r/s.
        self.assertIn("location ^~ /api/search {", api)
        self.assertIn("location ^~ /api/gallery {", api)
        self.assertIn("limit_req zone=starfield_expensive burst=10 nodelay", api)
        self.assertIn("location ^~ /api/auth/ {", api)
        self.assertIn("limit_req zone=starfield_auth burst=10 nodelay", api)
        # A single client must not eat the whole uplink: 8m times the general
        # 20 connections was ~160MB/s from one address.
        self.assertIn("location ^~ /api/files/ {", api)
        self.assertIn("limit_rate 2m", api)
        self.assertIn("limit_conn starfield_conn 4", api)
        self.assertIn('add_header Referrer-Policy "no-referrer" always', api)
        self.assertIn('add_header X-Frame-Options "DENY" always', api)

        # The proxy target lives in one included fragment, so five locations
        # cannot drift apart.
        upstream = text(NGINX_UPSTREAM)
        self.assertIn("proxy_pass http://127.0.0.1:8091", upstream)
        self.assertIn("proxy_set_header X-Real-IP $remote_addr", upstream)
        self.assertEqual(api.count("include /etc/nginx/snippets/starfield-api-upstream.conf;"), 5)

        proxy = text(NGINX_PROXY)
        # 429 says "too fast"; 503 would be read as "the backend is overloaded".
        self.assertIn("limit_req_status 429", proxy)
        self.assertIn("client_max_body_size 12m", proxy)
        self.assertIn("proxy_max_temp_file_size 0", proxy)

    def test_nginx_rejects_scanners_but_never_shadows_vendor(self):
        body = text(NGINX_STATIC)
        self.assertIn("if ($request_method !~ ^(GET|HEAD|POST|PUT|DELETE|OPTIONS)$)", body)
        self.assertIn("return 405;", body)
        # Dotfiles, script extensions and the usual PHP panels answer 404
        # before any request reaches Django.
        self.assertIn("php[0-9]*", body)
        self.assertIn("wp-admin", body)
        self.assertIn("location ~* (?:^|/)\\.(?!well-known/)[^/]+$ { return 404; }", body)
        # importmap + pdf.js really live under /vendor/, so a scanner rule that
        # swallowed it would break the reader.
        for line in body.splitlines():
            if "return 404;" in line and "location" in line:
                self.assertNotIn("/vendor", line)
        self.assertIn("root /var/www/starfield;", body)

    def test_nginx_serves_a_robots_policy(self):
        body = text(NGINX_STATIC)
        self.assertIn("location = /robots.txt {", body)
        self.assertIn("default_type text/plain;", body)
        self.assertIn("User-agent: *", body)
        self.assertIn("Allow: /", body)
        for path in ("/api/auth/", "/api/spaces/", "/api/files/", "/tools"):
            with self.subTest(path=path):
                self.assertIn("Disallow: " + path, body)

    def test_nginx_denies_the_operator_panel(self):
        api = text(NGINX_API)
        self.assertIn("location ^~ /tools/ {", api)
        self.assertIn("location = /tools {", api)
        # Both locations must answer 404, not proxy and not authenticate.
        blocks = api.split("location ")[1:]
        tools = [block for block in blocks if "/tools" in block.split("{")[0]]
        self.assertEqual(len(tools), 2, tools)
        for block in tools:
            self.assertIn("return 404;", block)
            self.assertNotIn("proxy_pass", block)

    def test_redis_instance_is_private_and_never_evicts_leases(self):
        conf = text(REDIS_CONF)
        self.assertIn("bind 127.0.0.1", conf)
        self.assertIn("port 6380", conf)
        self.assertIn("requirepass __STARFIELD_REDIS_PASSWORD__", conf)
        # noeviction: a year of uptime must not silently free a live lease.
        self.assertIn("maxmemory-policy noeviction", conf)
        self.assertIn('save ""', conf)
        unit = text(REDIS_UNIT)
        self.assertIn("User=redis", unit)
        self.assertIn("/etc/redis/starfield.conf", unit)
        self.assertIn("ReadWritePaths=/var/lib/redis/starfield", unit)

    def test_rollback_script_returns_the_port_to_the_old_unit(self):
        body = text(ROLLBACK)
        # Both units bind 8091, so the old one may only start after the new
        # one has stopped.
        self.assertIn("systemctl disable --now starfield-django", body)
        self.assertIn("systemctl enable --now starfield-api", body)
        self.assertIn("starfield-api.service", body)
        self.assertIn("--dry-run", body)
        # It must refuse to "roll back" to a unit that was never installed.
        self.assertIn("没有可回退的目标", body)
        self.assertIn("/api/health", body)
        self.assertIn("django_migrations", body)

    def test_the_runbook_covers_every_incident_we_can_hand_over(self):
        body = text(RUNBOOK)
        for needle in ("/api/readyz", "rollback_to_legacy.sh", "backup.sh --verify",
                       "journalctl -u starfield-django", "X-Request-Id",
                       "starfield:gate:", "503 code=busy", "503 code=storage",
                       "systemctl list-timers", "starfield-nginx-doctor",
                       "1.30.6", "CVE-2026-97629",
                       "fail2ban-client", " 429 ", "/api/auth/login"):
            with self.subTest(needle=needle):
                self.assertIn(needle, body)

    def test_fail2ban_bans_floods_and_password_guessing(self):
        # The edge answers 429 long before Django sees the request, so the ban
        # has to read the nginx access log; the app login answers 401.
        flooding = text(FAIL2BAN_RATELIMIT)
        self.assertIn("failregex", flooding)
        self.assertIn("429", flooding)
        self.assertIn("<HOST>", flooding)
        guessing = text(FAIL2BAN_AUTH)
        self.assertIn("401", guessing)
        self.assertIn("/api/auth/", guessing)
        # 403 (stale CSRF / origin) must not ban: that would be self-inflicted.
        rules = [line for line in guessing.splitlines()
                 if line.startswith("failregex") or line.startswith("ignoreregex")]
        self.assertTrue(rules)
        self.assertNotIn("403", "\n".join(rules))
        jail = text(FAIL2BAN_JAIL)
        for needle in ("[starfield-ratelimit]", "[starfield-auth]",
                       "maxretry = 20", "maxretry = 5", "bantime = 30m",
                       "bantime = 4h", "iptables-multiport", "ignoreip",
                       "logpath = /var/log/nginx/access.log"):
            with self.subTest(needle=needle):
                self.assertIn(needle, jail)
        # A ban must never touch SSH: the action is limited to http/https.
        self.assertIn('port="http,https"', jail)
        self.assertNotIn("ssh", jail)

    def test_installer_can_install_fail2ban(self):
        body = text(INSTALL)
        self.assertIn("--with-fail2ban", body)
        self.assertIn("/etc/fail2ban/filter.d/starfield-ratelimit.conf", body)
        self.assertIn("/etc/fail2ban/filter.d/starfield-auth.conf", body)
        self.assertIn("/etc/fail2ban/jail.d/starfield.conf", body)
        self.assertIn("fail2ban-client status starfield-ratelimit", body)
        # Optional: a box without fail2ban must still install.
        self.assertIn("WITH_FAIL2BAN=0", body)
        self.assertIn("command -v fail2ban-client", body)

    def test_the_realip_fragment_stays_documentation_until_cloudflare(self):
        body = text(REALIP)
        self.assertIn("set_real_ip_from", body)
        self.assertIn("real_ip_header CF-Connecting-IP", body)
        # It rewrites the address the zones key on; it must never proxy.
        self.assertNotIn("proxy_pass", body)
        self.assertIn("OPTIONAL", body)
        # Nothing may include it automatically.
        for path in (INSTALL, NGINX_HTTP, NGINX_API, NGINX_STATIC):
            with self.subTest(path=path.name):
                self.assertNotIn("nginx-realip.conf", text(path))
    def test_the_static_site_carries_its_own_security_headers(self):
        body = text(NGINX_STATIC)
        self.assertIn("location /", body)
        self.assertIn("root /var/www/starfield", body)
        # The SPA routes with location.hash, so an unknown path is a real 404 --
        # the same answer the development preview gives.
        self.assertIn("try_files $uri $uri/ =404", body)
        self.assertIn("Strict-Transport-Security", body)
        self.assertIn("frame-ancestors 'none'", body)
        self.assertIn("script-src 'self'", body)
        self.assertIn("object-src 'none'", body)
        # The static fragment must never proxy: /api/ has its own location.
        self.assertNotIn("proxy_pass", body)
        # Static assets carry no content hash, so revalidation is the caching story.
        self.assertIn("open_file_cache max=1000 inactive=60s", body)
        self.assertIn("sendfile on;", body)
        self.assertIn("limit_req zone=starfield_static burst=300 nodelay", body)

    def test_the_journal_is_bounded_and_keeps_incident_lines(self):
        body = text(JOURNALD)
        self.assertIn("SystemMaxUse=", body)
        self.assertIn("SystemKeepFree=", body)
        self.assertIn("MaxRetentionSec=", body)
        # The access log is one line per request; the stock burst limit would
        # drop exactly the lines that explain an incident.
        self.assertIn("RateLimitBurst=", body)
        installer = text(INSTALL)
        self.assertIn("journald-starfield.conf", installer)
        self.assertIn("/etc/systemd/journald.conf.d", installer)

    def test_installer_installs_the_static_snippet(self):
        body = text(INSTALL)
        self.assertIn("nginx-static.conf", body)
        self.assertIn("/etc/nginx/snippets/starfield-static.conf", body)
        self.assertIn("rollback_to_legacy.sh", body)
        # The site needs three snippets from us: limits (http), proxy + api.
        self.assertIn("/etc/nginx/snippets/starfield-proxy.conf", body)
        self.assertIn("/etc/nginx/snippets/starfield-api-upstream.conf", body)
        tail = body.split("cat <<'DONE'")[-1]
        self.assertIn("starfield-proxy.conf", tail)

    def test_the_tls_snippet_turns_session_tickets_off(self):
        body = text(NGINX_TLS)
        # CVE-2026-97629: the third rotating ticket key is never written into
        # the worker, so a default build signs tickets an attacker can forge.
        self.assertIn("ssl_session_tickets off;", body)
        self.assertIn("ssl_protocols TLSv1.2 TLSv1.3;", body)
        self.assertIn("ssl_session_cache shared:", body)
        # The snippet is shared by every site: it must not pick a certificate.
        self.assertNotIn("ssl_certificate", body)
        self.assertNotIn("server_name", body)

    def test_installer_installs_the_tls_snippet_and_the_doctor(self):
        body = text(INSTALL)
        self.assertIn("nginx-tls.conf", body)
        self.assertIn("/etc/nginx/snippets/starfield-tls.conf", body)
        # The binary comes from the distribution, so the doctor has to live on
        # the box and be rerunnable after every upgrade.
        self.assertIn("nginx-doctor.sh", body)
        self.assertIn("/usr/local/sbin/starfield-nginx-doctor", body)
        self.assertIn("starfield-nginx-doctor", body.split("cat <<'DONE'")[-1])

    def test_the_doctor_knows_the_upstream_baselines(self):
        body = text(NGINX_DOCTOR)
        self.assertIn("BASELINE_STABLE=1.30.6", body)
        self.assertIn("BASELINE_MAINLINE=1.31.7", body)
        # Both lines matter: 1.31.0-1.31.6 are newer than 1.30.6 yet unpatched.
        self.assertIn("1.31.0", body)
        for cve in ("CVE-2026-15176", "CVE-2026-93479", "CVE-2026-95101",
                    "CVE-2026-97205", "CVE-2026-97629"):
            with self.subTest(cve=cve):
                self.assertIn(cve, body)
        self.assertIn("nginx -T", body)
        self.assertIn("--patched", body)
        self.assertIn("--strict", body)
        self.assertIn("exit 2", body)
        self.assertIn("exit 1", body)

    @staticmethod
    def _fake_nginx(root, version, config):
        binary = root / "bin" / "nginx"
        binary.parent.mkdir(parents=True, exist_ok=True)
        body = [
            "#!/usr/bin/env bash",
            'if [ "$1" = "-v" ]; then echo "nginx version: nginx/%s" >&2; exit 0; fi' % version,
            'if [ "$1" = "-T" ]; then cat <<\'EOF\'',
            config,
            "EOF",
            "exit 0; fi",
            "exit 0",
            "",
        ]
        binary.write_text("\n".join(body), encoding="utf-8")
        binary.chmod(0o755)
        return binary

    def _run_doctor(self, version, config, *flags, with_nginx=True):
        if shutil.which("bash") is None:
            self.skipTest("no bash to run the doctor")
        with tempfile.TemporaryDirectory() as tmp:
            root = pathlib.Path(tmp)
            if with_nginx:
                self._fake_nginx(root, version, config)
            env = dict(os.environ, PATH=str(root / "bin") + os.pathsep + "/usr/bin:/bin")
            env.pop("STARFIELD_DATABASE", None)
            try:
                with tempfile.TemporaryFile() as sink:
                    result = subprocess.run(["bash", str(NGINX_DOCTOR)] + list(flags),
                                            cwd=str(ROOT), env=env, stdout=sink,
                                            stderr=sink, timeout=120)
                    sink.seek(0)
                    output = sink.read().decode("utf-8", "replace")
            except (PermissionError, OSError) as error:
                self.skipTest("cannot spawn bash here: %s" % (error,))
        return result.returncode, output

    def test_the_doctor_asks_for_a_patch_and_warns_about_session_tickets(self):
        code, output = self._run_doctor(
            "1.26.3",
            "ssl_session_cache shared:SSL:10m;\nserver_tokens off;\n"
            "location ^~ /tools/ { return 404; }")
        self.assertEqual(code, 1, output)
        self.assertIn("低于上游修复线", output)
        self.assertIn("CVE-2026-97629", output)
        self.assertIn("--patched", output)

    def test_the_doctor_is_happy_on_a_patched_box(self):
        code, output = self._run_doctor(
            "1.31.7",
            "ssl_session_cache shared:SSL:10m;\nssl_session_tickets off;\n"
            "server_tokens off;\nssl_protocols TLSv1.2 TLSv1.3;\n"
            "client_header_timeout 10s;\nlimit_req_status 429;\n"
            "limit_req_zone $binary_remote_addr zone=starfield_auth:10m rate=3r/s;\n"
            "limit_req_zone $binary_remote_addr zone=starfield_expensive:10m rate=5r/s;\n"
            "location ~* ^/(?:wp-admin|wp-login) { return 404; }\n"
            "location = /robots.txt { return 200; }\n"
            "location ^~ /tools/ { return 404; }")
        self.assertEqual(code, 0, output)
        self.assertIn("PASS", output)

    def test_the_doctor_fails_a_strict_run_on_an_old_nginx(self):
        code, output = self._run_doctor("1.26.3", "server_tokens off;", "--strict")
        self.assertEqual(code, 2, output)
        self.assertIn("FAIL", output)

    def test_the_doctor_notices_a_site_without_the_abuse_snippets(self):
        code, output = self._run_doctor(
            "1.31.7",
            "ssl_session_cache shared:SSL:10m;\nssl_session_tickets off;\n"
            "server_tokens off;\nlocation ^~ /tools/ { return 404; }")
        self.assertEqual(code, 1, output)
        # The doctor warns about each missing piece; the wording of a WARN differs
        # from the PASS line, so assert on the identifiers it names, not the verdict.
        self.assertIn("robots.txt", output)
        for needle in ("starfield_auth", "starfield_expensive", "limit_req_status", "client_header_timeout"):
            with self.subTest(needle=needle):
                self.assertIn(needle, output)

    def test_the_doctor_treats_mtls_with_default_tickets_as_a_breach(self):
        code, output = self._run_doctor(
            "1.26.3",
            "ssl_session_cache shared:SSL:10m;\nssl_verify_client on;\n"
            "server_tokens off;",
            "--patched")
        self.assertEqual(code, 2, output)
        self.assertIn("客户端证书绕过", output)

    def test_the_doctor_skips_when_nginx_is_not_installed(self):
        code, output = self._run_doctor("", "", with_nginx=False)
        self.assertEqual(code, 0, output)
        self.assertIn("SKIP", output)
        self.assertIn("未安装 nginx", output)

    def test_the_runtime_doctor_covers_every_runtime_we_ship(self):
        source = text(RUNTIME_DOCTOR)
        for product in (
            "python",
            "django",
            "pip",
            "node",
            "php",
            "tomcat",
            "java",
            "go",
            "rustup",
            "cargo",
            "dotnet",
            "litellm",
            "nginx",
        ):
            self.assertIn('"%s"' % product, source)
        self.assertIn("runtime-baselines.tsv", source)
        self.assertIn("--json", source)
        # 版本低只提醒；只有配置/必需项才失败
        self.assertIn("--strict", source)
        # 角色列：本项目不用的运行时不能变成项目告警
        for token in ('ROLES = ("used", "dev", "unused")', "本项目未使用", "不参与退出码"):
            self.assertIn(token, source, token)
        runbook = text(RUNBOOK)
        self.assertIn("本项目使用", runbook)
        self.assertIn("不参与退出码", runbook)
        readme = text(ROOT / "README-Django迁移.md")
        self.assertIn("| 产品 | 分支 | 最低版本 | 用途 | 备注 |", readme)
        self.assertIn("本项目不用", readme)
        self.assertIn("--patched", source)

    def test_the_baseline_table_names_a_patch_level_per_branch(self):
        rows = [
            line.split("\t")
            for line in text(RUNTIME_BASELINES).splitlines()
            if line.strip() and not line.startswith("#")
        ]
        self.assertGreaterEqual(len(rows), 25)
        for row in rows:
            self.assertEqual(len(row), 6, row)
            self.assertRegex(row[2], r"^(\d+\.\d+(\.\d+)*|manual)$", row)
            self.assertIn(row[5], ("used", "dev", "unused"), row)
        # 该列的用途：哪些运行时是本项目真的在跑的，哪些只是机器上装着。
        roles = {row[0]: row[5] for row in rows}
        self.assertEqual(roles["python"], "used")
        self.assertEqual(roles["django"], "used")
        self.assertEqual(roles["nginx"], "used")
        self.assertEqual(roles["node"], "dev")
        self.assertEqual(roles["pip"], "dev")
        for product in ("php", "tomcat", "java", "go", "rustup", "cargo",
                        "dotnet", "litellm"):
            self.assertEqual(roles[product], "unused", product)
        table = {(row[0], row[1]): row[2] for row in rows}
        for branch in ("3.10", "3.11", "3.12", "3.13", "3.14", "3.15"):
            self.assertIn(("python", branch), table)
        self.assertEqual(table[("django", "5.2")], "5.2.18")
        self.assertEqual(table[("nginx", "1.31")], "1.31.7")
        self.assertEqual(table[("tomcat", "11.0")], "11.0.27")
        self.assertEqual(table[("go", "1.27")], "1.27.2")
        self.assertEqual(table[("php", "8.4")], "8.4.27")
        # 没有单一补丁号的运行时必须是 manual，不能编一个版本号
        for product in ("java", "dotnet", "cargo"):
            self.assertEqual(table[(product, "any")], "manual")

    def test_installer_installs_the_runtime_doctor_and_baselines(self):
        installer = text(INSTALL)
        self.assertIn("runtime-baselines.tsv", installer)
        self.assertIn("/usr/local/share/starfield/runtime-baselines.tsv", installer)
        self.assertIn("/usr/local/sbin/starfield-runtime-doctor", installer)
        self.assertIn("install -m 0755", installer)
        # 装机时跑一次，但结果不阻断安装
        # 以 if ! 调用，体检不通过也不阻断安装
        self.assertIn("if ! /usr/local/sbin/starfield-runtime-doctor", installer)
        self.assertIn("starfield-runtime-doctor", text(RUNBOOK))

    def test_shell_scripts_parse(self):
        if shutil.which("bash") is None:
            self.skipTest("no bash to syntax-check the scripts")
        # The sandbox can block spawning the shell itself; that is an
        # environment limit, not a broken script (CI runs this for real).
        try:
            probe = subprocess.run(["bash", "-n", str(BACKUP_SCRIPT)],
                                   stdout=subprocess.DEVNULL,
                                   stderr=subprocess.DEVNULL, timeout=60)
        except (PermissionError, OSError) as error:
            self.skipTest("cannot spawn bash here: %s" % (error,))
        if probe.returncode not in (0, 2):
            self.skipTest("bash is not usable here")
        for script in (INSTALL, INSTALL_LEGACY, SWITCH, BACKUP_SCRIPT, UPTIME_SCRIPT,
                       ROLLBACK, NGINX_DOCTOR):
            with self.subTest(script=script.name):
                # A pipe is blocked in this sandbox, so collect the message in
                # a temporary file instead of stderr=PIPE.
                with tempfile.TemporaryFile() as errors:
                    try:
                        result = subprocess.run(["bash", "-n", str(script)],
                                                stdout=subprocess.DEVNULL,
                                                stderr=errors, timeout=60)
                    except (PermissionError, OSError) as error:
                        self.skipTest("cannot spawn bash here: %s" % (error,))
                    errors.seek(0)
                    message = errors.read().decode("utf-8", "replace")
                self.assertEqual(result.returncode, 0, message)


if __name__ == "__main__":
    unittest.main()
