ARG PY_BASE
ARG NODE_BASE
FROM ${PY_BASE} AS pydeps
WORKDIR /opt/tx
COPY sources/api-old/requirements.lock /tmp/requirements.lock
RUN python -m venv /opt/tx/venv && /opt/tx/venv/bin/python -m pip install --no-cache-dir --require-hashes -r /tmp/requirements.lock

FROM ${NODE_BASE} AS webbuild
ENV NEXT_TELEMETRY_DISABLED=1
WORKDIR /opt/tx
COPY sources/web-old/ /opt/tx/web-old/
COPY sources/web-new/ /opt/tx/web-new/
RUN npm install --global --no-audit --no-fund pnpm@11.25.0 && test "$(pnpm --version)" = 11.25.0
RUN cd /opt/tx/web-old && pnpm install --frozen-lockfile --store-dir /opt/pnpm-store
RUN cd /opt/tx/web-new && pnpm install --offline --frozen-lockfile --store-dir /opt/pnpm-store
RUN cd /opt/tx/web-old && pnpm run build
RUN cd /opt/tx/web-new && pnpm run build

FROM ${PY_BASE}
WORKDIR /opt/tx
ENV NEXT_TELEMETRY_DISABLED=1 PYTHONDONTWRITEBYTECODE=1
COPY --from=pydeps /opt/tx/venv /opt/tx/venv
COPY --from=webbuild /usr/local/bin/node /usr/local/bin/node
COPY --from=webbuild /usr/local/lib/node_modules/pnpm /usr/local/lib/node_modules/pnpm
RUN test ! -e /usr/local/bin/pnpm && test ! -L /usr/local/bin/pnpm \
 && test -r /usr/local/lib/node_modules/pnpm/bin/pnpm.mjs \
 && printf '%s\n' '#!/bin/sh' 'exec /usr/local/bin/node /usr/local/lib/node_modules/pnpm/bin/pnpm.mjs "$@"' > /usr/local/bin/pnpm \
 && chmod 0755 /usr/local/bin/pnpm \
 && node --version \
 && test "$(pnpm --version)" = 11.25.0
COPY --from=webbuild /opt/tx/web-old /opt/tx/web-old
COPY --from=webbuild /opt/tx/web-new /opt/tx/web-new
COPY sources/api-old/ /opt/tx/api-old/
COPY sources/api-new/ /opt/tx/api-new/
COPY entrypoint.py api_oci.py web_oci.cjs manifest.json /opt/tx/
RUN python -c "import ast,pathlib;ast.parse(pathlib.Path('/opt/tx/api_oci.py').read_text());ast.parse(pathlib.Path('/opt/tx/entrypoint.py').read_text())" && node --check /opt/tx/web_oci.cjs && /opt/tx/venv/bin/python -c "import psycopg,uvicorn"
ENTRYPOINT ["python","/opt/tx/entrypoint.py"]
