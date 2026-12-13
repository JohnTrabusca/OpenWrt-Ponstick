# SPDX-License-Identifier: GPL-2.0-only
#
# Build minimal open-source PRX300 MIPS 4Kec Bootcore Legacy uImage.

LOADADDR	?= 0x88000000
BUILD_DIR	?= .
OUT		?= $(BUILD_DIR)/bootcore.uimg

CC		:= $(CROSS_COMPILE)gcc
OBJCOPY		:= $(CROSS_COMPILE)objcopy
MKIMAGE		?= mkimage

CFLAGS		:= -march=4kc -mabi=32 -EB -Os -ffreestanding -fno-pic \
		   -mno-abicalls -fno-stack-protector -G 0 \
		   -Wall -Wextra -Werror
ASFLAGS		:= -march=4kc -mabi=32 -EB -fno-pic -mno-abicalls
LDFLAGS		:= -march=4kc -mabi=32 -EB -nostdlib -static -Wl,-T,bootcore.lds \
		   -Wl,--build-id=none

OBJS		:= $(BUILD_DIR)/start.o $(BUILD_DIR)/main.o

.PHONY: all clean

all: $(OUT)

$(BUILD_DIR):
	mkdir -p $(BUILD_DIR)

$(BUILD_DIR)/start.o: start.S | $(BUILD_DIR)
	$(CC) $(ASFLAGS) -c -o $@ $<

$(BUILD_DIR)/main.o: main.c ngi_prx300_ssx1.h ngi_prx300_ssx4.h | $(BUILD_DIR)
	$(CC) $(CFLAGS) -c -o $@ $<

$(BUILD_DIR)/bootcore.elf: $(OBJS) bootcore.lds
	$(CC) $(LDFLAGS) -o $@ $(OBJS)

$(BUILD_DIR)/bootcore.bin: $(BUILD_DIR)/bootcore.elf
	$(OBJCOPY) -O binary $< $@

$(OUT): $(BUILD_DIR)/bootcore.bin
	$(MKIMAGE) -A mips -O linux -T kernel -C none \
		-a $(LOADADDR) -e $(LOADADDR) \
		-n "MIPS 4Kec Bootcore (OpenWrt)" \
		-d $< $@

clean:
	rm -f $(OBJS) $(BUILD_DIR)/bootcore.elf $(BUILD_DIR)/bootcore.bin $(OUT)
