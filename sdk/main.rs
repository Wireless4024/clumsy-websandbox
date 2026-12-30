#![feature(internal_output_capture)]

use std::cell::RefCell;
use std::io::set_output_capture;
use std::process::{ExitCode, Termination};

// Define the Wasm ABI in the SDK crate, not in the user's lint context. Only
// the invocation goes after the source, preserving line numbers and private entry points.
#[macro_export]
macro_rules! entry {
    (simulation, $init:path) => {
        $crate::entry!(start, $init);

        #[unsafe(no_mangle)]
        pub extern "C" fn __websandbox_step(len: usize) {
            $crate::step(len);
        }
    };
    ($runner:ident, $entry:path) => {
        #[unsafe(no_mangle)]
        pub extern "C" fn __websandbox_main() -> i32 {
            $crate::$runner($entry)
        }

        #[unsafe(no_mangle)]
        pub extern "C" fn __websandbox_flush() {
            $crate::flush();
        }
    };
}

fn capture() {
    // wasm32-unknown-unknown discards stdio. Rust's test capture sees the
    // print macros even in prebuilt dependencies, in a single ordered buffer.
    set_output_capture(Some(Default::default()));
    std::panic::set_hook(Box::new(|info| {
        // std takes the capture buffer out of TLS during formatting. A panic
        // in Display or Debug must still reach the host, not a discarded stderr.
        flush();
        send(format!("{info}\n").as_bytes(), true);
    }));
}

pub fn run<T: Termination>(main: fn() -> T) -> i32 {
    capture();
    let status = main().report();
    // ExitCode is opaque. Report success or failure, not a native process status.
    i32::from(status != ExitCode::SUCCESS)
}

/// Deliver print output now, keeping the same capture buffer for later writes.
pub fn flush() {
    if let Some(output) = set_output_capture(None) {
        {
            let mut bytes = output.lock().unwrap();
            if !bytes.is_empty() {
                send(&bytes, false);
                bytes.clear();
            }
        }
        set_output_capture(Some(output));
    }
}

fn send(bytes: &[u8], panic: bool) {
    #[link(wasm_import_module = "websandbox")]
    unsafe extern "C" {
        fn write(ptr: *const u8, len: usize, panic: bool);
    }
    // SAFETY: the host reads the slice synchronously and retains no pointer.
    unsafe { write(bytes.as_ptr(), bytes.len(), panic) };
}

// The worker owns one instance and calls it serially. Keep the user's state in
// its closure, not in JS or in an unsafe global in the user's source.
type Step = Box<dyn FnMut(usize)>;
thread_local! {
    static STEP: RefCell<Option<Step>> = const { RefCell::new(None) };
}

pub fn start<F, R>(init: fn() -> F) -> i32
where
    F: FnMut(&[f64]) -> R + 'static,
    R: AsRef<[f64]>,
{
    capture();
    let mut update = init();
    let mut input = Vec::new();
    STEP.set(Some(Box::new(move |len| {
        #[link(wasm_import_module = "websandbox")]
        unsafe extern "C" {
            fn read(ptr: *mut f64, len: usize);
            fn frame(ptr: *const f64, len: usize);
        }
        input.resize(len, 0.0);
        // SAFETY: the host copies exactly len doubles in and copies the result
        // out synchronously. Neither call retains a view into Wasm memory.
        unsafe { read(input.as_mut_ptr(), len) };
        let result = update(&input);
        let values = result.as_ref();
        unsafe { frame(values.as_ptr(), values.len()) };
    })));
    0
}

pub fn step(len: usize) {
    STEP.with_borrow_mut(|step| step.as_mut().expect("simulation not initialized")(len));
}
