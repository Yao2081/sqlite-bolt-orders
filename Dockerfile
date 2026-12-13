# Build from the offline context created by scripts/runtime.py on Ubuntu 24.04.
FROM scratch
ADD runtime.tar /
ENV PATH=/usr/lib/llvm-18/bin:/usr/bin:/bin HOME=/tmp PYTHONDONTWRITEBYTECODE=1 PYTHONUTF8=1
WORKDIR /opt/app
LABEL org.opencontainers.image.title="SQLite orders / BOLT 18" org.opencontainers.image.version="1.0"
ENTRYPOINT ["/usr/bin/python3", "/opt/app/scripts/run.py"]
