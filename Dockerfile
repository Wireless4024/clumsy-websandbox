# Linux amd64. Pin the Node image and Debian packages independently of the
# Rust/Wild recipe. Only signed repository metadata from this snapshot is used.
FROM node:22.24.0-trixie@sha256:797b650165d4bcb42a5b09cf1322cd75269a46d9aa4c7dcfae4442f30b0380ea AS tools
RUN test "$(dpkg --print-architecture)" = amd64 \
    && rm -f /etc/apt/sources.list.d/debian.sources \
    && printf '%s\n' \
      'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian/20261220T000000Z/ trixie main' \
      'deb [check-valid-until=no] https://snapshot.debian.org/archive/debian-security/20261220T000000Z/ trixie-security main' \
      > /etc/apt/sources.list \
    && apt-get update \
    && apt-get install -y --no-install-recommends python3 build-essential cmake pkg-config xz-utils zstd \
       binutils libxml2 zlib1g-dev \
    && rm -rf /var/lib/apt/lists/*

ENV NIGHTLY=nightly-2026-12-16 RUSTUP_HOME=/opt/rustup CARGO_HOME=/opt/cargo PATH=/opt/cargo/bin:${PATH}
RUN curl -fsSL https://static.rust-lang.org/rustup/archive/1.29.4/x86_64-unknown-linux-gnu/rustup-init -o /tmp/rustup-init \
    && echo 'dd881cd289f588cae10e098b675fe77e2dc66cba7246a2ef2381f33a0f363c13  /tmp/rustup-init' | sha256sum -c - \
    && chmod +x /tmp/rustup-init \
    && /tmp/rustup-init -y --no-modify-path --profile minimal --default-toolchain "$NIGHTLY" \
    && rm /tmp/rustup-init
WORKDIR /work

# The verifier receives neither WebSandbox's Python implementation nor any
# compiler build outputs. Wild is an independent locked input to the baker.
FROM tools AS verifier
ENV NODE_PATH=/opt/browser/node_modules
RUN curl -fsSL https://github.com/rust-lang/mdBook/releases/download/v0.5.4/mdbook-v0.5.4-x86_64-unknown-linux-gnu.tar.gz -o /tmp/mdbook.tar.gz \
    && echo '3f28de05dafca9d0f2eab99c662116b0e37b89b1d96a08f8f430b9eeae958cd7  /tmp/mdbook.tar.gz' | sha256sum -c - \
    && tar -C /usr/local/bin -xzf /tmp/mdbook.tar.gz mdbook \
    && rm /tmp/mdbook.tar.gz \
    && npm install --prefix /opt/browser --no-save --no-package-lock --no-audit --ignore-scripts playwright@1.58.2 \
    && /opt/browser/node_modules/.bin/playwright install --with-deps --only-shell chromium \
    && rm -rf /var/lib/apt/lists/*
COPY recipes/${NIGHTLY}/recipe.toml ./recipe.toml
RUN revision=$(python3 -I -c 'import tomllib; print(tomllib.load(open("recipe.toml", "rb"))["wild"])') \
    && git init -q wild \
    && git -C wild fetch --depth=1 --no-tags https://github.com/wild-linker/wild "$revision" \
    && git -C wild checkout -q --detach "$revision"
COPY tests/release.py tests/
COPY presets/linker-utils.* presets/
CMD ["python3", "-I", "-B", "tests/release.py", "/candidate", "--workspace", "wild"]

# Run the expensive build in a disposable container, not an image layer.
FROM tools AS builder
COPY package.json package-lock.json tsconfig.json ./
RUN npm ci --ignore-scripts --no-audit --no-fund
COPY recipes/${NIGHTLY}/*.toml recipes/${NIGHTLY}/*.patch recipes/${NIGHTLY}/link.py recipes/${NIGHTLY}/
COPY recipes/${NIGHTLY}/notices/ recipes/${NIGHTLY}/notices/
COPY sdk/ sdk/
COPY mdbook/ mdbook/
COPY tests/book.cjs tests/browser.html tests/serve.py tests/
COPY *.py LICENSE-APACHE LICENSE-MIT NOTICE.md THIRD_PARTY.md ./
ENV JOBS=4
CMD ["sh", "-c", "dpkg-query -W libc6-dev:amd64 && exec python3 -I -B release.py build \"$NIGHTLY\" -j \"$JOBS\" -o /out/dist"]
