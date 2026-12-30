# Try Rust

Run the example or edit it. The first and last lines are hidden until you edit.

```rust,runnable
# fn main() {
for i in 1..=3 {
    println!("{i}");
    websandbox::flush();
}
# }
```

This block is ordinary Rust. It should have no Run button.

```rust
fn main() {}
```

## An interactive counter

Each click sends a number to the same running program. Stop releases it.

```rust,runnable,simulation
fn init() -> impl FnMut(&[f64]) -> [f64; 1] {
    let mut total = 0.0;
    move |input| {
        total += input[0];
        [total]
    }
}
```
