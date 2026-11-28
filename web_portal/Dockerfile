FROM python:3.11-slim
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 RESTAGENT_WEB_DATA=/data
WORKDIR /app
COPY web_portal/requirements.txt /tmp/requirements.txt
RUN pip install --no-cache-dir -r /tmp/requirements.txt && groupadd -g 10001 restagent && useradd -r -u 10001 -g restagent restagent && mkdir -p /data && chown -R restagent:restagent /data /app
COPY --chown=10001:10001 app app
COPY --chown=10001:10001 web web
COPY --chown=10001:10001 samples samples
COPY --chown=10001:10001 web_portal web_portal
USER 10001:10001
EXPOSE 8788
CMD ["python","-m","uvicorn","web_portal.gateway:app","--host","0.0.0.0","--port","8788","--no-access-log","--proxy-headers","--forwarded-allow-ips","127.0.0.1"]
