# Render demo without external scheduling APIs

Use the existing Render PostgreSQL database. New private PDF uploads are stored
in the database. Before replacing the live image, download any legacy learning
PDFs through the authenticated app. Reattach them after deployment and verify
the downloads. A database backup alone cannot recover files held only on disk.

Set FIRSTGEAR_EMBEDDED_WORKER=1 on the existing Render web service. New
blueprints include this setting. The web process runs a bounded database job
pass at startup and every minute while awake. GitHub Actions only checks the
build and deployment. No scheduler endpoint, webhook or external token is needed.
Keep this flag off for Docker Compose, which runs its own worker.

After deployment verify /health/db, sign-in, PDF replacement and recent job
timestamps in the manager jobs view. Check database expiry and take backups
before the free database expires. Free web instances can sleep. Reminders and
credit releases may be late until the next wake. Use the always-running Compose
worker with the same database for time-critical installations.
