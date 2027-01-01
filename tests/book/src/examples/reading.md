# Reading code

Expand the imports and the entry point independently, without a compiler.
mdBook's eye button reveals another call inside the entry point.

```rust
use std::fmt::Display;
// UNFOLD
fn show(value: impl Display) {
    println!("{value}");
}
// FOLD: Entry point
fn main() {
    show(42);
#     show("Hello from a hidden line!");
}
```

Only standalone comment lines control folding. These are ordinary Rust:

```rust
let example = r#"
// FOLD
"#;
/*
// UNFOLD
*/
println!("{example}"); // FOLD
```
