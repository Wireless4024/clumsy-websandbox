# Checks

Fix the type error in the editor, then run again.

```rust,runnable,compile_fail
// A comment mentioning fn main() is not an entry point.
let answer: i32 = "42";
println!("{answer}");
```

This example is expected to panic.

```rust,runnable,should_panic
fn main() { panic!("deliberate panic"); }
```

This one runs until you press Stop. The automated check only compiles it.

```rust,runnable,no_run
fn main() {
    print!("Still running");
    websandbox::flush();
    loop {}
}
```
