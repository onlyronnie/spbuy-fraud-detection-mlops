#!/bin/sh
# Starts the MLflow server. Every setting can be changed with an environment variable
# (Elastic Beanstalk environment properties) without editing the image.
# Defaults = the initial temporary setup (SQLite + container-local artifacts).
set -e

PORT="${PORT:-5000}"
BACKEND="${MLFLOW_BACKEND_STORE_URI:-sqlite:////mlflow/mlflow.db}"      # PBI-16: RDS MySQL URI goes here
ARTIFACTS="${MLFLOW_ARTIFACTS_DESTINATION:-/mlflow/artifacts}"          # PBI-17: s3://... goes here

set -- --host 0.0.0.0 --port "$PORT" \
       --backend-store-uri "$BACKEND" \
       --artifacts-destination "$ARTIFACTS" \
       --serve-artifacts \
       --workers "${MLFLOW_WORKERS:-2}"       # default is 4; each worker holds ~300 MB, too much for a 2 GB instance

# Comma-separated Host headers the server accepts, e.g. my-env.eba-xxxx.us-east-1.elasticbeanstalk.com
if [ -n "$MLFLOW_ALLOWED_HOSTS" ]; then
  set -- "$@" --allowed-hosts "$MLFLOW_ALLOWED_HOSTS"
fi

# Do not print the backend URI: it can contain a database password.
echo "Starting MLflow on port $PORT (allowed hosts: ${MLFLOW_ALLOWED_HOSTS:-default})"
exec mlflow server "$@"
