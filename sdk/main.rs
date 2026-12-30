#![feature(internal_output_capture)]

use std::io::set_output_capture;
use std::process::{ExitCode, Termination};

// Define the Wasm ABI in the SDK crate, not in the user's lint context. Only
// the invocation goes after the snippet, preserving its line numbers and main's privacy.
#[macro_export]
macro_rules! entry {
    ($main:path) => {
        #[unsafe(no_mangle)]
        pub extern "C" fn __websandbox_main() -> i32 {
            $crate::run($main)
        }

        #[unsafe(no_mangle)]
        pub extern "C" fn __websandbox_flush() {
            $crate::flush();
        }
    };
}

pub fn run<T: Termination>(main: fn() -> T) -> i32 {
    // wasm32-unknown-unknown discards stdio. Rust's test capture sees the
    // print macros even in prebuilt dependencies, in a single ordered buffer.
    set_output_capture(Some(Default::default()));
    std::panic::set_hook(Box::new(|info| {
        // std takes the capture buffer out of TLS during formatting. A panic
        // in Display or Debug must still reach the host, not a discarded stderr.
        flush();
        send(format!("{info}\n").as_bytes());
    }));
    let status = main().report();
    // ExitCode is opaque. Report success or failure, not a native process status.
    i32::from(status != ExitCode::SUCCESS)
}

pub fn flush() {
    if let Some(output) = set_output_capture(None) {
        send(&output.lock().unwrap());
    }
}

fn send(bytes: &[u8]) {
    #[link(wasm_import_module = "websandbox")]
    unsafe extern "C" {
        fn write(ptr: *const u8, len: usize);
    }
    // SAFETY: the host reads the slice synchronously and retains no pointer.
    unsafe { write(bytes.as_ptr(), bytes.len()) };
}
