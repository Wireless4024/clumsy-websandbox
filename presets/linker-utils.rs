use linker_utils::bit_misc::BitExtraction;

paste::paste! {
    #[unsafe(no_mangle)]
    pub extern "C" fn [<ans wer>](n: u32) -> u32 {
        u64::from(n).low_bits(6) as u32 + 1
    }
}
