FROM alpine:3.24.2@sha256:294b683cb724975bec92580e1e685676bd4b50bda910ddb8c51d4cabeaec77e6
ARG TARGETARCH
LABEL org.opencontainers.image.title="DSH Native dependency payload" \
      io.istore.dsh.role="native-payload" \
      io.istore.dsh.version="0.2.2-rc.5" \
      io.istore.dsh.node="24.22.1" \
      io.istore.dsh.arch="${TARGETARCH}"
COPY payload/ /payload/
WORKDIR /payload
ENTRYPOINT ["/bin/busybox"]
CMD ["ls", "-lh"]
