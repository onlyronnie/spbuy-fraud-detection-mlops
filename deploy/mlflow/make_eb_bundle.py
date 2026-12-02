"""Build the Elastic Beanstalk source bundle (PBI-13).

Usage:  python deploy/mlflow/make_eb_bundle.py
Output: deploy/mlflow/dist/spbuy-mlflow-eb.zip

EB needs the Dockerfile at the ROOT of the ZIP and forward-slash paths (Windows' own
"Send to > Compressed folder" can produce backslash paths that EB rejects).
Only an allow-list of files goes in, so no .env, secrets or test files can slip in.
Timestamps are fixed so the same sources always give the same ZIP.
"""
import hashlib
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
FILES = [
    "Dockerfile",
    "entrypoint.sh",
    ".platform/nginx/conf.d/proxy.conf",
]
OUT = HERE / "dist" / "spbuy-mlflow-eb.zip"
OUT.parent.mkdir(exist_ok=True)

with zipfile.ZipFile(OUT, "w", zipfile.ZIP_DEFLATED) as z:
    for name in FILES:
        data = (HERE / name).read_bytes().replace(b"\r\n", b"\n")   # always LF inside the bundle
        info = zipfile.ZipInfo(name, date_time=(2026, 1, 1, 0, 0, 0))
        info.external_attr = (0o755 if name.endswith(".sh") else 0o644) << 16
        info.compress_type = zipfile.ZIP_DEFLATED
        z.writestr(info, data)

print(f"wrote {OUT}")
for n in zipfile.ZipFile(OUT).namelist():
    print("  ", n)
print("sha256", hashlib.sha256(OUT.read_bytes()).hexdigest())
