# PostgreSQL Primary Failover Runbook

## Severity & Escalation
- **Severity:** SEV-1 if primary is unreachable for > 60 seconds.
- **Primary On-Call:** Database Reliability Engineering (`#dre-oncall`).
- **RTO Target:** < 3 minutes | **RPO Target:** < 5 seconds.

## Pre-Failover Verification
Before promoting a read replica, confirm the primary is genuinely down and not experiencing a transient network blip:
1. Check PgBouncer pool health: `psql -h pgbouncer.internal -p 6432 -U pgbouncer_admin pgbouncer -c "SHOW POOLS;"`
2. Verify replication lag on candidate replica `pg-replica-01`:
   ```sql
   SELECT now() - pg_last_xact_replay_timestamp() AS replication_lag;
   ```
3. Ensure `replication_lag` is under 10 seconds before promoting.

## Manual Replica Promotion Steps
1. Drain write traffic by switching PgBouncer to `PAUSE`:
   `psql -h pgbouncer.internal -p 6432 -U pgbouncer_admin pgbouncer -c "PAUSE;"`
2. Promote `pg-replica-01` to primary:
   `pg_ctl promote -D /var/lib/postgresql/16/main`
3. Verify the promoted node is accepting writes:
   `psql -h pg-replica-01.internal -U postgres -c "SELECT pg_is_in_recovery();"` (must return `f`).
4. Update the internal DNS CNAME `pg-primary.internal` to point to `pg-replica-01.internal` (TTL 5s).
5. Resume PgBouncer traffic:
   `psql -h pgbouncer.internal -p 6432 -U pgbouncer_admin pgbouncer -c "RESUME;"`

## Post-Failover Checklist
- Confirm application error rates return to baseline (< 0.1% 5xx) in Grafana.
- Rebuild the old primary as a streaming standby using `pg_basebackup` before re-attaching it to the cluster.
