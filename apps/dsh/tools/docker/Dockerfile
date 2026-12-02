# Reviewed upstream images supply the base distribution and browser stack.
# BASE_IMAGE must be an immutable, platform-specific upstream digest.
ARG BASE_IMAGE
FROM ${BASE_IMAGE}
USER root
ARG PROFILE
ARG UPSTREAM_REFERENCE
LABEL org.opencontainers.image.title="LinkEase DSH" \
      org.opencontainers.image.source="https://github.com/istoreos/istoreos-app-hub" \
      io.linkease.dsh.profile="${PROFILE}" \
      io.linkease.dsh.upstream="${UPSTREAM_REFERENCE}"
# Standard is aligned to the qualified Native DSH and dependency lock. Enhanced
# retains its matching upstream DSH/Browser Use versions and browser assets.
COPY package.json package-lock.json /opt/linkease-dsh/standard/
RUN if [ "$PROFILE" = standard ]; then \
      cd /opt/linkease-dsh/standard && npm ci --omit=dev --no-audit --no-fund; \
    fi
COPY gateway.cjs /opt/linkease-dsh/gateway.cjs
COPY supervisor.cjs capture-core.cjs patch-upstream.cjs healthcheck.cjs /opt/linkease-dsh/
RUN node /opt/linkease-dsh/patch-upstream.cjs "$PROFILE"
ENV LINKEASE_DSH_PROFILE=${PROFILE}
EXPOSE 3080
HEALTHCHECK --interval=15s --timeout=5s --start-period=60s --retries=4 CMD ["node", "/opt/linkease-dsh/healthcheck.cjs"]
ENTRYPOINT ["node", "/opt/linkease-dsh/supervisor.cjs"]
CMD []
