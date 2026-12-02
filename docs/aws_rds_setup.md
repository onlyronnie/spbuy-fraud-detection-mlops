# PBI-08 — Shared RDS MySQL setup

Owner: **Elan** · Issues: #8 (PBI-08), #133, #134, #135
Status: **Ready for review — Elan, 2026-11-22.**

> No passwords in this file. Passwords go in each person's own `.env` (ignored by Git).

## 1. Database settings

| Setting | Value |
| --- | --- |
| AWS account | Elan's AWS Academy Learner Lab |
| Region | us-east-1 (N. Virginia), AZ us-east-1a |
| Engine / version | MySQL 8.4.11 (parameter group default.mysql8.4) |
| DB identifier | almlopca1 |
| Instance class | db.t3.small, 2 vCPU, 2 GB RAM (Learner Lab allows nano/micro/small/medium) |
| Storage | 100 GiB gp3 (3000 IOPS, 125 MiBps), encrypted, autoscaling off |
| Deployment | Single-AZ (Multi-AZ: No), Dev/Test template |
| Schemas | `spbuy` (project data, matches `RDS_DB` in `.env.example`); `mlflow` (MLflow backend, PBI-16). Both created manually in Workbench (no initial DB name was set in RDS). |
| Master username | `<master user>` (not recorded here, like the password) |
| Automated backups | Off |
| Enhanced monitoring | Off (not supported in Learner Lab) |
| Deletion protection | Enabled |

## 2. Network and access

| Setting | Value |
| --- | --- |
| VPC | Default VPC (`vpc-0ced5e3b069f745c8`), default subnet group |
| Public access | Yes |
| Security group | almlops-mysql-security-grp (`sg-010fd67dbfd95958a`) |
| Inbound rule | MySQL/Aurora, port 3306, source 0.0.0.0/0 |

**Why 0.0.0.0/0:** four laptops and the MLflow server on Elastic Beanstalk connect from changing IPs.

**Risk:** anyone can reach port 3306; only the password protects it. No sensitive data is stored. Better option in industry: allow only known IPs.

## 3. How to connect

| Item | Value |
| --- | --- |
| Endpoint (host) | `almlopca1.cx02ss6okje3.us-east-1.rds.amazonaws.com` |
| Port | 3306 |
| Schema | `spbuy` |

Steps for a teammate:
1. Get the password from Elan privately (not via GitHub).
2. Copy `.env.example` to `.env` and fill in `RDS_HOST`, `RDS_USER`, `RDS_PASSWORD`.
3. Connect in MySQL Workbench with the same values, or use the Python helper from PBI-10.

## 4. Connection proof

Run in Workbench:

```sql
SELECT VERSION(), DATABASE(), CURRENT_USER();
```

| Who | Date | Computer | Result |
| --- | --- | --- | --- |
| Elan | 2026-11-21 | own laptop | 8.4.11 · spbuy · `<master user>`@% · 12:18:25 (server time, UTC) |
| Shajesh | 2026-11-21 | own laptop | 8.4.11 · spbuy · `<master user>`@% · 12:40:22 (server time, UTC) |
| Veron | 2026-11-22 | own laptop | 8.4.11 · spbuy · `<master user>`@% · 06:58:30 (server time, UTC) — PR review |

All three connections reached the same server, schema and user at different times.

![Elan's connection](images/rds_connection_elan.png)

![Shajesh's connection](images/rds_connection_shajesh.png)

## 5. Restart and recovery

- **Stop temporarily:** RDS → Actions → Stop temporarily. AWS restarts it automatically after 7 days.
- **Endpoint:** stays the same after stop/start. Changes only if the DB is deleted and recreated.
- **Credits:** US$50 limit. If used up, the account is frozen permanently. Stop the DB when not needed for several days.
- **Data loss:** backups are off. If the DB is lost, recreate it with these settings and reload data with PBI-11.
- **Do not delete** the DB before the Week 7 interview. Deletion protection is enabled to prevent accidents.

## 6. Checklist

- [x] DB status is Available
- [x] Deletion protection enabled
- [x] Schema `spbuy` exists
- [x] Inbound 3306 rule added
- [x] Elan connected
- [x] One teammate connected from their own laptop
- [x] No password in this file or in Git
