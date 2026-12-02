# Shajesh AWS Prefect feasibility — partial evidence, no deployment approval

Owner Shajesh; #105/#106, parent #76. Checked 25 November 2026.
Week 5 feasibility is independent of local PBIs 43–44. Cloud deployment itself
still follows successful local analyses/flow/freshness work.

## Observations and remaining checks

- Prefect is not installed in the inspected project virtual environment. No
  installed version/backend compatibility test can therefore be claimed.
- AWS CLI and boto3 were not available, and no standard home AWS profile or
  AWS credential environment variables were found. Account permissions, quotas,
  available engines, networking and current credits have not been verified.
- The team RDS is MySQL. The current published Prefect SDK lists SQLite and
  PostgreSQL with asynchronous drivers, not MySQL. A candidate cloud metadata
  design therefore uses a separate permitted RDS PostgreSQL backend and
  `postgresql+asyncpg`; check the exact pinned Prefect/driver/database versions
  before claiming compatibility. The team MySQL remains the analytics source.
  [Primary Prefect database settings](https://reference.prefect.io/prefect/settings/models/server/database/).
- Candidate architecture: this student's Docker Prefect server on Elastic
  Beanstalk; this student's separate flow-runner service; external persistent
  RDS metadata; configured access from runner to API and from server to its
  metadata DB. AWS documents database lifecycle separation and security-group
  connectivity for external RDS. No account permission is inferred from those
  general service capabilities.
  [Primary AWS EB/RDS guidance](https://docs.aws.amazon.com/elasticbeanstalk/latest/dg/AWSHowTo.RDS.html).
- Required account checks still include allowed EB Docker platform/roles,
  instance/database classes, PostgreSQL engine/version, quotas, VPC/subnets,
  security groups, temporary-credential lifecycle, runner placement, expected
  resource usage and credit budget. No monthly/hourly price or service allowance
  has been invented. No compute, RDS, networking or IAM changes were made.

## Go/no-go state

**Not ready to authorise cloud deployment on the available evidence.** This is
an evidence gap, not a claim that AWS denied the service or an invented personal
go/no-go decision. #105 remains open until the account checks and Shajesh's real
decision are recorded. #106 remains open until the exact installed/pinned
versions, permitted backend and actual connectivity/persistence are tested.
The user was asked which dedicated Learner Lab surface could be used; access
keys/passwords were not requested. No other student's infrastructure counts as
this student's independent advanced challenge.

The same missing account access prevents #84's independent redeployment proof.
An MLflow health/readback check is useful separate evidence, but is not a
redeployment performed by Shajesh. No cloud/restart task is marked complete.
