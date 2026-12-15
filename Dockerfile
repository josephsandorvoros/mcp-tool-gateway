FROM python:3.12-slim
LABEL org.opencontainers.image.source="https://github.com/josephsandorvoros/mcp-tool-gateway" \
      org.opencontainers.image.licenses="MIT"
WORKDIR /app
RUN pip install --no-cache-dir --quiet "mcp==1.30.0" httpx
COPY server.py demo.py /app/
# Runtime-added upstreams (POST /admin/upstreams) persist here — mount a
# named volume at /data so they survive container recreation.
RUN mkdir -p /data
VOLUME /data
EXPOSE 3100
HEALTHCHECK --interval=30s --timeout=6s --retries=3 --start-period=20s \
  CMD python -c "import httpx; httpx.get('http://127.0.0.1:3100/health', timeout=4).raise_for_status()"
CMD ["python", "server.py"]
