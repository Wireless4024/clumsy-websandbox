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

## Just a fragment

This book supplies a `main` that accepts `?`. Change the number, or replace the
fragment with your own complete program in the editor.

```rust,runnable
let answer = "41".parse::<u32>()?;
println!("{}", answer + 1);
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

## Gravity

Click the canvas to kick the ball. Rust owns the height, velocity and number
of kicks. Each frame advances one tick; Stop releases the simulation.

```rust,runnable,simulation,gravity
fn init() -> impl FnMut(&[f64]) -> [f64; 2] {
    let (mut height, mut velocity, mut kicks) = (0.0, 0.0, 0.0);
    move |input| {
        kicks += input[0];
        velocity = (velocity + input[0] * 6.0 - 0.25).min(6.0);
        height = (height + velocity).clamp(0.0, 126.0);
        if height == 0.0 || height == 126.0 {
            velocity = 0.0;
        }
        [height, kicks]
    }
}
```

## Focus on the functions

Change `BASE + 2` in Edit. The imports, setup and entry point still run even
when their sections are closed. Expand a section to change it too.

```rust,runnable
use std::fmt::Display;
// UNFOLD
fn show(value: impl Display) {
    println!("value: {value}");
}
// FOLD: Setup
const BASE: i32 = 40;
// UNFOLD
fn answer() -> i32 {
    BASE + 2
}
// FOLD
fn main() {
    show(answer());
}
```
