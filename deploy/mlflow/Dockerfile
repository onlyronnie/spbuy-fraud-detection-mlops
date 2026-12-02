# PBI-12 - MLflow tracking server image (SP-buy fraud project)
# One pinned, repeatable image. The same file is reused for Elastic Beanstalk (PBI-13).
FROM python:3.12-slim

# Pin the version: client and server must match (see docs/mlflow_setup.md).
ARG MLFLOW_VERSION=3.18.0

# MLflow 3.x starts 8 background job-runner processes (~240 MB each, about 3 GB in total) for GenAI features
# we do not use. Without this the server exhausts a 2 GB instance and stops answering.
ENV MLFLOW_SERVER_ENABLE_JOB_EXECUTION=false \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

# pymysql: MySQL driver for the RDS backend store (PBI-16).
# boto3: lets the server store artifacts in S3 (PBI-17), using the instance role's temporary credentials.
ARG PYMYSQL_VERSION=1.1.1
ARG BOTO3_VERSION=1.44.10
RUN pip install "mlflow==${MLFLOW_VERSION}" "pymysql==${PYMYSQL_VERSION}" "boto3==${BOTO3_VERSION}"

# Run as a normal user, not root. /mlflow holds the run database and artifacts.
RUN useradd --create-home --uid 1000 mlflow \
 && mkdir -p /mlflow/artifacts \
 && chown -R mlflow:mlflow /mlflow
USER mlflow
WORKDIR /mlflow

EXPOSE 5000

HEALTHCHECK --interval=15s --timeout=5s --start-period=40s --retries=5 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:5000/health', timeout=4).status==200 else 1)"

# Settings come from environment variables read by entrypoint.sh (see docs/mlflow_deploy.md).
# Defaults = INITIAL temporary setup: SQLite file + artifact folder INSIDE the container.
# --serve-artifacts: clients upload artifacts over HTTP, so they need no access to the container disk.
# PBI-16/PBI-17 change MLFLOW_BACKEND_STORE_URI / MLFLOW_ARTIFACTS_DESTINATION to RDS MySQL and a persistent store.
COPY --chown=mlflow:mlflow --chmod=755 entrypoint.sh /mlflow/entrypoint.sh
# Strip Windows line endings if the file was checked out with CRLF.
RUN sed -i 's/\x0d$//' /mlflow/entrypoint.sh
CMD ["/mlflow/entrypoint.sh"]
