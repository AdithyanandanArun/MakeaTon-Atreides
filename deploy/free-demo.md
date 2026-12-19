# FirstGear free demo

Keep the existing Render database until the replacement has been verified. The
blueprint still references it to avoid switching a running school to an empty
database. For an existing service, configure the environment on Render directly.

1. Create an empty Neon project in Singapore. Use the direct TLS PostgreSQL URL
   for the migration. Check the source size and target quota before copying.
   Pause writes, back up the source and restore into the empty target with
   PostgreSQL tools using private connection settings. Use pg_dump -Fc and
   pg_restore --exit-on-error --single-transaction --no-owner --no-acl.
   Do not print URLs, commit backups or copy real records into CI.
2. Compare source and target row counts and active balances. Check old PDF
   storage keys before retiring the old instance. A database copy cannot contain
   files that only existed on its disk. Download those through the authenticated
   API before redeployment and reattach them after migration. Confirm each download.
3. On the target run alembic upgrade head and alembic check from backend.
   Set Render DATABASE_URL to the verified Neon TLS URL. Update any managed
   blueprint database binding before the next sync. Keep the old database
   available for rollback and reconcile new writes before reverting.
4. Generate a random 32-byte token with a password manager. Set FIRSTGEAR_JOB_TOKEN
   to the same value in Render and GitHub Actions secrets. Set Render
   FIRSTGEAR_EMBEDDED_WORKER=1. Leave this off for Compose with its separate worker.
5. After deploying main, verify /health/db, sign-in, balances and PDF downloads.
   Set the GitHub Actions variable FIRSTGEAR_DEMO_URL to the HTTPS onrender.com
   origin without a trailing slash. Manually dispatch FirstGear scheduled jobs
   on main. Verify successful runs in the manager jobs view. Remove the variable
   to stop scheduled wake-ups. Rotate the token in both places if it is exposed.

The demo schedule runs every five minutes from 06:32 to 16:27 IST daily.
While awake the web instance processes jobs every minute and on startup.
Outside this window jobs can be delayed until the next wake. Scheduled Actions
can also run late. Monitor Neon compute and storage, especially PDF uploads
and job history. Free quotas are finite. Use a dedicated always-on worker and
sufficient database capacity for time-critical operations.
