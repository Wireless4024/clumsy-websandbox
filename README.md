# clumsy-websandbox

Compile and run Rust in a browser tab. The compiler and linker run as
WebAssembly and produce `wasm32-unknown-unknown` modules. You choose the
crates when you build the payload. Readers don't need Cargo, a Clumsy
checkout or a server that executes code.

**[Integration guide](docs/README.md)** · [Browser SDK](docs/sdk.md) ·
[mdBook](docs/mdbook.md) · [Book plugins](docs/plugins.md)

## Try it in a book

With the [mdBook adapter](docs/mdbook.md), add `runnable` to a Rust fence:

````markdown
```rust,runnable
fn main() {
    println!("Hello from the browser!");
}
```
````

Readers can edit the code, run it locally and download the compiled Wasm.
Try the [example book](tests/book/src/index.md), [fold setup code](docs/mdbook.md#fold-boilerplate)
or [wrap a Clumsy Tensor fragment](docs/plugins.md#wrap-a-clumsy-fragment).
For a custom page, see [how to display a finished trace in Perfetto](docs/perfetto.md).

## Get the tools

- [Use the archives](docs/README.md#use-the-archives) to skip building the compiler.
- [Bake a payload](docs/payloads.md) to include your own crates.
- [Build from source](docs/build.md) to work on the compiler or SDK.

## Prepare a reviewed release

Maintainers can [check a local candidate or publish through GitHub Actions](docs/build.md#prepare-a-reviewed-release).
Review [binary distribution](THIRD_PARTY.md#binary-distribution) before shipping either kit.

## License

Original clumsy-websandbox work is available under the [MIT License](LICENSE-MIT)
or the [Apache License, Version 2.0](LICENSE-APACHE), at your option. Third-party
material retains its own terms. Keep the [notice](NOTICE.md) and license files
that `sdk.py` stages with the SDK. Review [payload dependencies](THIRD_PARTY.md#binary-distribution)
separately before distributing a compiler or baked crates.
