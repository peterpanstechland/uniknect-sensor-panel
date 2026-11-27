#include "voice.h"
#include "stm32f413xx.h"
#include <string.h>

/* Five columns per glyph, least significant bit at the top. */
static const uint8_t letters[][5] = {
    {126, 17, 17, 17, 126}, {127, 73, 73, 73, 54}, {62, 65, 65, 65, 34},  {127, 65, 65, 34, 28},
    {127, 73, 73, 73, 65},  {127, 9, 9, 9, 1},     {62, 65, 73, 73, 122}, {127, 8, 8, 8, 127},
    {0, 65, 127, 65, 0},    {32, 64, 65, 63, 1},   {127, 8, 20, 34, 65},  {127, 64, 64, 64, 64},
    {127, 2, 12, 2, 127},   {127, 4, 8, 16, 127},  {62, 65, 65, 65, 62},  {127, 9, 9, 9, 6},
    {62, 65, 81, 33, 94},   {127, 9, 25, 41, 70},  {70, 73, 73, 73, 49},  {1, 1, 127, 1, 1},
    {63, 64, 64, 64, 63},   {31, 32, 64, 32, 31},  {63, 64, 56, 64, 63},  {99, 20, 8, 20, 99},
    {7, 8, 112, 8, 7},      {97, 81, 73, 69, 67}};
static void spi(uint8_t v) {
    while (!(SPI1->SR & SPI_SR_TXE)) {
    }
    *(volatile uint8_t *)&SPI1->DR = v;
}
static void command(uint8_t cmd, const uint8_t *data, unsigned n) {
    GPIOD->BSRR = 1u << 30;
    GPIOF->BSRR = 1u << 28;
    spi(cmd);
    while (SPI1->SR & SPI_SR_BSY) {
    }
    GPIOF->BSRR = 1u << 12;
    while (n--)
        spi(*data++);
    while (SPI1->SR & SPI_SR_BSY) {
    }
    GPIOD->BSRR = 1u << 14;
}
static void panel_init(void) {
    GPIOA->MODER = (GPIOA->MODER & ~((3u << 10) | (3u << 14))) | (2u << 10) | (2u << 14);
    GPIOA->AFR[0] = (GPIOA->AFR[0] & ~((15u << 20) | (15u << 28))) | (5u << 20) | (5u << 28);
    GPIOD->MODER = (GPIOD->MODER & ~(3u << 28)) | (1u << 28);
    GPIOF->MODER = (GPIOF->MODER & ~(3u << 24)) | (1u << 24);
    GPIOD->BSRR = 1u << 14;
    SPI1->CR1 = SPI_CR1_MSTR | SPI_CR1_SSM | SPI_CR1_SSI | SPI_CR1_BR_0 | SPI_CR1_SPE;
    command(1, NULL, 0);
    pause_ms(150);
    command(0x11, NULL, 0);
    pause_ms(150);
    command(0x3a, (uint8_t[]){5}, 1);
    command(0x36, (uint8_t[]){0xa0}, 1);
    command(0x29, NULL, 0);
}
void status(const char *s) {
    static bool init;
    log_line(s);
    if (!init) {
        panel_init();
        init = true;
    }
    GPIOB->BSRR = (1u << (strcmp(s, "READY") == 0 ? 0 : 16));
    command(0x2a, (uint8_t[]){0, 0, 0, 159}, 4);
    command(0x2b, (uint8_t[]){0, 0, 0, 127}, 4);
    command(0x2c, NULL, 0);
    GPIOD->BSRR = 1u << 30;
    for (unsigned y = 0; y < 128; y++) {
        const char *line = y < 45 ? "VOICE C" : s;
        unsigned top = y < 45 ? 12 : 54;
        for (unsigned x = 0; x < 160; x++) {
            unsigned col = x / 12, bit = (y - top) / 2;
            bool set = false;
            if (y >= top && bit < 7 && col < strlen(line) && (x % 12) < 10) {
                int glyph = line[col] - 'A';
                if (glyph >= 0 && glyph < 26)
                    set = letters[glyph][(x % 12) / 2] & (1 << bit);
            }
            spi(set ? 0xff : 0);
            spi(set ? 0xff : 0);
        }
    }
    while (SPI1->SR & SPI_SR_BSY) {
    }
    GPIOD->BSRR = 1u << 14;
}
