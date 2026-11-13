// SPDX-License-Identifier: GPL-2.0-only
/*
 * sfp_hw_a0.c — Probe the physical EEPROM on the SFP host I2C bus (gpio1 7=SDA, gpio1 8=SCL)
 * and mirror its 128 bytes into Falcon driver instance 0 (/dev/sfp_eeprom0).
 *
 * On modules with a physical EEPROM chip (Alcatel-Lucent G-010S-P, Nokia G-010S-A), the SoC's
 * emulated A0h is disabled (set to address 0xFF) so the host router reads the physical chip
 * directly. This utility mirrors the physical chip's content into instance 0 so that Linux
 * userland (omci_ngd, sfp_daemon, LuCI) can read the module's real SFP identity (vendor,
 * part number, serial number, date code).
 */

#include <stdio.h>
#include <fcntl.h>
#include <sys/mman.h>
#include <sys/ioctl.h>
#include <unistd.h>
#include <stdint.h>
#include <string.h>

#define PAGE_SIZE 4096
#define TARGET_ADDR 0x1e800100
#define SDA_BIT 7
#define SCL_BIT 8
#define SFP_NR_SET 0x82845300u

static volatile uint32_t *IN, *DIR, *OUTCLR, *DIRSET, *DIRCLR;

static void sda_lo(void) { *OUTCLR = (1u << SDA_BIT); *DIRSET = (1u << SDA_BIT); }
static void sda_hi(void) { *DIRCLR = (1u << SDA_BIT); }
static int sda_get(void) { return (*IN >> SDA_BIT) & 1; }
static void scl_lo(void) { *OUTCLR = (1u << SCL_BIT); *DIRSET = (1u << SCL_BIT); }
static void scl_hi(void) { *DIRCLR = (1u << SCL_BIT); }
static int scl_get(void) { return (*IN >> SCL_BIT) & 1; }

static inline void i2c_delay(void) { usleep(10); }

static void i2c_start(void) {
    sda_hi(); scl_hi(); i2c_delay();
    sda_lo(); i2c_delay();
    scl_lo(); i2c_delay();
}

static void i2c_stop(void) {
    sda_lo(); i2c_delay();
    scl_hi(); i2c_delay();
    sda_hi(); i2c_delay();
}

static int i2c_write_byte(uint8_t byte) {
    for (int i = 7; i >= 0; i--) {
        if ((byte >> i) & 1) sda_hi(); else sda_lo();
        i2c_delay();
        scl_hi(); i2c_delay();
        scl_lo(); i2c_delay();
    }
    sda_hi(); i2c_delay();
    scl_hi(); i2c_delay();
    int ack = !sda_get();
    scl_lo(); i2c_delay();
    return ack;
}

static uint8_t i2c_read_byte(int ack) {
    uint8_t byte = 0;
    sda_hi();
    for (int i = 7; i >= 0; i--) {
        scl_hi(); i2c_delay();
        if (sda_get()) byte |= (1 << i);
        scl_lo(); i2c_delay();
    }
    if (ack) sda_lo(); else sda_hi();
    i2c_delay();
    scl_hi(); i2c_delay();
    scl_lo(); sda_hi(); i2c_delay();
    return byte;
}

struct sfp_ctrl { uint32_t rc; uint32_t len; void *pdata; };
struct sfp_buf { uint8_t cnt[2]; uint8_t start[2]; uint8_t data[640]; uint8_t pad[4]; };

int main(int argc, char **argv) {
    int fd = open("/dev/mem", O_RDWR | O_SYNC);
    if (fd < 0) return 1;

    void *ptr = mmap(NULL, PAGE_SIZE, PROT_READ | PROT_WRITE, MAP_SHARED, fd, TARGET_ADDR & ~(PAGE_SIZE - 1));
    if (ptr == MAP_FAILED) { close(fd); return 1; }

    volatile uint32_t *gpio1 = (volatile uint32_t *)((char *)ptr + (TARGET_ADDR & (PAGE_SIZE - 1)));
    IN     = &gpio1[0x04 / 4];
    DIR    = &gpio1[0x08 / 4];
    OUTCLR = &gpio1[0x44 / 4];
    DIRSET = &gpio1[0x48 / 4];
    DIRCLR = &gpio1[0x4c / 4];

    for (int w = 0; w < 50; w++) {
        if (sda_get() && scl_get()) break;
        usleep(100);
    }

    uint8_t a0[128] = { 0 };

    i2c_start();
    if (!i2c_write_byte(0xa0) || !i2c_write_byte(0x00)) {
        i2c_stop();
        munmap(ptr, PAGE_SIZE);
        close(fd);
        return 2;
    }
    i2c_start();
    if (!i2c_write_byte(0xa1)) {
        i2c_stop();
        munmap(ptr, PAGE_SIZE);
        close(fd);
        return 3;
    }
    for (int i = 0; i < 128; i++) {
        a0[i] = i2c_read_byte(i < 127);
    }
    i2c_stop();
    munmap(ptr, PAGE_SIZE);
    close(fd);

    if (a0[0] != 0x03 && a0[1] != 0x04 && memcmp(a0, "\x00\x00\x00", 3) == 0) {
        return 4;
    }

    int sfp_fd = open("/dev/sfp_eeprom0", O_RDWR);
    if (sfp_fd < 0) return 5;

    struct sfp_buf b;
    memset(&b, 0, sizeof(b));
    b.cnt[0] = 0; b.cnt[1] = 128;
    b.start[0] = 0; b.start[1] = 0;
    memcpy(b.data, a0, 128);

    struct sfp_ctrl c = { 0, 644, &b };
    if (ioctl(sfp_fd, SFP_NR_SET, &c) < 0 || c.rc != 0) {
        close(sfp_fd);
        return 6;
    }
    close(sfp_fd);
    return 0;
}
