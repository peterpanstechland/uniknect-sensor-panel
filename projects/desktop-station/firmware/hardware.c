#include "station.h"
#include "stm32f413xx.h"

uint32_t SystemCoreClock = 96000000;
volatile uint32_t milliseconds;
static uint8_t modem_ring[4096];
static unsigned modem_cursor;
static volatile uint8_t console_ring[1024];
static volatile unsigned console_read, console_write;
extern unsigned long _estack, _sdata, _edata, _sidata, _sbss, _ebss;
extern int main(void);
void Reset_Handler(void);
void USART3_IRQHandler(void);
void Default_Handler(void) {
    for (;;) {
    }
}
void SysTick_Handler(void) { milliseconds++; }
__attribute__((section(".isr_vector"), used)) const void *vectors[128] = {
    [0] = &_estack,         [1] = Reset_Handler,    [2] = Default_Handler,
    [3] = Default_Handler,  [4] = Default_Handler,  [5] = Default_Handler,
    [6] = Default_Handler,  [11] = Default_Handler, [12] = Default_Handler,
    [14] = Default_Handler, [15] = SysTick_Handler, [16 + USART3_IRQn] = USART3_IRQHandler};
void SystemInit(void) {
    SCB->VTOR = (uint32_t)vectors;
    SCB->CPACR |= 0xfu << 20;
    RCC->CR |= RCC_CR_HSION;
    while (!(RCC->CR & RCC_CR_HSIRDY)) {
    }
    RCC->CFGR = 0;
    while (RCC->CFGR & RCC_CFGR_SWS) {
    }
    RCC->CR &= ~RCC_CR_PLLON;
    while (RCC->CR & RCC_CR_PLLRDY) {
    }
    RCC->APB1ENR |= RCC_APB1ENR_PWREN;
    PWR->CR |= PWR_CR_VOS;
    FLASH->ACR = FLASH_ACR_ICEN | FLASH_ACR_DCEN | FLASH_ACR_LATENCY_3WS;
    RCC->PLLCFGR = 16 | (192u << 6) | (4u << 24);
    RCC->CR |= RCC_CR_PLLON;
    while (!(RCC->CR & RCC_CR_PLLRDY)) {
    }
    RCC->CFGR = RCC_CFGR_PPRE1_DIV4 | RCC_CFGR_PPRE2_DIV2 | RCC_CFGR_SW_PLL;
    while ((RCC->CFGR & RCC_CFGR_SWS) != RCC_CFGR_SWS_PLL) {
    }
}
void Reset_Handler(void) {
    unsigned long *s = &_sidata, *d = &_sdata;
    while (d < &_edata)
        *d++ = *s++;
    for (d = &_sbss; d < &_ebss;)
        *d++ = 0;
    SystemInit();
    main();
    for (;;) {
    }
}
uint32_t now_ms(void) { return milliseconds; }
void delay_ms(unsigned ms) {
    uint32_t s = now_ms();
    while (now_ms() - s < ms) {
    }
}
static void mode(GPIO_TypeDef *g, unsigned p, unsigned m) {
    g->MODER = (g->MODER & ~(3u << (p * 2))) | (m << (p * 2));
}
static void af(GPIO_TypeDef *g, unsigned p, unsigned f) {
    g->AFR[p / 8] = (g->AFR[p / 8] & ~(15u << ((p % 8) * 4))) | (f << ((p % 8) * 4));
    mode(g, p, 2);
}
void hw_init(void) {
    __disable_irq();
    for (unsigned i = 0; i < 8; i++) {
        NVIC->ICER[i] = 0xffffffff;
        NVIC->ICPR[i] = 0xffffffff;
    }
    SysTick->CTRL = 0;
    SysTick->VAL = 0;
    SCB->VTOR = (uint32_t)vectors;
    RCC->AHB1ENR |= RCC_AHB1ENR_GPIOAEN | RCC_AHB1ENR_GPIOBEN | RCC_AHB1ENR_GPIOCEN |
                    RCC_AHB1ENR_GPIODEN | RCC_AHB1ENR_GPIOFEN | RCC_AHB1ENR_GPIOGEN |
                    RCC_AHB1ENR_DMA2EN;
    RCC->APB1ENR |= RCC_APB1ENR_USART3EN | RCC_APB1ENR_I2C1EN;
    RCC->APB2ENR |= RCC_APB2ENR_USART6EN | RCC_APB2ENR_ADC1EN | RCC_APB2ENR_SPI1EN;
    af(GPIOD, 8, 7);
    af(GPIOD, 9, 7);
    af(GPIOG, 14, 8);
    af(GPIOG, 9, 8);
    USART3->BRR = (24000000 + 57600) / 115200;
    USART3->CR1 = USART_CR1_UE | USART_CR1_TE | USART_CR1_RE | USART_CR1_RXNEIE;
    NVIC_SetPriority(USART3_IRQn, 8);
    NVIC_EnableIRQ(USART3_IRQn);
    USART6->BRR = (48000000 + 57600) / 115200;
    DMA2_Stream1->CR = 0;
    while (DMA2_Stream1->CR & DMA_SxCR_EN) {
    }
    DMA2->LIFCR = 0x0f40;
    DMA2_Stream1->PAR = (uint32_t)&USART6->DR;
    DMA2_Stream1->M0AR = (uint32_t)modem_ring;
    DMA2_Stream1->NDTR = sizeof modem_ring;
    DMA2_Stream1->CR = (5u << 25) | DMA_SxCR_MINC | DMA_SxCR_CIRC | DMA_SxCR_EN;
    USART6->CR3 = USART_CR3_DMAR;
    USART6->CR1 = USART_CR1_UE | USART_CR1_TE | USART_CR1_RE;
    mode(GPIOC, 1, 3);
    mode(GPIOC, 5, 3);
    ADC1->SMPR1 = (7u << 3) | (7u << 15);
    ADC1->CR2 = ADC_CR2_ADON;
    af(GPIOB, 8, 4);
    af(GPIOB, 9, 4);
    GPIOB->OTYPER |= (1u << 8) | (1u << 9);
    GPIOB->PUPDR = (GPIOB->PUPDR & ~((3u << 16) | (3u << 18))) | (1u << 16) | (1u << 18);
    I2C1->CR1 = I2C_CR1_SWRST;
    I2C1->CR1 = 0;
    I2C1->CR2 = 24;
    I2C1->CCR = 120;
    I2C1->TRISE = 25;
    I2C1->CR1 = I2C_CR1_PE | I2C_CR1_ACK;
    SysTick_Config(SystemCoreClock / 1000);
    __enable_irq();
}
uint16_t adc_read(unsigned channel) {
    ADC1->SQR3 = channel;
    ADC1->CR2 |= ADC_CR2_SWSTART;
    uint32_t s = now_ms();
    while (!(ADC1->SR & ADC_SR_EOC))
        if (now_ms() - s > 3)
            return 4095;
    return (uint16_t)ADC1->DR;
}
void modem_write(const char *text) {
    while (*text) {
        while (!(USART6->SR & USART_SR_TXE)) {
        }
        USART6->DR = (uint8_t)*text++;
    }
}
int modem_byte(void) {
    unsigned end = (sizeof modem_ring - DMA2_Stream1->NDTR) % sizeof modem_ring;
    if (modem_cursor == end)
        return -1;
    int b = modem_ring[modem_cursor];
    modem_cursor = (modem_cursor + 1) % sizeof modem_ring;
    return b;
}
int console_byte(void) {
    if (console_read == console_write)
        return -1;
    int value = console_ring[console_read];
    console_read = (console_read + 1) % sizeof console_ring;
    return value;
}
void USART3_IRQHandler(void) {
    if (USART3->SR & (USART_SR_RXNE | USART_SR_ORE)) {
        uint8_t value = USART3->DR;
        unsigned next = (console_write + 1) % sizeof console_ring;
        if (next != console_read) {
            console_ring[console_write] = value;
            console_write = next;
        }
    }
}
void log_line(const char *text) {
    while (*text) {
        while (!(USART3->SR & USART_SR_TXE)) {
        }
        USART3->DR = (uint8_t)*text++;
    }
    while (!(USART3->SR & USART_SR_TXE)) {
    }
    USART3->DR = '\r';
    while (!(USART3->SR & USART_SR_TXE)) {
    }
    USART3->DR = '\n';
}
static bool wait_i2c(unsigned flag) {
    uint32_t start = now_ms();
    while (!(I2C1->SR1 & flag))
        if (now_ms() - start > 4 || (I2C1->SR1 & (I2C_SR1_AF | I2C_SR1_BERR | I2C_SR1_ARLO))) {
            I2C1->CR1 |= I2C_CR1_STOP;
            I2C1->SR1 = 0;
            return false;
        }
    return true;
}
static bool address(uint8_t a) {
    I2C1->CR1 |= I2C_CR1_START;
    if (!wait_i2c(I2C_SR1_SB))
        return false;
    I2C1->DR = a;
    return wait_i2c(I2C_SR1_ADDR);
}
bool i2c_write(uint8_t a, const uint8_t *data, unsigned n) {
    if (!address(a << 1))
        return false;
    (void)I2C1->SR1;
    (void)I2C1->SR2;
    while (n--) {
        if (!wait_i2c(I2C_SR1_TXE))
            return false;
        I2C1->DR = *data++;
    }
    if (!wait_i2c(I2C_SR1_BTF))
        return false;
    I2C1->CR1 |= I2C_CR1_STOP;
    return true;
}
bool i2c_read(uint8_t a, uint8_t *data, unsigned n) {
    if (!n)
        return false;
    I2C1->CR1 &= ~I2C_CR1_POS;
    I2C1->CR1 |= I2C_CR1_ACK;
    if (!address((a << 1) | 1))
        return false;
    if (n == 1) {
        I2C1->CR1 &= ~I2C_CR1_ACK;
        (void)I2C1->SR1;
        (void)I2C1->SR2;
        I2C1->CR1 |= I2C_CR1_STOP;
        if (!wait_i2c(I2C_SR1_RXNE))
            return false;
        *data = I2C1->DR;
    } else if (n == 2) {
        I2C1->CR1 |= I2C_CR1_POS;
        I2C1->CR1 &= ~I2C_CR1_ACK;
        (void)I2C1->SR1;
        (void)I2C1->SR2;
        if (!wait_i2c(I2C_SR1_BTF))
            return false;
        I2C1->CR1 |= I2C_CR1_STOP;
        *data++ = I2C1->DR;
        *data = I2C1->DR;
    } else {
        (void)I2C1->SR1;
        (void)I2C1->SR2;
        while (n > 3) {
            if (!wait_i2c(I2C_SR1_RXNE))
                return false;
            *data++ = I2C1->DR;
            n--;
        }
        if (!wait_i2c(I2C_SR1_BTF))
            return false;
        I2C1->CR1 &= ~I2C_CR1_ACK;
        *data++ = I2C1->DR;
        if (!wait_i2c(I2C_SR1_BTF))
            return false;
        I2C1->CR1 |= I2C_CR1_STOP;
        *data++ = I2C1->DR;
        *data = I2C1->DR;
    }
    I2C1->CR1 &= ~I2C_CR1_POS;
    I2C1->CR1 |= I2C_CR1_ACK;
    return true;
}
bool i2c_reg_read(uint8_t a, uint8_t reg, uint8_t *data, unsigned n) {
    return i2c_write(a, &reg, 1) && i2c_read(a, data, n);
}
static void settle(void) {
    for (volatile unsigned n = 0; n < 80; n++)
        __NOP();
    __DSB();
}
static void spi(uint8_t value) {
    while (!(SPI1->SR & SPI_SR_TXE)) {
    }
    *(volatile uint8_t *)&SPI1->DR = value;
    while (!(SPI1->SR & SPI_SR_TXE)) {
    }
    while (SPI1->SR & SPI_SR_BSY) {
    }
}
static void command(uint8_t cmd, const uint8_t *data, unsigned n) {
    GPIOD->BSRR = 1u << 30;
    GPIOF->BSRR = 1u << 28;
    settle();
    spi(cmd);
    GPIOF->BSRR = 1u << 12;
    settle();
    while (n--)
        spi(*data++);
    settle();
    GPIOD->BSRR = 1u << 14;
    settle();
}
void panel_init(void) {
    af(GPIOA, 5, 5);
    af(GPIOA, 7, 5);
    mode(GPIOD, 14, 1);
    mode(GPIOF, 12, 1);
    GPIOD->BSRR = 1u << 14;
    SPI1->CR1 = SPI_CR1_MSTR | SPI_CR1_SSM | SPI_CR1_SSI | SPI_CR1_BR_1 | SPI_CR1_SPE;
    command(1, 0, 0);
    delay_ms(150);
    command(0x11, 0, 0);
    delay_ms(150);
    /* Match the original board's observed ST7735 initialization. The visible
       128x160 area starts at (2,1), inside a 132x162 controller RAM. */
    command(0x3a, (uint8_t[]){5}, 1);
    command(0x36, (uint8_t[]){0xc0}, 1);
    command(0x13, 0, 0);
    command(0x2a, (uint8_t[]){0, 0, 0, 131}, 4);
    command(0x2b, (uint8_t[]){0, 0, 0, 161}, 4);
    command(0x2c, 0, 0);
    GPIOD->BSRR = 1u << 30;
    GPIOF->BSRR = 1u << 12;
    settle();
    for (unsigned i = 0; i < 132 * 162; i++) {
        spi(0xff);
        spi(0xff);
    }
    while (SPI1->SR & SPI_SR_BSY) {
    }
    GPIOD->BSRR = 1u << 14;
    command(0x29, 0, 0);
    delay_ms(100);
}
void panel_flush(void) {
    command(0x2a, (uint8_t[]){0, 2, 0, 129}, 4);
    command(0x2b, (uint8_t[]){0, 1, 0, 160}, 4);
    command(0x2c, 0, 0);
    GPIOD->BSRR = 1u << 30;
    GPIOF->BSRR = 1u << 12;
    settle();
    /* Rotate the logical landscape framebuffer into the verified portrait scan. */
    for (unsigned y = 0; y < 160; y++) {
        if ((y % 8) == 0)
            input_poll();
        for (unsigned x = 0; x < 128; x++) {
            uint16_t color = framebuffer[(127 - x) * 160 + y];
            spi(color >> 8);
            spi(color & 255);
        }
    }
    while (SPI1->SR & SPI_SR_BSY) {
    }
    GPIOD->BSRR = 1u << 14;
}
