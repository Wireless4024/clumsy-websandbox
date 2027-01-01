//! One synchronous host track. Compile with WebSandbox.compile and the Clumsy payload.
use clumsy_tensor::Tensor;
use std::io::{self, Write};

#[link(wasm_import_module = "host")]
unsafe extern "C" {
    fn now_ms() -> f64;
    fn trace(ptr: *const u8, len: usize);
}

fn now_ns() -> u64 {
    // SAFETY: the host returns performance.now() in milliseconds, with no pointers.
    (unsafe { now_ms() } * 1_000_000.0) as u64
}

#[unsafe(no_mangle)]
pub extern "C" fn run() -> f32 {
    let data = vec![1_f32; 256 * 1024];
    let start = now_ns();
    let x = Tensor::from_slice(&data, &[data.len()]).unwrap();
    let ready = now_ns();
    let sum = clumsy_runtime::block_on(x.sum(.., false)).unwrap();
    let reduced = now_ns();
    let value = sum.get::<f32>(&[]).unwrap();
    let end = now_ns();

    // Encode only after measuring. Equal timestamps keep this explicit nesting order.
    use Kind::*;
    let events = [
        (start, Begin, "step"),
        (start, Begin, "Tensor::from_slice"),
        (ready, End, ""),
        (ready, Instant, "input ready"),
        (ready, Begin, "block_on(Tensor::sum)"),
        (reduced, End, ""),
        (reduced, Begin, "Tensor::get"),
        (end, End, ""),
        (end, End, ""),
    ];
    let mut bytes = Vec::new();
    write_pftrace(&mut bytes, &events).unwrap();
    // SAFETY: the host copies the bytes before returning; Rust keeps ownership.
    unsafe { trace(bytes.as_ptr(), bytes.len()) };
    value
}

#[derive(Clone, Copy)]
enum Kind {
    Begin = 1,
    End = 2,
    Instant = 3,
}

// Only the protobuf fields needed for one named TrackDescriptor and TrackEvents.
// https://github.com/google/perfetto/tree/main/protos/perfetto/trace/track_event
fn write_pftrace(out: &mut impl Write, events: &[(u64, Kind, &str)]) -> io::Result<()> {
    let mut packet = Vec::new();
    let mut payload = Vec::new();
    uint(&mut payload, 1, 1); // track uuid
    bytes(&mut payload, 2, b"Clumsy / Wasm CPU");
    uint(&mut packet, 10, 1); // packet sequence id
    uint(&mut packet, 13, 1); // SEQ_INCREMENTAL_STATE_CLEARED
    bytes(&mut packet, 60, &payload); // TrackDescriptor
    write_packet(out, &packet)?;

    for &(timestamp, kind, name) in events {
        payload.clear();
        uint(&mut payload, 9, kind as u64);
        uint(&mut payload, 11, 1); // track uuid
        if !name.is_empty() {
            bytes(&mut payload, 23, name.as_bytes());
        }
        packet.clear();
        uint(&mut packet, 8, timestamp);
        uint(&mut packet, 10, 1);
        bytes(&mut packet, 11, &payload); // TrackEvent
        write_packet(out, &packet)?;
    }
    out.flush()
}

fn write_packet(out: &mut impl Write, packet: &[u8]) -> io::Result<()> {
    // Trace.packet = 1, length-delimited. The outer Trace needs no final footer.
    out.write_all(&[0x0a])?;
    varint(out, packet.len() as u64)?;
    out.write_all(packet)
}

fn uint(buf: &mut Vec<u8>, field: u64, n: u64) {
    varint(buf, field << 3).unwrap();
    varint(buf, n).unwrap();
}

fn bytes(buf: &mut Vec<u8>, field: u64, value: &[u8]) {
    varint(buf, field << 3 | 2).unwrap();
    varint(buf, value.len() as u64).unwrap();
    buf.extend_from_slice(value);
}

fn varint(out: &mut impl Write, mut n: u64) -> io::Result<()> {
    while n >= 128 {
        out.write_all(&[n as u8 | 0x80])?;
        n >>= 7;
    }
    out.write_all(&[n as u8])
}
