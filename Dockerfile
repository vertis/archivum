FROM rust:1.91.1-bookworm AS builder
WORKDIR /build
COPY Cargo.toml Cargo.lock ./
COPY src ./src
RUN cargo build --release --locked

FROM scratch AS binary
COPY --from=builder /build/target/release/archivum /archivum

FROM debian:bookworm-slim AS runtime
RUN apt-get update && apt-get install -y --no-install-recommends \
    ca-certificates git git-lfs gh && rm -rf /var/lib/apt/lists/*
COPY --from=builder /build/target/release/archivum /usr/local/bin/archivum
WORKDIR /work
ENTRYPOINT ["archivum"]
