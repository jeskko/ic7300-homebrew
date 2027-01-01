/* Runs in the RAM of the IC-9700's sub CPU (STM32F030C6, Cortex-M0) and sends its flash to the main CPU, again and again.
 * It only reads: no register of the flash controller is written. MIT.
 *
 * Each pass: 8 bytes MAGIC, 32 bytes information (the words in `info`), the 32,768 bytes of flash, CRC-32 of both.
 * One byte at a time, with the handshake of Icom's own update program: we pull PB4 low (a byte is ready), the main CPU answers
 * with PB5 low and clocks it out of SPI1. PB6 high: the main CPU asks for nothing. Linked at 0x20000100, see ../build.sh. */
#include <stdint.h>

#define REG(a)     (*(volatile uint32_t *)(a))
#define IN         REG(0x48000410u)              /* port B */
#define SET        REG(0x48000418u)
#define CLEAR      REG(0x48000428u)
#define MODER      REG(0x48000400u)
#define AFRL       REG(0x48000420u)
#define RESET2     REG(0x4002100Cu)              /* bit 12: SPI1 */
#define CR1        REG(0x40013000u)
#define CR2        REG(0x40013004u)
#define STATUS     REG(0x40013008u)
#define DATA       (*(volatile uint8_t *)0x4001300Cu)
#define OFFER      0x10u
#define GO         0x20u
#define REQUEST    0x40u

static uint32_t cr1, cr2, crc;

static void raw(uint32_t b)
{
    while (~IN & (GO | REQUEST)) { }
    RESET2 |= 0x1000u;                           /* drops what the SPI still holds, half a byte too */
    RESET2 &= ~0x1000u;
    CR2 = cr2;
    CR1 = cr1;
    while (!(STATUS & 2u)) { }
    DATA = (uint8_t)b;                           /* waits in the SPI until the main CPU clocks */
    CLEAR = OFFER;
    while (IN & GO) { }
    MODER = (MODER & ~0x300u) | 0x200u;          /* PB4 is MISO */
    while (!(STATUS & 1u)) { }
    SET = OFFER;
    MODER = (MODER & ~0x300u) | 0x100u;
}

static void send(uint32_t b)
{
    crc ^= b;
    for (uint32_t i = 0; i < 8u; i++)
        crc = crc >> 1 ^ (crc & 1u ? 0xEDB88320u : 0u);
    raw(b);
}

static void word(uint32_t w)
{
    for (uint32_t i = 0; i < 4u; i++, w >>= 8)
        send(w & 255u);
}

__attribute__((noreturn, used)) void stub(void)
{
    cr1 = CR1;
    cr2 = CR2;
    SET = OFFER;
    AFRL &= ~0xF0000u;
    for (;;) {
        static const char magic[] = "SUB1READ";
        for (uint32_t i = 0; i < 8u; i++)
            raw((uint32_t)magic[i]);
        crc = 0xFFFFFFFFu;
        word(REG(0x40015800u));                  /* chip */
        word(REG(0x4002201Cu));                  /* FLASH_OBR: read-out protection as it is in force */
        word(REG(0x40022020u));                  /* FLASH_WRPR */
        for (uint32_t i = 0; i < 4u; i++)        /* option bytes */
            word(REG(0x1FFFF800u + 4u * i));
        word(REG(0x1FFFF7CCu));                  /* size of the flash, KB */
        for (uint32_t a = 0x08000000u; a < 0x08008000u; a += 4u)
            word(REG(a));
        uint32_t c = ~crc;
        for (uint32_t i = 0; i < 4u; i++, c >>= 8)
            raw(c & 255u);
    }
}

/* the first instructions, at 0x20000100: we come here by a return, with any stack pointer */
__attribute__((naked, noreturn, section(".start"))) void start(void)
{
    __asm__ volatile("cpsid i\n\tldr r0, =0x20001000\n\tmov sp, r0\n\tldr r0, =stub\n\tbx r0\n\t.ltorg");
}
