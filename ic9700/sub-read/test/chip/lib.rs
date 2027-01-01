//! OpenHamShack's STM32F030 and Cortex-M0 models (MIT) behind a C interface, for a test in Python.
#![allow(dead_code, unused, unexpected_cfgs, static_mut_refs)]
pub mod armv6m;
pub mod stm32f030;
pub mod tx_guard {
    #[derive(Clone, Copy)] pub enum GuestTxKind { SubCpuEnable, SubCpuBand, SubCpuLo }
    #[derive(Clone, Default)] pub struct GuestTxObserver { pub counts: [u32; 3] }
    impl GuestTxObserver { pub const fn new() -> Self { Self { counts: [0; 3] } } pub fn observe(&mut self, k: GuestTxKind, n: u32) { self.counts[k as usize] += n; } }
}
use stm32f030::Machine;
#[no_mangle] pub unsafe extern "C" fn sub_new(rom: *const u8) -> *mut Machine {
    let v: &'static mut [u8] = Box::leak(std::slice::from_raw_parts(rom, 32768).to_vec().into_boxed_slice()); Box::into_raw(Box::new(Machine::new(v))) }
#[no_mangle] pub unsafe extern "C" fn sub_run(m: *mut Machine, t: u64) { (*m).run_until(t) }
#[no_mangle] pub unsafe extern "C" fn sub_ticks(m: *mut Machine) -> u64 { (*m).hw.ticks }
#[no_mangle] pub unsafe extern "C" fn sub_reset(m: *mut Machine, t: u64) { (*m).cold_reset(t) }
#[no_mangle] pub unsafe extern "C" fn sub_pin(m: *mut Machine, port: u32, bit: u32, high: u32) { (*m).hw.pin(port as usize, bit, high != 0) }
#[no_mangle] pub unsafe extern "C" fn sub_out(m: *mut Machine, port: u32, bit: u32) -> u32 {       // as seen on the wire: AF and inputs are pulled up
    let g = &(*m).hw.gpio[port as usize]; if g[0] >> (bit * 2) & 3 == 1 { g[5] >> bit & 1 } else { 1 } }
#[no_mangle] pub unsafe extern "C" fn sub_offer(m: *mut Machine) -> u32 { let g = &(*m).hw.gpio[1]; (g[0] >> 8 & 3 == 2) as u32 }
#[no_mangle] pub unsafe extern "C" fn sub_byte(m: *mut Machine, mosi: u32) -> u32 { (*m).hw.spi_byte(mosi as u8) as u32 }
#[no_mangle] pub unsafe extern "C" fn sub_mem(m: *mut Machine, a: u32) -> u32 { use armv6m::Bus; if a >> 24 == 0x20 { (&(*m).hw.ram)[(a & 0xffc) as usize..][..4].iter().rev().fold(0, |v, b| v << 8 | *b as u32) } else { (*m).hw.read(a, 4) } }
#[no_mangle] pub unsafe extern "C" fn sub_info(m: *mut Machine, k: u32) -> u64 { let m = &*m; match k {
    0 => m.cpu.r[15] as u64, 1 => m.cpu.fault.is_some() as u64, 2 => m.hw.bad_memory.map_or(0, |a| a as u64), 3 => m.hw.erased as u64, 4 => m.hw.programmed as u64,
    5 => m.cpu.r[13] as u64, 6 => m.hw.spi_clocks, 7 => m.hw.pf_requested_high as u64, 8 => m.cpu.primask as u64, 9 => m.hw.lo_records, 10 => m.cpu.r[14] as u64, _ => 0 } }
