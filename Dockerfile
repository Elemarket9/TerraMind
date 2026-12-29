FROM python:3.12-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TERRAMIND_VAULT=/var/lib/terramind
WORKDIR /opt/terramind
RUN groupadd --gid 10001 terramind && useradd --uid 10001 --gid 10001 --no-create-home --shell /usr/sbin/nologin terramind \
    && install -d -m 0700 -o 10001 -g 10001 /var/lib/terramind
COPY --chown=10001:10001 terramind/ ./terramind/
USER 10001:10001
VOLUME ["/var/lib/terramind"]
HEALTHCHECK --interval=60s --timeout=10s --start-period=120s --retries=3 CMD ["python","-m","terramind.service","--healthcheck"]
ENTRYPOINT ["python","-m","terramind.service"]
