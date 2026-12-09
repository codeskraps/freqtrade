# Fork image: the official Freqtrade image with the fork's freqtrade/ package copied over the stock one.
# Dependencies stay the official ones. FT_TAG must be the upstream tag the fork branch is based on
# (fork/build.sh checks it). Build context: the repo root.
ARG FT_TAG=2026.12
FROM freqtradeorg/freqtrade:${FT_TAG}

ARG FORK_REV=unknown
LABEL org.opencontainers.image.title="freqtrade-fork" \
      org.opencontainers.image.source="https://github.com/codeskraps/freqtrade" \
      org.opencontainers.image.revision="${FORK_REV}"

# Copy over, never delete first: the stock package dir also holds FreqUI (rpc/api_server/ui/installed).
COPY --chown=ftuser:ftuser freqtrade /freqtrade/freqtrade
RUN echo "${FORK_REV}" > /freqtrade/FORK_REV
